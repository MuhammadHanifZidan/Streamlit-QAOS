"""Modul akuisisi data (data ingestion), pembersihan awal, dan normalisasi skema.

Modul ini mengimplementasikan pola Facade melalui `get_order_items()` sebagai satu-satunya
pintu masuk data menuju layer analitik dan UI dashboard. Sumber data utama berasal dari
endpoint REST API backend (`GET /api/orders`), disertai dukungan mode data simulasi (`mock`)
untuk keperluan pengembangan mandiri maupun pengujian terisolasi tanpa ketergantungan server.

Tiga pilar rekayasa & tata kelola data pada modul ini:
1. Denormalisasi & Penegakan Skema (Schema Enforcement):
   Meratakan (flattening) struktur JSON bersarang (`order header -> items[]`) menjadi
   DataFrame tabular datar dengan 10 kolom kanonis (`COLUMNS`) bertipe data ketat.
   Mencakup ekstraksi atribut dari teks catatan semi-terstruktur, pembersihan format
   mata uang lokal, harmonisasi variasi label status, serta koreksi pergeseran zona waktu
   UTC ke waktu lokal operasional (`Asia/Jakarta`).
2. Tata Kelola Privasi / Data Minimization (PII Stripping):
   Respons API transaksi memuat informasi identitas pribadi pelanggan (Nama, Nomor telepon/WA,
   Alamat pengiriman). Sesuai prinsip minimalisasi data, atribut PII dipangkas langsung pada
   batas akuisisi sebelum masuk ke memori aplikasi atau cache, karena seluruh kebutuhan
   analitik bisnis hanya memerlukan agregasi non-personal.
3. Ketahanan Integrasi & Transparansi Sumber Data:
   Menangani autentikasi API Key (`x-api-key`) maupun JWT secara otomatis (termasuk pembaruan
   token saat kedaluwarsa / HTTP 401) serta menyediakan penanda `is_mock_mode()` agar antarmuka
   wajib memberi tahu pengguna secara eksplisit apabila angka yang tampil berasal dari dataset simulasi.
"""
from __future__ import annotations

# Pustaka standar Python:
# - `os`: membaca konfigurasi koneksi & kredensial dari environment variables (prinsip 12-Factor App,
#   mencegah kredensial sensitif tertulis secara hardcoded di dalam kode sumber).
# - `re`: pencocokan pola regex untuk sanitasi string nominal Rupiah dan validasi format tanggal.
# - `Path`: resolusi path sistem file lintas sistem operasi (kompatibel di Windows maupun Linux).
# - `Any`: anotasi tipe untuk payload JSON mentah yang strukturnya bersifat dinamis sebelum divalidasi.
import os
import re
import sys
from pathlib import Path
from typing import Any

# Pustaka eksternal:
# - `pandas`: konstruksi struktur tabular DataFrame, koersi tipe numerik/waktu, dan penanganan nilai hilang (NaN/NaT).
# - `requests`: klien HTTP sinkron untuk komunikasi dengan REST API backend beserta manajemen timeout & status error.
import pandas as pd
import requests

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_EXPRESS_URL = "http://localhost:5000"
_DOTENV_PATH = PROJECT_ROOT / ".env"
_DOTENV_MTIME: float | None = None


def _load_dotenv(dotenv_path: Path, override: bool = False) -> None:
    """Parser ringan file `.env` tanpa menambah dependensi eksternal (`python-dotenv`).

    Secara default (`override=False`) menggunakan `os.environ.setdefault` namun tetap menimpa
    nilai string kosong (`""`) agar pengeditan `.env` dari template kosong langsung terbaca,
    sementara variabel environment non-kosong dari sistem operasi/container tetap diprioritaskan.
    Saat `override=True` (mis. file `.env` disimpan ulang ketika server Streamlit sedang berjalan),
    nilai terbaru dari `.env` diterapkan langsung tanpa perlu me-restart proses Streamlit.
    """
    global _DOTENV_MTIME, _CACHED_LOGIN_TOKEN
    if not dotenv_path.is_file():
        return
    try:
        mtime = dotenv_path.stat().st_mtime
        lines = dotenv_path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return

    for raw_line in lines:
        line = raw_line.strip()
        # Abaikan baris kosong dan baris komentar.
        if not line or line.startswith("#"):
            continue
        # Dukung sintaks shell `export KEY=VALUE`.
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if not key:
            continue
        # Kupas tanda kutip tunggal/ganda pengapit nilai jika ada.
        if len(val) >= 2 and val[0] == val[-1] and val[0] in {'"', "'"}:
            val = val[1:-1]
        if override or key not in os.environ or (os.environ.get(key) == "" and val != ""):
            os.environ[key] = val

    if dotenv_path == _DOTENV_PATH:
        if _DOTENV_MTIME is not None and mtime != _DOTENV_MTIME:
            _CACHED_LOGIN_TOKEN = ""
        _DOTENV_MTIME = mtime


