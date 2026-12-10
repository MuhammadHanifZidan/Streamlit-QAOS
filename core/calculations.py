"""Modul Perhitungan & Agregasi Analitik (Data Science Core Layer).

Tujuan Modul:
    Menyediakan fungsi hitung murni (pure functions): DataFrame masuk -> dict/list keluar.

Keputusan Arsitektur Data Scientist (Kenapa dipisah dari `dashboard/`?):
    1. Separation of Concerns: Memisahkan logika bisnis & matematika statistik dari kode
       presentasi UI (Streamlit/HTML). Jika tampilan diubah atau diintegrasikan ke API lain,
       rumus metrik tidak perlu ditulis ulang dan bebas risiko selisih hitung.
    2. Testability: Fungsi murni tanpa dependensi UI dapat divalidasi secara otomatis
       menggunakan unit test (`pytest`) untuk menjamin akurasi angka sebelum disajikan ke UMKM.
    3. Pemilihan Metrik Utama (Revenue vs Profit): Metrik finansial utama menggunakan
       Gross Revenue (`line_total` = nilai item pesanan), bukan Laba Bersih (Profit), karena
       pencatatan operasional UMKM belum memuat Harga Pokok Produksi (HPP) per item. Sesuai
       prinsip integritas data, kita tidak mengasumsikan margin fiktif agar analisis tetap faktual.
"""
import pandas as pd

# Konstanta standar untuk menangani missing values (NULL) pada data kategorikal
UNKNOWN = "Tidak diketahui"
CATEGORY_COLS = ["produk", "teknik", "material"]

# Keputusan DS: Pesanan berstatus 'cancelled' dikecualikan secara default agar tidak terjadi
# overestimation (gelembung semu) pada perhitungan omzet maupun beban kapasitas produksi.
DEFAULT_EXCLUDED_STATUS = ("cancelled",)

# Urutan dictionary sengaja disusun mengikuti siklus hidup pesanan (order lifecycle)
# dari hulu (draft) ke hilir (finished/cancelled) agar urutan kategori di grafik konsisten.
STATUS_LABELS = {
    "draft": "Draft",
    "confirmed": "Dikonfirmasi",
    "production": "Produksi",
    "finished": "Selesai",
    "cancelled": "Dibatalkan",
}

# Pengelompokan status operasional untuk memantau bottleneck antrean produksi (WIP / Pipeline)
WAITING_STATUS = ("draft", "confirmed")    # pesanan masuk namun belum dikerjakan mesin/operator
PRODUCTION_STATUS = ("production",)        # pesanan sedang dikerjakan di lantai produksi
ACTIVE_STATUS = WAITING_STATUS + PRODUCTION_STATUS


def clean(df: pd.DataFrame) -> pd.DataFrame:
    """Tahap Data Cleaning akhir: memastikan tipe data konsisten & menangani missing values.

    Keputusan Data Scientist:
    - Nilai kosong/NULL pada kolom kategori (`produk`, `teknik`, `material`) diimputasi menjadi
      label eksplisit 'Tidak diketahui' (bukan di-drop dengan `dropna()`). Alasannya: membuang
      baris yang kategorinya kosong akan ikut menghilangkan nilai transaksi (`line_total`) dan
      kuantitas pesanan yang valid, sehingga total omzet menjadi tidak akurat.
    - Menyalin DataFrame (`df.copy()`) agar fungsi bersifat immutable (tidak merusak data mentah di cache).
    """
    d = df.copy()
    d["order_date"] = pd.to_datetime(d["order_date"])
    d["line_total"] = pd.to_numeric(d["line_total"], errors="coerce").fillna(0.0)
    d["quantity"] = pd.to_numeric(d["quantity"], errors="coerce").fillna(0).astype(int)
    for c in CATEGORY_COLS:
        s = d[c].astype("object").map(lambda v: v.strip() if isinstance(v, str) else v)
        d[c] = s.where(s.notna() & (s != ""), UNKNOWN)
    return d


