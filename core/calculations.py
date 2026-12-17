"""Modul transformasi data, perhitungan KPI, dan agregasi analitik penjualan.

Modul ini berfungsi sebagai layer analitik murni (pure analytical layer) yang
menerima `pandas.DataFrame` berstruktur kanonis dari `core.data_source` dan
mengembalikan struktur data primitif Python (`dict` atau `list[dict]`) siap pakai.

Prinsip desain yang diterapkan pada modul ini:
1. Decoupling & Reusability: Logika bisnis dan rumus statistik dipisahkan sepenuhnya
   dari kode antarmuka (Streamlit/HTML). Perubahan komponen visual atau migrasi ke
   framework lain di masa depan tidak akan memengaruhi konsistensi rumus metrik.
2. Deterministik & Mudah Diuji: Seluruh fungsi dirancang stateless tanpa efek samping
   (tidak memodifikasi DataFrame input secara in-place), sehingga setiap skenario
   perhitungan dan edge-case dapat divalidasi otomatis melalui `pytest`.
3. Integritas Metrik Finansial: Analisis nilai transaksi menggunakan Gross Revenue
   (`line_total`), bukan Net Profit. Data operasional OMS saat ini belum mencatat
   Harga Pokok Produksi (HPP) per item secara aktual, sehingga penggunaan asumsi
   margin statis dihindari agar laporan tidak memberikan estimasi laba yang menyesatkan.
"""

# pandas digunakan sebagai engine utama manipulasi data tabular secara ter-vektorisasi,
# mencakup koersi tipe data, boolean indexing, agregasi relasional (groupby), serta
# operasi deret waktu berbasis kalender (DatetimeIndex & resampling).
import pandas as pd

# Label sentinel untuk imputasi missing values pada dimensi kategorikal.
UNKNOWN = "Tidak diketahui"
CATEGORY_COLS = ["produk", "teknik", "material"]

# Pesanan batal dikecualikan pada filter default agar nilai transaksi yang gagal
# tidak mendistorsi perhitungan omzet aktual maupun estimasi beban produksi.
DEFAULT_EXCLUDED_STATUS = ("cancelled",)

# Pemetaan kode status internal ke label tampilan Bahasa Indonesia.
# Urutan key sengaja mengikuti tahapan siklus hidup pesanan (order fulfillment lifecycle)
# dari hulu ke hilir agar urutan kategori pada grafik maupun legenda tetap kronologis,
# bukan terurut abjad.
STATUS_LABELS = {
    "draft": "Draft",
    "confirmed": "Dikonfirmasi",
    "production": "Produksi",
    "finished": "Selesai",
    "cancelled": "Dibatalkan",
}

# Pengelompokan status aktif untuk pemantauan beban antrean operasional (Work-in-Progress / WIP):
# membedakan pesanan yang masih tertahan secara administratif/pengiriman vs sedang diproses mesin.
WAITING_STATUS = ("draft", "confirmed")
PRODUCTION_STATUS = ("production",)
ACTIVE_STATUS = WAITING_STATUS + PRODUCTION_STATUS


def clean(df: pd.DataFrame) -> pd.DataFrame:
    """Standarisasi tipe data kolom analitik dan tangani nilai kosong (missing values).

    Catatan metodologi:
    - Baris dengan kolom kategori kosong (`produk`, `teknik`, `material`) tidak dibuang
      menggunakan listwise deletion (`dropna`), melainkan diimputasi menjadi `'Tidak diketahui'`.
      Penghapusan baris akan memicu bias negatif (underestimation) pada total revenue dan
      kuantitas karena transaksi finansial pada baris tersebut tetap sah.
    - Melakukan penyalinan eksplisit (`df.copy()`) di awal agar objek DataFrame asli yang
      tersimpan pada memori cache (`@st.cache_data`) tidak termutasi lintas eksekusi.
    """
    d = df.copy()

    # Pastikan kolom waktu bertipe datetime64 agar mendukung operasi accessor `.dt` dan resampling.
    d["order_date"] = pd.to_datetime(d["order_date"])

    # Koersi defensif (`errors="coerce"`): nilai korup/non-numerik diubah menjadi NaN lalu
    # diisi nilai netral 0 agar agregasi penjumlahan tidak gagal di tengah pipeline.
    d["line_total"] = pd.to_numeric(d["line_total"], errors="coerce").fillna(0.0)
    d["quantity"] = pd.to_numeric(d["quantity"], errors="coerce").fillna(0).astype(int)

    # Normalisasi teks kategorikal: cast ke `object` terlebih dahulu untuk menghindari
    # batasan kategori baru apabila input bertipe `pd.Categorical`, pangkas spasi berlebih,
    # lalu ganti nilai NULL atau string kosong dengan konstanta UNKNOWN secara vectorized.
    for c in CATEGORY_COLS:
        s = d[c].astype("object").map(lambda v: v.strip() if isinstance(v, str) else v)
        d[c] = s.where(s.notna() & (s != ""), UNKNOWN)
    return d