def reload_dotenv(dotenv_path: Path | None = None, override: bool = True) -> None:
    """Muat ulang file `.env` dari disk (dipanggil saat tombol Refresh/Coba Lagi ditekan atau file berubah)."""
    target = dotenv_path if dotenv_path is not None else _DOTENV_PATH
    _load_dotenv(target, override=override)


def _refresh_dotenv_if_modified() -> None:
    """Sinkronkan perubahan file `.env` secara otomatis apabila timestamp modifikasi file berubah."""
    if not _DOTENV_PATH.is_file():
        return
    try:
        mtime = _DOTENV_PATH.stat().st_mtime
    except OSError:
        return
    if _DOTENV_MTIME is None or mtime != _DOTENV_MTIME:
        _load_dotenv(_DOTENV_PATH, override=True)


# Cache token JWT di memori proses untuk mencegah request login berulang setiap kali data dimuat ulang.
_CACHED_LOGIN_TOKEN: str = ""
_load_dotenv(_DOTENV_PATH)


def _get_config(key: str, default: str = "") -> str:
    """Baca konfigurasi dari environment variable (`.env` / OS), dengan fallback aman ke `st.secrets`
    saat aplikasi dideploy di Streamlit Community Cloud."""
    val = os.getenv(key)
    if val is not None and val.strip() != "":
        return val.strip()
    st_mod = sys.modules.get("streamlit")
    if st_mod is not None:
        try:
            runtime = getattr(st_mod, "runtime", None)
            if runtime is not None and runtime.exists() and key in st_mod.secrets:
                s_val = st_mod.secrets[key]
                if s_val is not None and str(s_val).strip() != "":
                    return str(s_val).strip()
        except Exception:
            pass
    return default


def is_mock_mode() -> bool:
    """Periksa apakah sumber data aktif diarahkan ke generator simulasi (`mock`).

    Dievaluasi secara dinamis dari environment variable / Streamlit Secrets agar perubahan variabel
    saat pengujian (`monkeypatch` di `pytest`) maupun perubahan file `.env` langsung terbaca tanpa restart.
    """
    _refresh_dotenv_if_modified()
    use_mock = _get_config("USE_MOCK", "false").lower() == "true"
    source = _get_config("DATA_SOURCE", "mock" if use_mock else "api").lower()
    return use_mock or source == "mock"


def get_active_data_source() -> str:
    """Kembalikan identifier sumber data aktif (`'api'` atau `'mock'`)."""
    if is_mock_mode():
        return "mock"
    return "api"


# Variabel tingkat modul untuk menjaga kompatibilitas impor langsung oleh kode lama/eksternal.
USE_MOCK = is_mock_mode()
DATA_SOURCE = get_active_data_source()
EXPRESS_URL = os.getenv("EXPRESS_URL", DEFAULT_EXPRESS_URL)
DS_SERVICE_API_KEY = os.getenv("DS_SERVICE_API_KEY", "") or os.getenv("EXPRESS_API_KEY", "")
EXPRESS_API_KEY = DS_SERVICE_API_KEY
EXPRESS_TOKEN = os.getenv("EXPRESS_TOKEN", "")

# Kontrak skema output (1 baris = 1 item pesanan / order line-item).
# Setiap perubahan skema API backend di masa mendatang cukup disesuaikan pemetaannya menuju
# 10 kolom ini tanpa perlu menyentuh kode rumus di `calculations.py` maupun komponen UI.
COLUMNS = [
    "order_id",
    "order_code",
    "order_date",
    "status",
    "produk",
    "teknik",
    "material",
    "is_grosir_applied",
    "quantity",
    "line_total",
]

# Kamus singkatan bulan dwibahasa (Indonesia & Inggris) untuk menormalisasi format tanggal
# teks tampilan (misal "09 Des 2026" atau "15 Agu 2026") menjadi format standar ISO-8601.
_ID_MONTHS = {
    "jan": "01",
    "feb": "02",
    "mar": "03",
    "apr": "04",
    "mei": "05",
    "may": "05",
    "jun": "06",
    "jul": "07",
    "agu": "08",
    "aug": "08",
    "sep": "09",
    "okt": "10",
    "oct": "10",
    "nov": "11",
    "des": "12",
    "dec": "12",
}