def apply_filters(df, start=None, end=None, status=None, produk=None, teknik=None):
    """Terapkan filter analisis secara terpusat (periode tanggal inklusif, status, produk, teknik).

    Catatan Teknis DS:
    - Batas akhir tanggal (`end`) digeser `< end + 1 hari` agar transaksi yang memiliki jam
      (timestamp selain 00:00:00) pada tanggal terakhir tetap terhitung penuh (inklusif).
    - Jika `status=None`, otomatis membuang pesanan batal (`DEFAULT_EXCLUDED_STATUS`).
    """
    d = clean(df)
    if status is None:
        d = d[~d["status"].isin(DEFAULT_EXCLUDED_STATUS)]
    else:
        d = d[d["status"].isin(status)]
    if start is not None:
        d = d[d["order_date"] >= pd.Timestamp(start)]
    if end is not None:
        d = d[d["order_date"] < pd.Timestamp(end) + pd.Timedelta(days=1)]
    if produk:
        d = d[d["produk"].isin(produk)]
    if teknik:
        d = d[d["teknik"].isin(teknik)]
    return d


def kpi(d: pd.DataFrame) -> dict:
    """Hitung 4 metrik utama (Key Performance Indicators): Pesanan, Revenue, Kuantitas, dan AOV.

    Keputusan Data Scientist (Pencegahan Double-Counting):
    - Granularitas tabel berada pada level rincian item/ukuran (`order_items`), di mana 1 nota
      pesanan (`order_id`) bisa terdiri dari beberapa baris ukuran/produk.
    - Oleh karena itu, `total_pesanan` WAJIB dihitung dengan `nunique("order_id")`, bukan `len(d)`.
      Jika memakai `len(d)`, jumlah pesanan akan membengkak dan nilai Rata-rata Pesanan
      (Average Order Value / AOV = Revenue / Total Pesanan) akan terdistorsi menjadi terlalu kecil.
    """
    n_orders = int(d["order_id"].nunique())
    revenue = float(d["line_total"].sum())
    return {
        "total_pesanan": n_orders,
        "total_revenue": revenue,
        "total_quantity": int(d["quantity"].sum()),
        "avg_order_value": revenue / n_orders if n_orders else 0.0,
    }


def sales_trend(d: pd.DataFrame) -> list[dict]:
    """Agregasi deret waktu (time-series) Revenue per bulan untuk grafik garis tren penjualan.

    Keputusan Data Scientist:
    - Menggunakan `resample("MS")` (Month Start) agar bulan di tengah rentang yang tidak memiliki
      transaksi tetap muncul dengan nilai `0.0` (zero-filling). Dalam visualisasi time-series,
      melewatkan bulan kosong akan memalsukan kemiringan garis tren dan menyembunyikan periode sepi.
    """
    if d.empty:
        return []
    s = d.set_index("order_date")["line_total"].resample("MS").sum()
    return [{"period": p.strftime("%Y-%m"), "value": float(v)} for p, v in s.items()]


def orders_per_year(d: pd.DataFrame) -> list[dict]:
    """Agregasi jumlah pesanan unik (`nunique`) per tahun untuk evaluasi pertumbuhan jangka panjang (YoY).

    Catatan DS: `reindex` memastikan tahun tanpa transaksi di tengah rentang historis tetap tampil `0`.
    """
    if d.empty:
        return []
    s = d.groupby(d["order_date"].dt.year)["order_id"].nunique()
    s = s.reindex(range(int(s.index.min()), int(s.index.max()) + 1), fill_value=0)
    return [{"period": str(y), "value": int(v)} for y, v in s.items()]