def apply_filters(df, start=None, end=None, status=None, produk=None, teknik=None):
    """Saring dataset secara terpusat berdasarkan rentang tanggal, status, produk, dan teknik.

    Parameter `start` dan `end` diperlakukan inklusif penuh. Jika `status` bernilai `None`,
    fungsi otomatis menerapkan filter bisnis standar (mengecualikan pesanan `cancelled`);
    namun jika `status` berupa koleksi kosong `[]` (misal pengguna melepas semua centang
    filter di UI), hasil yang dikembalikan adalah DataFrame kosong sesuai ekspektasi filter.
    """
    d = clean(df)

    # Bedakan antara `status is None` (gunakan aturan bisnis default) dengan list kosong `[]`.
    if status is None:
        d = d[~d["status"].isin(DEFAULT_EXCLUDED_STATUS)]
    else:
        d = d[d["status"].isin(status)]

    # Gunakan interval setengah terbuka [start, end + 1 hari) agar baris data yang memiliki
    # komponen jam/menit pada tanggal `end` (misal 2026-03-31 14:30:00) tidak ikut terpotong.
    if start is not None:
        d = d[d["order_date"] >= pd.Timestamp(start)]
    if end is not None:
        d = d[d["order_date"] < pd.Timestamp(end) + pd.Timedelta(days=1)]

    # Filter dimensi produk & teknik hanya diterapkan bila daftar pilihan tidak kosong.
    if produk:
        d = d[d["produk"].isin(produk)]
    if teknik:
        d = d[d["teknik"].isin(teknik)]
    return d


def kpi(d: pd.DataFrame) -> dict:
    """Hitung empat metrik kinerja utama: Total Pesanan, Total Revenue, Total Kuantitas, dan AOV.

    Perhatian terkait granularitas data (data grain):
    Satu baris pada `d` merepresentasikan satu item/varian pesanan (`order_items`), bukan satu
    nota transaksi (`orders`). Oleh sebab itu, perhitungan jumlah pesanan wajib menggunakan
    kardinalitas unik `nunique("order_id")`. Penggunaan `len(d)` akan menyebabkan double-counting
    pada pesanan multi-item dan menekan nilai Average Order Value (AOV) secara semu.
    """
    n_orders = int(d["order_id"].nunique())
    revenue = float(d["line_total"].sum())
    return {
        "total_pesanan": n_orders,
        "total_revenue": revenue,
        "total_quantity": int(d["quantity"].sum()),
        # Guard pembagian nol ketika hasil filter tidak menyisakan pesanan sama sekali.
        "avg_order_value": revenue / n_orders if n_orders else 0.0,
    }


def sales_trend(d: pd.DataFrame) -> list[dict]:
    """Agregasi deret waktu (time-series) total revenue ke frekuensi bulanan.

    Menggunakan metode `resample("MS")` (Month Start) alih-alih `groupby` string bulan biasa.
    Resampling berbasis indeks kalender menjamin bulan tanpa transaksi di tengah rentang waktu
    tetap terisi nilai `0.0` (zero-filling), sehingga jarak sumbu waktu tetap proporsional dan
    kemiringan garis tren tidak terdistorsi akibat lompatan bulan kosong.
    """
    if d.empty:
        return []
    s = d.set_index("order_date")["line_total"].resample("MS").sum()
    return [{"period": p.strftime("%Y-%m"), "value": float(v)} for p, v in s.items()]


def orders_per_month(d: pd.DataFrame) -> list[dict]:
    """Hitung volume pesanan unik bulanan dengan pengisian bulan kosong (zero-filling).

    Digunakan saat mode grafik volume pesanan diatur ke tampilan Bulanan (default otomatis
    ketika histori data yang dianalisis masih berada dalam satu tahun kalender).
    """
    if d.empty:
        return []
    s = d.set_index("order_date")["order_id"].resample("MS").nunique()
    return [{"period": p.strftime("%Y-%m"), "value": int(v)} for p, v in s.items()]