def normalize_status(val) -> str:
    """Harmonisasi beragam variasi teks status pesanan ke dalam 5 status siklus hidup kanonis.

    Data operasional dari OMS sering memiliki variasi istilah untuk fase pengerjaan yang setara
    (contoh: `'WAITING_DP'`, `'Quotation'`, dan `'Belum DP'` semuanya berada pada tahap pra-produksi
    atau `'draft'`). Tanpa harmonisasi ini, kardinalitas status akan terpecah dan mendistorsi
    perhitungan rasio antrean aktif (WIP).

    Strategi pencocokan dibuat dua tahap:
    1. Exact set lookup (O(1)) untuk menangani kode status baku dari backend secara cepat.
    2. Substring matching berurutan sebagai fallback untuk label deskriptif/gabungan.
    """
    if val is None or pd.isna(val):
        return "draft"
    s = str(val).strip()
    if not s:
        return "draft"
    low = s.lower()

    # Tahap 1: Pencocokan eksak terhadap himpunan istilah standar.
    if low in {"draft", "quotation", "quotation_sent", "waiting_dp", "dp_pending", "menunggu dp", "belum dp"}:
        return "draft"
    if low in {"confirmed", "ready_to_ship", "ready", "siap dikirim", "siap kirim"}:
        return "confirmed"
    if low in {"production", "in_production", "produksi"}:
        return "production"
    if low in {"finished", "completed", "done", "selesai"}:
        return "finished"
    if low in {"cancelled", "canceled", "batal", "dibatalkan"}:
        return "cancelled"

    # Tahap 2: Heuristik kata kunci apabila status mengandung frasa majemuk.
    # Catatan urutan: kata kunci pembatalan (`batal`/`cancel`) wajib diperiksa paling awal
    # agar frasa seperti "Dibatalkan karena menunggu DP" tidak salah masuk ke kategori `draft`.
    if any(k in low for k in ("batal", "cancel")):
        return "cancelled"
    if any(
        k in low
        for k in (
            "siap dikirim",
            "siap kirim",
            "ready_to_ship",
            "ready to ship",
            "konfirmasi",
            "antri",
            "siap produksi",
            "menunggu produksi",
        )
    ):
        return "confirmed"
    if any(k in low for k in ("selesai", "dikirim", "terkirim", "diambil", "done", "complete")):
        return "finished"
    if any(k in low for k in ("quotation", "waiting_dp", "dp_pending", "belum", "menunggu", "pending")):
        return "draft"
    if any(
        k in low
        for k in ("in_production", "proses", "produksi", "dikerjakan", "sablon", "bordir", "jahit", "potong", "packing")
    ):
        return "production"

    # Pertahankan nilai asli apabila benar-benar merupakan kode status baru di luar aturan di atas.
    return s


def _clean_text(val: Any) -> str | None:
    """Pangkas whitespace berlebih pada nilai skalar dan ubah string kosong menjadi `None`."""
    if val is None or pd.isna(val):
        return None
    s = str(val).strip()
    return s if s else None


def _clean_str(series: pd.Series) -> pd.Series:
    """Normalisasi kolom teks kategorikal agar perbedaan spasi di ujung kata (trailing space)
    tidak membentuk duplikasi kategori semu saat agregasi `groupby`."""
    return series.astype("object").map(_clean_text)


def _to_numeric(series: pd.Series) -> pd.Series:
    """Konversi Series bertipe campuran/teks mata uang menjadi numerik secara aman.

    Menangani dua format angka yang kerap muncul bersamaan dari backend:
    - String terformat lokal Indonesia, misal `'Rp 3.200.000'` atau `'1.500,50'`.
    - String desimal standar dari tipe `NUMERIC(12,2)` PostgreSQL di JSON, misal `'150000.00'`.
    """
    if pd.api.types.is_numeric_dtype(series):
        return pd.to_numeric(series, errors="coerce")

    cleaned = (
        series.astype(str)
        # 1. Hapus simbol mata uang 'Rp' (case-insensitive) beserta seluruh karakter spasi.
        .str.replace(r"(?i)rp|\s", "", regex=True)
        # 2. Hapus tanda titik HANYA jika berfungsi sebagai pemisah ribuan (diikuti tepat 3 digit
        #    hingga batas non-digit/akhir string), sehingga titik desimal seperti '.00' tetap utuh.
        .str.replace(r"\.(?=\d{3}(?:\D|$))", "", regex=True)
        # 3. Standarisasi koma desimal lokal menjadi titik desimal standar Python/IEEE.
        .str.replace(",", ".", regex=False)
    )
    return pd.to_numeric(cleaned, errors="coerce")