def share_by(d: pd.DataFrame, col: str, metric: str = "quantity", top_n: int = 6) -> list[dict]:
    """Hitung distribusi proporsi per kategori untuk visualisasi Donut Chart.

    Keputusan Data Scientist:
    - Mendukung pemilihan metrik yang sesuai konteks pertanyaan bisnis:
      * `quantity` (pcs) dipakai untuk 'Produk Terlaris' agar mencerminkan beban fisik produksi.
      * `orders` (pesanan unik) dipakai untuk 'Jenis Teknik' agar mencerminkan frekuensi setup desain/mesin.
    - Membatasi kategori maksimal `top_n=6` dan menggabungkan sisanya ke dalam 'Lainnya' (tail grouping)
      agar Donut Chart tidak mengalami visual clutter (terlalu banyak irisan kecil yang sulit dibaca).
    """
    if d.empty:
        return []
    if metric == "orders":
        s = d.groupby(col)["order_id"].nunique()
    else:
        s = d.groupby(col)[metric].sum()
    s = s[s > 0].sort_values(ascending=False)
    if len(s) > top_n:
        s = pd.concat([s.head(top_n), pd.Series({"Lainnya": s.iloc[top_n:].sum()})])
    return [{"label": str(k), "value": float(v)} for k, v in s.items()]


def treemap(d: pd.DataFrame, metric: str = "line_total") -> list[dict]:
    """Agregasi hierarki 2 level (Produk -> Material) berdasarkan Revenue untuk visualisasi Treemap.

    Keputusan Data Scientist:
    - Digunakan untuk menjawab kombinasi produk dan bahan baku mana yang menjadi penyumbang omzet
      terbesar (cash cow), sehingga UMKM tahu prioritas stok kain/bahan yang tidak boleh kosong.
    """
    if d.empty:
        return []
    g = d.groupby(["produk", "material"])[metric].sum().reset_index()
    g = g[g[metric] > 0].rename(columns={metric: "value"})
    return g.to_dict("records")


# ---------- Metrik Komparasi Periode & Operasional (Dashboard 2 / Executive View) ----------
def pct_change(current: float, previous: float | None) -> float | None:
    """Hitung laju pertumbuhan relatif (%). Mengembalikan `None` bila nilai dasar 0/kosong
    untuk mencegah error pembagian nol (ZeroDivisionError) atau angka persentase tak hingga."""
    if not previous:
        return None
    return (current - previous) / previous * 100


