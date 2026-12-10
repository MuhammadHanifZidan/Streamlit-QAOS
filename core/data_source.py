"""Modul Pengambilan & Normalisasi Data Terpusat (Single Point of Data Entry).

Tujuan Modul:
    Menjadi satu-satunya pintu masuk data (`get_order_items()`) bagi dashboard Streamlit,
    dengan sumber utama dari REST API backend (`GET /api/orders`) serta dukungan mode `mock`
    (data simulasi) apabila ingin menguji dashboard secara mandiri tanpa menyalakan server backend.

Keputusan Teknis Data Scientist:
    1. Normalisasi Payload API ke DataFrame Analitik:
       - Mengambil payload JSON bersarang (1 pesanan memuat daftar `items[]`) dari REST API,
         lalu meratakannya (flattening) menjadi 10 kolom standar (`COLUMNS`).
       - Menangani konversi tipe data numerik dari string JSON, penyetaraan variasi teks status
         produksi (`normalize_status`), dan konversi zona waktu UTC -> WIB (`Asia/Jakarta`)
         agar tanggal transaksi awal bulan tidak bergeser mundur H-1.
    2. Perlindungan Privasi Data / PII Stripping (Data Governance):
       Payload API mengandung data pribadi/sensitif pelanggan (Nama Customer, No. WhatsApp, Alamat).
       Sesuai prinsip etika Data Science, kolom-kolom PII tersebut sengaja TIDAK dimuat ke dalam
       skema `COLUMNS` karena tidak dibutuhkan untuk analisis agregat penjualan.
    3. Transparansi Sumber Data:
       Menyediakan fungsi `is_mock_mode()` agar UI dashboard selalu menampilkan label peringatan
       eksplisit ketika berjalan menggunakan data contoh (`USE_MOCK=true`), sehingga data simulasi
       tidak pernah disalahartikan sebagai data operasional nyata.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any
import pandas as pd
import requests

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_EXPRESS_URL = "http://localhost:5000"


def _load_dotenv(dotenv_path: Path) -> None:
    """Muat variabel dari file .env di root project tanpa menimpa env yang sudah ada."""
    if not dotenv_path.is_file():
        return
    try:
        lines = dotenv_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return

    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if not key:
            continue
        if len(val) >= 2 and val[0] == val[-1] and val[0] in {'"', "'"}:
            val = val[1:-1]
        os.environ.setdefault(key, val)


_load_dotenv(PROJECT_ROOT / ".env")


def is_mock_mode() -> bool:
    """Cek apakah aplikasi sedang menggunakan data contoh (mock/dummy).
    Digunakan UI untuk wajib menampilkan badge transparansi sumber data ke pengguna."""
    use_mock = os.getenv("USE_MOCK", "false").strip().lower() == "true"
    source = os.getenv("DATA_SOURCE", "mock" if use_mock else "api").strip().lower()
    return use_mock or source == "mock"


def get_active_data_source() -> str:
    """Tentukan mode sumber data aktif: 'api' (default integrasi backend) atau 'mock' (uji coba mandiri)."""
    if is_mock_mode():
        return "mock"
    return "api"


# Konstanta kompatibilitas untuk modul yang mengimpor langsung dari core.data_source
USE_MOCK = is_mock_mode()
DATA_SOURCE = get_active_data_source()
EXPRESS_URL = os.getenv("EXPRESS_URL", DEFAULT_EXPRESS_URL)
EXPRESS_TOKEN = os.getenv("EXPRESS_TOKEN", "")

_CACHED_LOGIN_TOKEN: str = ""

# Kontrak Skema Kanonis (10 Kolom Analitik Non-PII).
# Keputusan DS: Kolom identitas pelanggan (Nama, No. WA, Alamat) sengaja dibuang di sini
# demi menjaga privasi data UMKM & pelanggan (Data Minimization).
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
    """Standarisasi variasi penulisan status pesanan ke 5 kode siklus hidup standar.

    Keputusan Data Scientist (Data Cleaning pada Status Operasional):
    Pada respons API maupun transisi status di database backend OMS, satu tahap yang sama
    bisa memiliki label tampilan atau kode berbeda (mis. 'WAITING_DP', 'Quotation', 'Belum DP'
    -> semuanya bermakna pesanan belum masuk antrean karena tertahan di tahap awal/'draft').
    Penyeragaman ini mencegah pecahnya kategori pada grafik status & perhitungan KPI pipeline.
    """
    if val is None or pd.isna(val):
        return "draft"
    s = str(val).strip()
    if not s:
        return "draft"
    low = s.lower()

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
    return s


def _clean_text(val: Any) -> str | None:
    if val is None or pd.isna(val):
        return None
    s = str(val).strip()
    return s if s else None


def _clean_str(series: pd.Series) -> pd.Series:
    """Bersihkan whitespace di awal/akhir teks kategori (mis. 'Dryfit Grade A ' -> 'Dryfit Grade A')
    agar satu bahan yang sama tidak terhitung sebagai dua kategori berbeda saat `groupby`."""
    return series.astype("object").map(_clean_text)


def _to_numeric(series: pd.Series) -> pd.Series:
    """Konversi kolom angka/uang secara aman, menangani format mata uang lokal ('Rp 3.200.000')
    maupun tipe `numeric` PostgreSQL yang sering dikirim sebagai string di JSON API."""
    if pd.api.types.is_numeric_dtype(series):
        return pd.to_numeric(series, errors="coerce")
    cleaned = (
        series.astype(str)
        .str.replace(r"(?i)rp|\s", "", regex=True)
        .str.replace(r"\.(?=\d{3}(?:\D|$))", "", regex=True)
        .str.replace(",", ".", regex=False)
    )
    return pd.to_numeric(cleaned, errors="coerce")


def _empty_order_items_df() -> pd.DataFrame:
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
    """Pastikan tiap order_code punya order_id integer unik dan konsisten."""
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


# ---------- Integrasi HTTP API Backend Express (SmartOrder OMS) ----------
def _extract_saved_method(custom_print_notes: Any) -> str | None:
    """Ambil metode sablon/bordir kustom yang disimpan pada catatan item ('Metode: ...')."""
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
    """Parse tanggal format lokal Indonesia ('09 Des 2026') maupun timestamp ISO ber-timezone.

    Keputusan Data Scientist (Akurasi Timezone pada Time-Series):
    Backend Node.js/Express men-serialisasi kolom `DATE` PostgreSQL (zona waktu WIB / UTC+7) menjadi
    UTC ISO string (contoh: `2026-10-01 00:00 WIB` terkirim sebagai `2026-09-30T17:00:00.000Z`).
    Jika langsung dipotong tanggal UTC-nya tanpa dikonversi kembali ke `Asia/Jakarta`, transaksi
    tanggal 1 awal bulan akan bergeser mundur ke akhir bulan sebelumnya dan merusak laporan omzet bulanan!
    """
    text = _clean_text(val)
    if not text or text == "-":
        return pd.NaT

    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return pd.Timestamp(text)

    parts = text.replace(",", " ").split()
    if len(parts) == 3 and parts[0].isdigit() and re.fullmatch(r"\d{4}", parts[2]):
        month = _ID_MONTHS.get(parts[1].lower()[:3])
        if month:
            return pd.to_datetime(f"{parts[2]}-{month}-{parts[0].zfill(2)}", errors="coerce")

    try:
        ts = pd.Timestamp(text)
    except (ValueError, TypeError):
        return pd.NaT

    if ts.tzinfo is not None:
        tz_name = os.getenv("EXPRESS_TZ", "Asia/Jakarta").strip() or "Asia/Jakarta"
        ts = ts.tz_convert(tz_name).tz_localize(None)
    return ts.normalize()


def _parse_api_order_date(raw_val: Any, fallback_label: Any = None) -> pd.Timestamp:
    """Konversi tanggal dari JSON Express (termasuk UTC ISO dari kolom DATE Postgres) ke Timestamp lokal."""
    ts = _parse_id_date_str(raw_val)
    if pd.notna(ts):
        return ts
    return _parse_id_date_str(fallback_label)


def _parse_is_grosir(item: dict[str, Any]) -> bool:
    raw_flag = item.get("is_grosir_applied")
    if raw_flag is not None and not pd.isna(raw_flag):
        if isinstance(raw_flag, str):
            return raw_flag.strip().lower() in {"true", "1", "yes", "grosir"}
        return bool(raw_flag)
    tier = _clean_text(item.get("price_tier"))
    return bool(tier and tier.upper() == "GROSIR")


def _extract_item_line_total(item: dict[str, Any], qty_val: Any) -> Any:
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
    if isinstance(payload, list):
        return [r for r in payload if isinstance(r, dict)]
    if isinstance(payload, dict):
        for key in ("data", "orders", "items", "rows", "results"):
            if isinstance(payload.get(key), list):
                return [r for r in payload[key] if isinstance(r, dict)]
    raise ValueError("Respons API Express tidak berformat array JSON pesanan yang valid.")


def normalize_api_payload(payload: Any) -> pd.DataFrame:
    """Flattening (Denormalisasi) payload JSON bersarang dari `GET /api/orders` backend Web OMS
    menjadi tabel datar berstandar `COLUMNS` (1 baris = 1 item pesanan).

    Catatan Teknis DS:
    - Mengekstrak metode pengerjaan baik dari kolom `custom_method` maupun teks catatan kustom
      (`custom_print_notes` berformat 'Metode: ...') agar data teknik produksi tidak banyak yang NULL.
    - Tetap mempertahankan `raw_order_id` dari header pesanan (`orders.id`) sehingga meskipun 1 pesanan
      dipecah menjadi banyak baris ukuran (S/M/L/XL), modul `calculations.py` tetap menghitungnya
      sebagai 1 pesanan unik (`nunique('order_id')`).
    """
    records = _unwrap_api_records(payload)
    if not records:
        return _empty_order_items_df()

    rows: list[dict[str, Any]] = []
    for rec in records:
        is_nested_order = isinstance(rec.get("items"), list) or "dbId" in rec or "rawOrderDate" in rec
        if is_nested_order:
            raw_oid = rec.get("dbId") if rec.get("dbId") is not None else rec.get("order_id")
            order_code = (
                _clean_text(rec.get("id"))
                or _clean_text(rec.get("order_number"))
                or _clean_text(rec.get("order_code"))
                or (_clean_text(raw_oid))
            )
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
    """Bentuk URL endpoint pengambilan pesanan secara fleksibel dari konfigurasi `EXPRESS_URL`."""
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
    """Bentuk URL endpoint autentikasi JWT backend Express (`/api/auth/login`)."""
    base = (base_url or DEFAULT_EXPRESS_URL).strip().rstrip("/")
    for suffix in ("/api/orders", "/reports/order-items", "/api"):
        if base.lower().endswith(suffix):
            base = base[: -len(suffix)]
            break
    return f"{base}/api/auth/login"


def _login_for_token(base_url: str, identifier: str, password: str, timeout: int = 15) -> str:
    """Ambil dan simpan (cache) token JWT secara otomatis bila endpoint API membutuhkan autentikasi."""
    global _CACHED_LOGIN_TOKEN
    login_url = _build_login_url(base_url)
    resp = requests.post(
        login_url,
        json={"identifier": identifier, "password": password},
        timeout=timeout,
    )
    resp.raise_for_status()
    token = _clean_text(resp.json().get("token"))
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
) -> pd.DataFrame:
    """Ambil data pesanan dari endpoint Express.js (GET /api/orders) dan ubah ke DataFrame standar."""
    global _CACHED_LOGIN_TOKEN

    resolved_base = base_url if base_url is not None else os.getenv("EXPRESS_URL", DEFAULT_EXPRESS_URL)
    endpoint = os.getenv("EXPRESS_ORDERS_ENDPOINT", "")
    url = _build_orders_url(resolved_base, endpoint)

    explicit_token = token if token is not None else os.getenv("EXPRESS_TOKEN", "").strip()
    identifier = (os.getenv("EXPRESS_EMAIL") or os.getenv("EXPRESS_IDENTIFIER") or "").strip()
    password = os.getenv("EXPRESS_PASSWORD", "").strip()

    auth_token = explicit_token or _CACHED_LOGIN_TOKEN
    if not auth_token and identifier and password:
        auth_token = _login_for_token(resolved_base, identifier, password, timeout=timeout)

    params = {k: v for k, v in {"start": start, "end": end}.items() if v is not None and v != ""}
    headers = {"Authorization": f"Bearer {auth_token}"} if auth_token else {}

    try:
        resp = requests.get(url, params=params, headers=headers, timeout=timeout)
        if resp.status_code == 401 and not explicit_token and identifier and password:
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
        if exc.response is not None and exc.response.status_code == 401:
            raise requests.HTTPError(
                f"Akses ke {url} membutuhkan autentikasi (401). "
                f"Isi EXPRESS_TOKEN atau EXPRESS_EMAIL & EXPRESS_PASSWORD pada file .env.",
                response=exc.response,
            ) from exc
        raise

    df = normalize_api_payload(resp.json())
    return _filter_dates(df, start, end)


def _filter_dates(df: pd.DataFrame, start=None, end=None) -> pd.DataFrame:
    """Filter batas tanggal awal & akhir secara inklusif pada level sumber data."""
    if df.empty:
        return df
    if start is not None:
        df = df[df["order_date"] >= pd.Timestamp(start)]
    if end is not None:
        df = df[df["order_date"] < pd.Timestamp(end) + pd.Timedelta(days=1)]
    return df


def get_order_items(start=None, end=None) -> pd.DataFrame:
    """Fungsi facade utama: ambil dataset pesanan dari REST API backend (`DATA_SOURCE=api`)
    atau dari generator data simulasi (`USE_MOCK=true` / `DATA_SOURCE=mock`) dengan struktur kolom seragam."""
    if is_mock_mode():
        from .mock import generate_mock_order_items

        return _filter_dates(generate_mock_order_items(), start, end)

    return load_from_api(start=start, end=end)