def orders_per_year(d: pd.DataFrame) -> list[dict]:
    """Hitung volume pesanan unik tahunan untuk analisis pertumbuhan Year-over-Year (YoY)."""
    if d.empty:
        return []
    s = d.groupby(d["order_date"].dt.year)["order_id"].nunique()
    # Reindex menggunakan deret tahun kontinu dari tahun paling awal hingga terbaru agar
    # tahun yang tidak memiliki pesanan di tengah histori tetap muncul dengan nilai 0.
    s = s.reindex(range(int(s.index.min()), int(s.index.max()) + 1), fill_value=0)
    return [{"period": str(y), "value": int(v)} for y, v in s.items()]


def share_by(d: pd.DataFrame, col: str, metric: str = "quantity", top_n: int = 6) -> list[dict]:
    """Hitung distribusi kontribusi per kategori dengan pembatasan kardinalitas (`top_n`).

    Mendukung dua jenis agregasi sesuai konteks analisis:
    - `metric="orders"`: menghitung jumlah nota unik (`nunique("order_id")`), tepat untuk
      mengukur frekuensi setup kerja per teknik produksi (misal Sablon vs Bordir).
    - `metric="quantity"` atau `"line_total"`: menjumlahkan volume fisik (pcs) atau nilai uang.

    Jika jumlah kategori aktif melebihi `top_n`, ekor distribusi (long tail) digabungkan ke
    dalam bucket `'Lainnya'` agar visualisasi proporsi (Donut Chart) terhindar dari overplotting
    tanpa mengubah total populasi (tetap merepresentasikan 100% data).
    """
    if d.empty:
        return []
    if metric == "orders":
        s = d.groupby(col)["order_id"].nunique()
    else:
        s = d.groupby(col)[metric].sum()

    # Buang kategori bernilai <= 0 lalu urutkan menurun dari kontributor terbesar.
    s = s[s > 0].sort_values(ascending=False)

    # Tail aggregation untuk menjaga keterbacaan jumlah irisan kategori pada chart.
    if len(s) > top_n:
        s = pd.concat([s.head(top_n), pd.Series({"Lainnya": s.iloc[top_n:].sum()})])
    return [{"label": str(k), "value": float(v)} for k, v in s.items()]


def treemap(d: pd.DataFrame, metric: str = "line_total") -> list[dict]:
    """Agregasi hierarkis dua tingkat (`produk` -> `material`) untuk pemetaan kontribusi nilai.

    Berguna untuk mengidentifikasi pasangan produk dan bahan baku utama penyumbang omzet
    (analisis Pareto / perencanaan prioritas stok bahan baku konveksi).
    """
    if d.empty:
        return []
    g = d.groupby(["produk", "material"])[metric].sum().reset_index()
    # Hanya sertakan sel bernilai positif karena algoritma geometri treemap membutuhkan luas > 0.
    g = g[g[metric] > 0].rename(columns={metric: "value"})
    return g.to_dict("records")


# ---------- Komparasi Periode & Analitik Operasional ----------
def pct_change(current: float, previous: float | None) -> float | None:
    """Hitung persentase perubahan relatif terhadap nilai periode dasar (`previous`).

    Mengembalikan `None` apabila nilai pembanding kosong atau `0` untuk menghindari
    `ZeroDivisionError` maupun angka pertumbuhan tak hingga yang tidak bermakna secara statistik.
    """
    if not previous:
        return None
    return (current - previous) / previous * 100