def _empty_order_items_df() -> pd.DataFrame:
    """Buat kerangka DataFrame kosong dengan deklarasi `dtype` eksplisit sesuai kontrak `COLUMNS`.

    Deklarasi tipe eksplisit (khususnya `datetime64[ns]` dan tipe numerik) mencegah kegagalan
    `AttributeError` pada accessor `.dt` atau operasi matematika di hilir saat dataset kosong.
    """
    return pd.DataFrame(
        {
            "order_id": pd.Series(dtype="int64"),
            "order_code": pd.Series(dtype="object"),
            "order_date": pd.Series(dtype="datetime64[ns]"),
            "status": pd.Series(dtype="object"),
            "produk": pd.Series(dtype="object"),
            "teknik": pd.Series(dtype="object"),
            "material": pd.Series(dtype="object"),
            "is_grosir_applied": pd.Series(dtype="bool"),
            "quantity": pd.Series(dtype="int64"),
            "line_total": pd.Series(dtype="float64"),
        }
    )[COLUMNS]


def _assign_order_ids(order_codes: pd.Series, raw_ids: pd.Series | None = None) -> pd.Series:
    """Bangun pemetaan deterministik `order_code -> order_id` bertipe integer.

    Memprioritaskan primary key asli dari database (`raw_ids`) bila tersedia, dan membangkitkan
    surrogate ID sekuensial (`max_id + 1`) untuk baris yang belum memiliki ID numerik. Menjamin
    seluruh item dalam satu nomor pesanan (`order_code`) berbagi `order_id` yang sama persis.
    """
    ids = _to_numeric(raw_ids) if raw_ids is not None else pd.Series(pd.NA, index=order_codes.index)
    code_to_id: dict[str, int] = {}
    for code, oid in zip(order_codes, ids):
        if pd.notna(code) and pd.notna(oid) and code not in code_to_id:
            code_to_id[code] = int(oid)

    next_id = (max(code_to_id.values()) + 1) if code_to_id else 1
    for code in order_codes.dropna().unique():
        if code not in code_to_id:
            code_to_id[code] = next_id
            next_id += 1
    return order_codes.map(code_to_id).astype(int)


# ---------- Integrasi & Parsing Payload REST API Backend ----------
def _extract_saved_method(custom_print_notes: Any) -> str | None:
    """Ekstraksi fitur teknik produksi dari kolom teks catatan item (`'...| Metode: Sablon DTF |...'`).

    Digunakan sebagai fallback pengayaan data (data enrichment) apabila field terstruktur
    `teknik` kosong namun informasi metode tersimpan di dalam catatan operator OMS.
    """
    text = _clean_text(custom_print_notes)
    if not text:
        return None
    for seg in text.split("|"):
        part = seg.strip()
        if part.lower().startswith("metode:"):
            method = part[7:].strip()
            if method:
                return method
    return None


def _parse_id_date_str(val: Any) -> pd.Timestamp:
    """Konversi berbagai representasi string tanggal ke `pd.Timestamp` harian (00:00:00 naive).

    Penanganan khusus zona waktu (Timezone Shifting Mitigation):
    Driver PostgreSQL pada Node.js/Express sering men-serialisasi kolom `DATE` lokal WIB (UTC+7)
    menjadi timestamp ISO berzona UTC (contoh: `2026-10-01 00:00 WIB` dikirim di JSON sebagai
    `'2026-09-30T17:00:00.000Z'`). Apabila komponen tanggal langsung dipotong dalam UTC, seluruh
    pesanan tanggal 1 setiap bulan akan bergeser mundur ke bulan sebelumnya (H-1) dan mengacaukan
    agregasi revenue bulanan. Oleh sebab itu, timestamp ber-timezone dikonversi terlebih dahulu
    ke zona lokal (`Asia/Jakarta`) sebelum dinormalisasi menjadi tanggal kalender.
    """
    text = _clean_text(val)
    if not text or text == "-":
        return pd.NaT

    # Fast-path untuk string tanggal ISO murni (YYYY-MM-DD) tanpa komponen jam/zona waktu.
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return pd.Timestamp(text)

    # Penanganan tanggal teks tampilan berformat lokal Indonesia, misal "09 Des 2026".
    parts = text.replace(",", " ").split()
    if len(parts) == 3 and parts[0].isdigit() and re.fullmatch(r"\d{4}", parts[2]):
        month = _ID_MONTHS.get(parts[1].lower()[:3])
        if month:
            return pd.to_datetime(f"{parts[2]}-{month}-{parts[0].zfill(2)}", errors="coerce")

    try:
        ts = pd.Timestamp(text)
    except (ValueError, TypeError):
        return pd.NaT

    # Jika timestamp memiliki informasi timezone (misal akhiran 'Z' / offset UTC),
    # kembalikan ke timezone operasional lokal terlebih dahulu baru lepas atribut tz-nya.
    if ts.tzinfo is not None:
        tz_name = os.getenv("EXPRESS_TZ", "Asia/Jakarta").strip() or "Asia/Jakarta"
        ts = ts.tz_convert(tz_name).tz_localize(None)
    return ts.normalize()