def previous_period(start, end) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Tentukan rentang tanggal pembanding tepat sebelum `start` dengan durasi hari yang identik.

    Keputusan Data Scientist (Apple-to-Apple Comparison):
    - Jika user memfilter 14 hari, maka pembandingnya wajib 14 hari tepat sebelumnya (bukan 1 bulan penuh),
      agar indikator kenaikan/penurunan (%) pada kartu KPI adil dan tidak bias durasi waktu.
    """
    start, end = pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize()
    n_days = (end - start).days + 1
    prev_end = start - pd.Timedelta(days=1)
    return prev_end - pd.Timedelta(days=n_days - 1), prev_end


def kpi_comparison(df: pd.DataFrame, start, end, status=None, produk=None, teknik=None) -> dict:
    """Bandingkan KPI periode terpilih terhadap periode sebelumnya dengan filter kategori yang sama."""
    current = kpi(apply_filters(df, start, end, status, produk, teknik))
    prev_start, prev_end = previous_period(start, end)
    previous = kpi(apply_filters(df, prev_start, prev_end, status, produk, teknik))
    return {
        "current": current,
        "previous": previous,
        "change_pct": {k: pct_change(current[k], previous[k]) for k in current},
        "previous_start": prev_start,
        "previous_end": prev_end,
    }


def _orders(d: pd.DataFrame) -> pd.DataFrame:
    """Deduplikasi ke level header pesanan (1 baris = 1 `order_id`).
    Penting karena atribut `status` melekat pada invoice/pesanan, bukan per baris item baju."""
    return d.drop_duplicates("order_id")


def status_summary(d: pd.DataFrame) -> list[dict]:
    """Distribusi jumlah & persentase pesanan unik per status untuk memantau kesehatan pemenuhan order."""
    if d.empty:
        return []
    s = _orders(d)["status"].value_counts()
    order = [k for k in STATUS_LABELS if k in s.index] + sorted(k for k in s.index if k not in STATUS_LABELS)
    total = int(s.sum())
    return [{"status": k, "label": STATUS_LABELS.get(k, str(k)), "value": int(s[k]),
             "pct": s[k] / total * 100} for k in order]


def pipeline_kpi(d: pd.DataFrame) -> dict:
    """Hitung beban antrean operasional aktif (Work-in-Progress):
    memisahkan pesanan yang sudah di mesin produksi vs tertahan di tahap awal (menunggu DP / siap kirim)."""
    counts = _orders(d)["status"].value_counts()
    n = {k: int(counts.get(k, 0)) for k in ACTIVE_STATUS}
    produksi = sum(n[k] for k in PRODUCTION_STATUS)
    menunggu = sum(n[k] for k in WAITING_STATUS)
    aktif = produksi + menunggu
    return {
        "dalam_produksi": produksi,
        "menunggu_produksi": menunggu,
        "draft": n["draft"],
        "confirmed": n["confirmed"],
        "total_aktif": aktif,
        "pct_produksi_dari_aktif": produksi / aktif * 100 if aktif else 0.0,
    }


def recent_trend(d: pd.DataFrame, months: int = 6) -> dict:
    """Ambil jendela tren N bulan terakhir (default 6 bulan) beserta persentase pertumbuhan
    terhadap jendela N bulan sebelumnya untuk pemantauan momentum jangka menengah."""
    t = sales_trend(d)
    points = t[-months:]
    prev = t[-2 * months:-months] if len(t) >= 2 * months else []
    total = float(sum(p["value"] for p in points))
    prev_total = float(sum(p["value"] for p in prev)) if prev else None
    return {"points": points, "total": total, "previous_total": prev_total,
            "change_pct": pct_change(total, prev_total)}


def daily_activity(d: pd.DataFrame, days: int = 7, end=None) -> list[dict]:
    """Agregasi frekuensi pesanan & revenue harian selama `days` (7 hari) terakhir hingga batas `end`.

    Keputusan Data Scientist:
    - Melengkapi grafik tren bulanan dengan resolusi harian (7 hari terakhir) agar admin operasional
      UMKM dapat mendeteksi lonjakan order harian terbaru maupun hari kosong tanpa transaksi.
    """
    if end is None:
        if d.empty:
            return []
        end = d["order_date"].max()
    end = pd.Timestamp(end).normalize()
    idx = pd.date_range(end - pd.Timedelta(days=days - 1), end, freq="D")
    w = d[(d["order_date"] >= idx[0]) & (d["order_date"] < end + pd.Timedelta(days=1))]
    day = w["order_date"].dt.normalize()
    orders = w.groupby(day)["order_id"].nunique().reindex(idx, fill_value=0)
    revenue = w.groupby(day)["line_total"].sum().reindex(idx, fill_value=0.0)
    return [{"date": p.strftime("%Y-%m-%d"), "orders": int(orders[p]), "revenue": float(revenue[p])}
            for p in idx]


def product_popularity(d: pd.DataFrame, metric: str = "orders") -> list[dict]:
    """Hitung peringkat & persentase kontribusi tiap kategori produk (total = 100%).

    Catatan DS: Saat `metric='orders'`, pesanan yang memuat >1 jenis produk dihitung muncul pada
    masing-masing kategori produknya, lalu dinormalisasi terhadap total kemunculan agar proporsi bar 100%.
    """
    if d.empty:
        return []
    if metric == "orders":
        s = d.groupby("produk")["order_id"].nunique()
    else:
        s = d.groupby("produk")[metric].sum()
    s = s[s > 0].sort_values(ascending=False)
    total = s.sum()
    return [{"label": str(k), "value": float(v), "pct": float(v / total * 100)} for k, v in s.items()]