def previous_period(start, end) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Hitung batas tanggal periode pembanding tepat sebelum `start` dengan durasi hari setara.

    Normalisasi ke jam 00:00:00 (`.normalize()`) memastikan selisih durasi (`n_days`) dihitung
    murni berdasarkan jumlah hari kalender inklusif. Pendekatan durasi identik (misal 14 hari
    dibandingkan dengan 14 hari tepat sebelumnya) menjaga keadilan komparasi period-over-period.
    """
    start, end = pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize()
    n_days = (end - start).days + 1
    prev_end = start - pd.Timedelta(days=1)
    return prev_end - pd.Timedelta(days=n_days - 1), prev_end


def kpi_comparison(df: pd.DataFrame, start, end, status=None, produk=None, teknik=None) -> dict:
    """Komparasi metrik KPI periode aktif terhadap periode sebelumnya dengan filter dimensi identik.

    Penting bagi pengembangan lanjutan: parameter `df` yang dikirim ke fungsi ini harus berupa
    dataset mentah/lengkap sebelum dipotong tanggal (`raw`), BUKAN DataFrame yang sudah difilter
    ke rentang `[start, end]`, agar jendela `previous_period` tetap bisa mengakses histori sebelumnya.
    """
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
    """Proyeksikan granularitas data dari level item kembali ke level header pesanan (`order_id`).

    Digunakan oleh seluruh fungsi berorientasi status operasional karena status pengerjaan
    melekat pada dokumen pesanan, sehingga pesanan berisi 5 baris ukuran tetap harus dihitung
    sebagai 1 unit antrean kerja.
    """
    return d.drop_duplicates("order_id")


def status_summary(d: pd.DataFrame) -> list[dict]:
    """Hitung distribusi jumlah dan persentase pesanan unik pada setiap tahap status."""
    if d.empty:
        return []
    s = _orders(d)["status"].value_counts()

    # Pertahankan urutan siklus hidup pesanan dari STATUS_LABELS; apabila suatu saat backend
    # menambah kode status baru yang belum terdaftar, tetap tampilkan di urutan akhir secara terurut.
    order = [k for k in STATUS_LABELS if k in s.index] + sorted(k for k in s.index if k not in STATUS_LABELS)
    total = int(s.sum())
    return [
        {
            "status": k,
            "label": STATUS_LABELS.get(k, str(k)),
            "value": int(s[k]),
            "pct": s[k] / total * 100,
        }
        for k in order
    ]


def pipeline_kpi(d: pd.DataFrame) -> dict:
    """Evaluasi komposisi antrean operasional aktif (Work-in-Progress) di luar pesanan selesai/batal.

    Memisahkan beban aktif menjadi dua kelompok tindak lanjut operasional:
    - `dalam_produksi`: pesanan yang sedang menyerap kapasitas mesin/operator lantai produksi.
    - `menunggu_produksi`: pesanan aktif non-produksi (`draft` / menunggu DP & `confirmed` / siap kirim).
    """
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
    """Ekstrak jendela tren `months` bulan terakhir beserta laju pertumbuhan terhadap jendela sebelumnya.

    Perhitungan pembanding (`prev_total`) hanya diaktifkan apabila panjang histori mencapai minimal
    `2 * months` bulan penuh, guna mencegah bias perbandingan antara 6 bulan penuh melawan histori
    parsial (misal baru berjalan 1-2 bulan).
    """
    t = sales_trend(d)
    points = t[-months:]
    prev = t[-2 * months : -months] if len(t) >= 2 * months else []
    total = float(sum(p["value"] for p in points))
    prev_total = float(sum(p["value"] for p in prev)) if prev else None
    return {
        "points": points,
        "total": total,
        "previous_total": prev_total,
        "change_pct": pct_change(total, prev_total),
    }


def daily_activity(d: pd.DataFrame, days: int = 7, end=None) -> list[dict]:
    """Agregasi frekuensi pesanan unik dan nilai revenue harian selama `days` hari terakhir.

    Melengkapi tren makro bulanan dengan resolusi harian untuk mendeteksi fluktuasi jangka pendek.
    Jika batas `end` tidak ditentukan, titik acuan diambil dari tanggal transaksi maksimum pada
    data (bukan `datetime.today()`), sehingga evaluasi pada filter periode historis masa lalu
    tetap menampilkan 7 hari terakhir dari rentang tersebut secara relevan.
    """
    if end is None:
        if d.empty:
            return []
        end = d["order_date"].max()

    # Bangun grid tanggal harian lengkap selama `days` hari terakhir berakhir di `end`.
    end = pd.Timestamp(end).normalize()
    idx = pd.date_range(end - pd.Timedelta(days=days - 1), end, freq="D")

    # Potong subset data dalam jendela waktu, normalisasi jam transaksi ke pukul 00:00,
    # lalu reindex ke `idx` agar hari tanpa pesanan tetap muncul eksplisit bernilai 0.
    w = d[(d["order_date"] >= idx[0]) & (d["order_date"] < end + pd.Timedelta(days=1))]
    day = w["order_date"].dt.normalize()
    orders = w.groupby(day)["order_id"].nunique().reindex(idx, fill_value=0)
    revenue = w.groupby(day)["line_total"].sum().reindex(idx, fill_value=0.0)
    return [
        {"date": p.strftime("%Y-%m-%d"), "orders": int(orders[p]), "revenue": float(revenue[p])}
        for p in idx
    ]


def product_popularity(d: pd.DataFrame, metric: str = "orders") -> list[dict]:
    """Hitung peringkat kontribusi dan proporsi relatif tiap kategori produk (total = 100%).

    Catatan interpretasi: ketika `metric="orders"`, satu nota pesanan yang memuat dua jenis
    produk berbeda (misal Kaos dan Hoodie) akan dihitung berkontribusi pada kedua kategori
    tersebut. Pembagi `total = s.sum()` menormalisasi kemunculan lintas kategori tersebut
    menjadi pangsa frekuensi relatif yang berjumlah tepat 100%.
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