def _parse_api_order_date(raw_val: Any, fallback_label: Any = None) -> pd.Timestamp:
    """Parse tanggal utama dari field mentah API, gunakan field label tampilan bila field utama kosong."""
    ts = _parse_id_date_str(raw_val)
    if pd.notna(ts):
        return ts
    return _parse_id_date_str(fallback_label)


def _parse_is_grosir(item: dict[str, Any]) -> bool:
    """Identifikasi apakah item transaksi mendapatkan skema harga grosir."""
    raw_flag = item.get("is_grosir_applied")
    if raw_flag is not None and not pd.isna(raw_flag):
        if isinstance(raw_flag, str):
            return raw_flag.strip().lower() in {"true", "1", "yes", "grosir"}
        return bool(raw_flag)
    # Fallback ke penanda jenjang harga (`price_tier`) bila boolean flag tidak disertakan.
    tier = _clean_text(item.get("price_tier"))
    return bool(tier and tier.upper() == "GROSIR")


def _extract_item_line_total(item: dict[str, Any], qty_val: Any) -> Any:
    """Ambil nilai subtotal baris item (`line_total`), atau hitung `unit_price * quantity` bila absen."""
    if item.get("line_total") is not None:
        return item.get("line_total")
    unit_price = item.get("unit_price") if item.get("unit_price") is not None else item.get("base_unit_price")
    if unit_price is not None and qty_val is not None:
        try:
            return float(unit_price) * float(qty_val)
        except (TypeError, ValueError):
            return 0.0
    return 0.0


def _unwrap_api_records(payload: Any) -> list[dict[str, Any]]:
    """Ekstrak list dokumen pesanan dari berbagai konvensi pembungkus (envelope) respons JSON API."""
    if isinstance(payload, list):
        return [r for r in payload if isinstance(r, dict)]
    if isinstance(payload, dict):
        for key in ("data", "orders", "items", "rows", "results"):
            if isinstance(payload.get(key), list):
                return [r for r in payload[key] if isinstance(r, dict)]
    raise ValueError("Respons API Express tidak berformat array JSON pesanan yang valid.")


def normalize_api_payload(payload: Any) -> pd.DataFrame:
    """Transformasi payload JSON dari REST API menjadi DataFrame analitik berstandar `COLUMNS`.

    Mendukung dua bentuk struktur JSON untuk fleksibilitas evolusi endpoint backend:
    1. Struktur bersarang / nested (`GET /api/orders`): 1 objek pesanan memiliki array `items[]`.
       Setiap elemen `items` di-flatten menjadi baris tersendiri dengan mewarisi metadata header
       (`order_id`, `order_code`, `order_date`, `status`).
    2. Struktur datar / flat (misal endpoint laporan item): 1 objek JSON sudah mewakili 1 baris item.
    """
    records = _unwrap_api_records(payload)
    if not records:
        return _empty_order_items_df()

    rows: list[dict[str, Any]] = []
    for rec in records:
        is_nested_order = isinstance(rec.get("items"), list) or "dbId" in rec or "rawOrderDate" in rec
        if is_nested_order:
            # Resolusi alias nama field lintas versi skema API backend.
            raw_oid = rec.get("dbId") if rec.get("dbId") is not None else rec.get("order_id")
            order_code = (
                _clean_text(rec.get("id"))
                or _clean_text(rec.get("order_number"))
                or _clean_text(rec.get("order_code"))
                or (_clean_text(raw_oid))
            )
            # Abaikan record korup yang sama sekali tidak memiliki pengenal pesanan.
            if not order_code:
                continue

            order_date = _parse_api_order_date(rec.get("rawOrderDate") or rec.get("order_date"), rec.get("date"))
            status = normalize_status(rec.get("production_status") or rec.get("status"))
            items = rec.get("items") if isinstance(rec.get("items"), list) else []

            if items:
                for it in items:
                    if not isinstance(it, dict):
                        continue
                    qty_raw = it.get("quantity") if it.get("quantity") is not None else it.get("total_qty", 0)
                    produk = (
                        _clean_text(it.get("produk"))
                        or _clean_text(it.get("product_name"))
                        or _clean_text(it.get("product"))
                    )
                    # Prioritaskan kolom teknik eksplisit, lalu ekstraksi teks catatan, lalu custom_method.
                    teknik = (
                        _clean_text(it.get("teknik"))
                        or _extract_saved_method(it.get("custom_print_notes"))
                        or _clean_text(it.get("custom_method"))
                    )
                    material = _clean_text(it.get("material")) or _clean_text(it.get("material_name"))
                    rows.append(
                        {
                            "raw_order_id": raw_oid if raw_oid is not None else it.get("order_id"),
                            "order_code": order_code,
                            "order_date": order_date,
                            "status": status,
                            "produk": produk,
                            "teknik": teknik,
                            "material": material,
                            "is_grosir_applied": _parse_is_grosir(it),
                            "quantity": qty_raw,
                            "line_total": _extract_item_line_total(it, qty_raw),
                        }
                    )
            else:
                # Fallback untuk pesanan header-only (array `items` kosong): tetap buat 1 baris
                # representasi dengan kategori None (akan diimputasi ke 'Tidak diketahui' di `clean()`)
                # agar jumlah pesanan dan nilai subtotal omzet tidak hilang secara diam-diam.
                subtotal = rec.get("subtotal")
                fallback_total = subtotal if subtotal not in (None, 0, "0", "0.00") else rec.get("total", 0.0)
                rows.append(
                    {
                        "raw_order_id": raw_oid,
                        "order_code": order_code,
                        "order_date": order_date,
                        "status": status,
                        "produk": None,
                        "teknik": None,
                        "material": None,
                        "is_grosir_applied": False,
                        "quantity": rec.get("quantity", 0),
                        "line_total": fallback_total,
                    }
                )
        else:
            # Cabang penanganan untuk payload API yang sudah berbentuk flat (level baris item).
            raw_oid = rec.get("order_id") if rec.get("order_id") is not None else rec.get("dbId")
            order_code = (
                _clean_text(rec.get("order_code"))
                or _clean_text(rec.get("order_number"))
                or _clean_text(rec.get("id"))
                or _clean_text(raw_oid)
            )
            if not order_code:
                continue
            qty_raw = rec.get("quantity") if rec.get("quantity") is not None else rec.get("total_qty", 0)
            rows.append(
                {
                    "raw_order_id": raw_oid,
                    "order_code": order_code,
                    "order_date": _parse_api_order_date(
                        rec.get("order_date") or rec.get("rawOrderDate"),
                        rec.get("date"),
                    ),
                    "status": normalize_status(rec.get("production_status") or rec.get("status")),
                    "produk": _clean_text(rec.get("produk")) or _clean_text(rec.get("product_name")),
                    "teknik": (
                        _clean_text(rec.get("teknik"))
                        or _extract_saved_method(rec.get("custom_print_notes"))
                        or _clean_text(rec.get("custom_method"))
                    ),
                    "material": _clean_text(rec.get("material")) or _clean_text(rec.get("material_name")),
                    "is_grosir_applied": _parse_is_grosir(rec),
                    "quantity": qty_raw,
                    "line_total": _extract_item_line_total(rec, qty_raw),
                }
            )

    if not rows:
        return _empty_order_items_df()

    # Perakitan akhir DataFrame dengan koersi tipe data seragam dan pengurutan kronologis deterministik.
    raw_df = pd.DataFrame(rows)
    df = pd.DataFrame(
        {
            "order_id": _assign_order_ids(raw_df["order_code"], raw_df["raw_order_id"]),
            "order_code": raw_df["order_code"].astype(str),
            "order_date": pd.to_datetime(raw_df["order_date"], errors="coerce"),
            "status": raw_df["status"],
            "produk": _clean_str(raw_df["produk"]),
            "teknik": _clean_str(raw_df["teknik"]),
            "material": _clean_str(raw_df["material"]),
            "is_grosir_applied": raw_df["is_grosir_applied"].fillna(False).astype(bool),
            "quantity": _to_numeric(raw_df["quantity"]).fillna(0).astype(int),
            "line_total": _to_numeric(raw_df["line_total"]).fillna(0.0).astype(float),
        }
    )
    return df[COLUMNS].sort_values(["order_date", "order_id"]).reset_index(drop=True)


def _build_orders_url(base_url: str, endpoint: str = "") -> str:
    """Rakit URL lengkap endpoint pesanan secara toleran terhadap variasi penulisan `EXPRESS_URL`
    (baik ditulis hanya host `http://localhost:5000` maupun lengkap `.../api/orders`)."""
    base = (base_url or DEFAULT_EXPRESS_URL).strip().rstrip("/")
    ep = endpoint.strip()
    if ep:
        return ep if ep.startswith(("http://", "https://")) else f"{base}/{ep.lstrip('/')}"
    low = base.lower()
    if low.endswith(("/api/orders", "/reports/order-items")):
        return base
    if low.endswith("/api"):
        return f"{base}/orders"
    return f"{base}/api/orders"


def _build_login_url(base_url: str) -> str:
    """Turunkan URL endpoint login (`/api/auth/login`) dari konfigurasi `base_url` yang diberikan."""
    base = (base_url or DEFAULT_EXPRESS_URL).strip().rstrip("/")
    for suffix in ("/api/orders", "/reports/order-items", "/api"):
        if base.lower().endswith(suffix):
            base = base[: -len(suffix)]
            break
    return f"{base}/api/auth/login"


def _login_for_token(base_url: str, identifier: str, password: str, timeout: int = 15) -> str:
    """Autentikasi ke backend untuk memperoleh Bearer JWT dan menyimpannya ke cache memori modul."""
    global _CACHED_LOGIN_TOKEN
    login_url = _build_login_url(base_url)
    resp = requests.post(
        login_url,
        json={"identifier": identifier, "password": password},
        timeout=timeout,
    )
    if getattr(resp, "status_code", 200) in (400, 401):
        # Fallback kompatibilitas skema payload login apabila backend mengharapkan key `email`.
        alt_resp = requests.post(
            login_url,
            json={"email": identifier, "identifier": identifier, "password": password},
            timeout=timeout,
        )
        if getattr(alt_resp, "status_code", 401) < 400:
            resp = alt_resp
    try:
        resp.raise_for_status()
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code in (401, 403):
            detail = ""
            try:
                err_json = exc.response.json()
                if isinstance(err_json, dict):
                    detail = str(err_json.get("message") or err_json.get("error") or "").strip()
            except ValueError:
                detail = ""
            sfx = f" Pesan server: {detail}" if detail else ""
            raise requests.HTTPError(
                f"Login otomatis ke {login_url} ditolak ({exc.response.status_code}) untuk akun '{identifier}'. "
                f"Pastikan EXPRESS_EMAIL & EXPRESS_PASSWORD di .env cocok dengan akun di server tersebut.{sfx}",
                response=exc.response,
            ) from exc
        raise
    body = resp.json()
    raw_tok = body.get("token") if isinstance(body, dict) else None
    if not raw_tok and isinstance(body, dict) and isinstance(body.get("data"), dict):
        raw_tok = body["data"].get("token")
    token = _clean_text(raw_tok)
    if not token:
        raise ValueError(f"Login ke {login_url} berhasil tetapi token JWT tidak ditemukan pada respons.")
    _CACHED_LOGIN_TOKEN = token
    return token


def load_from_api(
    base_url: str | None = None,
    token: str | None = None,
    start=None,
    end=None,
    timeout: int = 15,
    api_key: str | None = None,
) -> pd.DataFrame:
    """Tarik data pesanan dari REST API backend dengan dukungan API Key (`x-api-key`), JWT, & auto-login.

    Alur ketahanan koneksi:
    1. Prioritaskan `DS_SERVICE_API_KEY` (atau alias `EXPRESS_API_KEY`) melalui header `x-api-key`
       bila dikonfigurasi (akses antar-layanan tanpa terpengaruh pergantian password akun admin).
    2. Jika API Key tidak diisi (atau ditolak 401 sementara kredensial cadangan tersedia), gunakan
       `EXPRESS_TOKEN` statis, `_CACHED_LOGIN_TOKEN`, atau login otomatis (`EXPRESS_EMAIL` & `EXPRESS_PASSWORD`).
    3. Jika request JWT mengembalikan `HTTP 401` karena token di cache sudah kedaluwarsa (expired),
       invalidasi cache token dan lakukan satu kali percobaan ulang (single retry) dengan token baru.
    4. Bungkus kegagalan jaringan (`ConnectionError`) dan autentikasi (`HTTPError`) dengan pesan
       diagnostik yang jelas agar mudah ditelusuri saat troubleshooting.
    """
    global _CACHED_LOGIN_TOKEN
    _refresh_dotenv_if_modified()

    resolved_base = base_url if base_url is not None else _get_config("EXPRESS_URL", DEFAULT_EXPRESS_URL)
    endpoint = _get_config("EXPRESS_ORDERS_ENDPOINT", "")
    url = _build_orders_url(resolved_base, endpoint)

    resolved_api_key = (
        api_key.strip()
        if api_key is not None
        else (_get_config("DS_SERVICE_API_KEY") or _get_config("EXPRESS_API_KEY"))
    )
    explicit_token = token.strip() if token is not None else _get_config("EXPRESS_TOKEN")
    identifier = _get_config("EXPRESS_EMAIL") or _get_config("EXPRESS_IDENTIFIER")
    password = _get_config("EXPRESS_PASSWORD")

    auth_token = "" if resolved_api_key else (explicit_token or _CACHED_LOGIN_TOKEN)

    try:
        if not resolved_api_key and not auth_token and identifier and password:
            auth_token = _login_for_token(resolved_base, identifier, password, timeout=timeout)

        params = {k: v for k, v in {"start": start, "end": end}.items() if v is not None and v != ""}
        headers: dict[str, str] = {}
        if resolved_api_key:
            headers["x-api-key"] = resolved_api_key
        elif auth_token:
            headers["Authorization"] = f"Bearer {auth_token}"

        resp = requests.get(url, params=params, headers=headers, timeout=timeout)
        # Fallback opsional: jika x-api-key ditolak 401 namun kredensial cadangan tersedia di env/secrets.
        if resp.status_code == 401 and resolved_api_key and (explicit_token or (identifier and password)):
            fallback_token = explicit_token or _CACHED_LOGIN_TOKEN
            if not fallback_token and identifier and password:
                fallback_token = _login_for_token(resolved_base, identifier, password, timeout=timeout)
            if fallback_token:
                resp = requests.get(
                    url,
                    params=params,
                    headers={"Authorization": f"Bearer {fallback_token}"},
                    timeout=timeout,
                )
        # Mekanisme self-healing saat token hasil login otomatis sudah melewati masa berlaku (TTL JWT habis).
        elif resp.status_code == 401 and not resolved_api_key and not explicit_token and identifier and password:
            _CACHED_LOGIN_TOKEN = ""
            auth_token = _login_for_token(resolved_base, identifier, password, timeout=timeout)
            headers = {"Authorization": f"Bearer {auth_token}"}
            resp = requests.get(url, params=params, headers=headers, timeout=timeout)
        resp.raise_for_status()
    except requests.ConnectionError as exc:
        raise requests.ConnectionError(
            f"Tidak dapat terhubung ke API backend Express di {url}. "
            f"Pastikan server backend sudah berjalan (mis. port 5000)."
        ) from exc
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code in (401, 403) and "Login otomatis ke" not in str(exc):
            detail = ""
            try:
                err_json = exc.response.json()
                if isinstance(err_json, dict):
                    detail = str(err_json.get("message") or err_json.get("error") or "").strip()
            except ValueError:
                detail = ""
            sfx = f" Pesan server: {detail}" if detail else ""
            if resolved_api_key:
                raise requests.HTTPError(
                    f"Akses ke {url} menggunakan x-api-key ditolak ({exc.response.status_code}). "
                    f"Pastikan DS_SERVICE_API_KEY sudah dipasang & di-redeploy di server backend, "
                    f"serta cocok dengan nilai di .env / Streamlit Secrets.{sfx}",
                    response=exc.response,
                ) from exc
            if exc.response.status_code == 401:
                raise requests.HTTPError(
                    f"Akses ke {url} membutuhkan autentikasi (401). "
                    f"Isi DS_SERVICE_API_KEY, EXPRESS_TOKEN, atau EXPRESS_EMAIL & EXPRESS_PASSWORD pada file .env.{sfx}",
                    response=exc.response,
                ) from exc
        raise

    df = normalize_api_payload(resp.json())
    # Terapkan juga penyaringan tanggal di sisi klien sebagai pengaman apabila endpoint API
    # mengembalikan seluruh histori tanpa memproses query string `start` dan `end`.
    return _filter_dates(df, start, end)


def _filter_dates(df: pd.DataFrame, start=None, end=None) -> pd.DataFrame:
    """Saring batas tanggal inklusif `[start, end]` pada level akuisisi data."""
    if df.empty:
        return df
    if start is not None:
        df = df[df["order_date"] >= pd.Timestamp(start)]
    if end is not None:
        df = df[df["order_date"] < pd.Timestamp(end) + pd.Timedelta(days=1)]
    return df


def get_order_items(start=None, end=None) -> pd.DataFrame:
    """Antarmuka utama pengambilan dataset pesanan (`COLUMNS`) bagi layer perhitungan & dashboard.

    Menggunakan lazy import pada modul `.mock` agar kode pembangkit data simulasi tidak ikut
    dimuat ke memori pada lingkungan produksi yang memakai `DATA_SOURCE=api`.
    """
    if is_mock_mode():
        from .mock import generate_mock_order_items

        return _filter_dates(generate_mock_order_items(), start, end)

    return load_from_api(start=start, end=end)
