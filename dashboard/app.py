"""Entrypoint aplikasi Streamlit dan orkestrator manajemen state dashboard analitik.

Modul ini bertindak sebagai layer pengontrol (controller) yang menghubungkan pipeline
akuisisi & perhitungan metrik pada paket `core/` dengan komponen visualisasi HTML/SVG
pada `dashboard1_ui.py` dan `dashboard2_ui.py`.

Arsitektur penyajian informasi dibagi menjadi dua perspektif analitik sesuai horison keputusan:
1. Dashboard 1 (Evaluasi Historis & Strategi Produk-Material):
   Berfokus pada analisis makro jangka panjang—meliputi tren revenue bulanan, pertumbuhan
   volume pesanan tahunan (YoY), proporsi beban produksi fisik (`quantity`), pemetaan konsentrasi
   omzet hierarkis `Produk -> Material` (Treemap untuk prioritas stok bahan baku), serta distribusi
   frekuensi kerja per teknik produksi (`orders`).
2. Dashboard 2 (Ringkasan Eksekutif & Pemantauan Operasional):
   Berfokus pada kendali operasional harian—meliputi beban antrean produksi aktif (Work-in-Progress)
   vs pesanan tertahan DP/pengiriman, perbandingan momentum 6 bulan terhadap aktivitas harian 7 hari
   terakhir, kesehatan pemenuhan status pesanan, dan pangsa permintaan kategori produk.

Mendukung dua mode pemanggilan:
- Mode eksplorasi mandiri: menampilkan Sidebar + navigasi 2 Tab (`streamlit run dashboard/app.py`).
- Mode integrasi headless (`?view=1` atau `?view=2`): menyembunyikan elemen kerangka Streamlit
  agar dashboard dapat disematkan secara mulus ke dalam `<iframe>` aplikasi Web OMS utama.
"""
import importlib
import sys
from pathlib import Path

# Tambahkan direktori root proyek ke `sys.path` karena saat Streamlit mengeksekusi
# `dashboard/app.py`, working import path default berada di folder `dashboard/`.
# Langkah ini menjamin paket internal `core` selalu dapat diimpor secara konsisten.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Pustaka eksternal & framework UI:
# - `pandas`: validasi dan konversi batas parameter tanggal dari query string URL maupun widget.
# - `requests`: menangkap kelas exception jaringan/HTTP secara spesifik pada batas antarmuka pengguna.
# - `streamlit`: manajemen siklus hidup reaktif, caching memori berjangka (TTL), state sesi, dan filter UI.
# - `components`: fallback perenderan kontainer HTML terisolasi untuk kompatibilitas lintas versi Streamlit.
import pandas as pd
import requests
import streamlit as st
import streamlit.components.v1 as components

from core import calculations as calc
from core import data_source as ds
import dashboard.dashboard1_ui as d1_ui
from dashboard.dashboard2_ui import (
    STATUS_META,
    build_dashboard2_html,
    build_filter_header_html,
    get_dashboard2_filter_css,
    get_iframe_target,
    parse_csv_query,
    summarize_filter_selection,
    wrap_for_streamlit_html,
)

# Jaga kompatibilitas hot-reload Streamlit: muat ulang modul internal apabila file sumbernya di disk
# baru saja diperbarui saat proses server Streamlit sudah berjalan.
def _hot_reload_if_updated(mod):
    src = getattr(mod, "__file__", None)
    if not src:
        return mod
    try:
        mtime = Path(src).stat().st_mtime
    except OSError:
        return mod
    if getattr(mod, "_LOADED_MTIME", None) != mtime:
        mod = importlib.reload(mod)
        mod._LOADED_MTIME = mtime
    return mod


ds = _hot_reload_if_updated(ds)
calc = _hot_reload_if_updated(calc)
d1_ui = _hot_reload_if_updated(d1_ui)
get_order_items = ds.get_order_items
is_mock_mode = ds.is_mock_mode
reload_dotenv = ds.reload_dotenv
build_dashboard1_html = d1_ui.build_dashboard1_html

# Konfigurasi halaman wajib dipanggil sebagai perintah Streamlit pertama.
# `layout="wide"` memaksimalkan ruang horizontal untuk kartu KPI multi-kolom dan grafik berdampingan.
st.set_page_config(page_title="Dashboard Penjualan", page_icon="🧵", layout="wide")

# Label status diperjelas konteks operasionalnya untuk membantu admin mengidentifikasi titik tahanan order.
D2_STATUS_LABELS = {
    "draft": "Menunggu DP (Draft)",
    "confirmed": "Siap Dikirim (Dikonfirmasi)",
    "production": "Produksi",
    "finished": "Selesai",
    "cancelled": "Dibatalkan",
}
D2_STATUS_SHORT = {k: v[0] for k, v in STATUS_META.items()}

# Streamlit mewajibkan setiap instance widget memiliki `key` unik meskipun berada di tab berbeda.
# Tiga prefix ini mewakili panel Sidebar (`sb`), filter bar Tab 1 (`d1`), dan filter bar Tab 2 (`d2`).
ALL_FILTER_PREFIXES = ("sb", "d1", "d2")


# Strategi Caching Data (`ttl=300` detik / 5 menit):
# Menyimpan DataFrame hasil akuisisi dan pembersihan awal di memori agar setiap interaksi perubahan
# filter dieksekusi langsung di RAM oleh Pandas (orde milidetik) tanpa membebani REST API backend
# dengan request HTTP berulang. Jika operator baru menginput transaksi, cache dapat dihapus instan
# melalui tombol "Refresh".
@st.cache_data(ttl=300, show_spinner="Mengambil data...")
def load_data() -> tuple[pd.DataFrame, pd.Timestamp]:
    """Muat dataset pesanan dari sumber aktif dan jalankan normalisasi tipe/imputasi kategori.

    Turut mengembalikan waktu pengambilan data (WIB) yang ikut tersimpan di cache, sehingga label
    "Last update" di dasbor mencerminkan kapan data benar-benar terakhir diambil dari sumber.
    """
    fetched_at = pd.Timestamp.now(tz=d1_ui.WIB)
    return calc.clean(get_order_items()), fetched_at


# ---------- Akuisisi Data & Penanganan Kegagalan Awal ----------
try:
    raw, data_fetched_at = load_data()
except (requests.RequestException, OSError, ValueError) as e:
    # Tangkap kegagalan koneksi API atau format payload secara terkontrol tanpa menampilkan stack trace mentah.
    st.error(f"Gagal memuat data: {e}")
    if st.button("Coba Lagi", type="primary"):
        reload_dotenv(override=True)
        load_data.clear()
        st.rerun()
    st.stop()

if raw.empty:
    # Segera bersihkan cache apabila hasil awal kosong agar aplikasi tidak mengunci state kosong
    # selama 5 menit penuh ketika database baru saja mulai diisi data.
    load_data.clear()
    st.info("Belum ada data pesanan di database.")
    if st.button("Refresh Data", type="primary"):
        st.rerun()
    st.stop()

# Ekstraksi domain filter secara dinamis dari data aktual (data-driven filter options).
# Jika suatu saat terdapat kategori produk atau metode teknik baru di database OMS, opsi filter
# akan bertambah otomatis tanpa perlu mengubah kode daftar pilihan secara manual.
dmin, dmax = raw["order_date"].min().date(), raw["order_date"].max().date()
unique_status = set(raw["status"].dropna().unique())
status_opts = (
    [k for k in calc.STATUS_LABELS if k in unique_status]
    + sorted(unique_status - set(calc.STATUS_LABELS))
)
# Pesanan berstatus `cancelled` dilepas dari pilihan awal agar angka utama merefleksikan omzet efektif,
# namun tetap disediakan di daftar `status_opts` bila pengguna ingin menganalisis tingkat pembatalan.
default_status = [s for s in status_opts if s not in calc.DEFAULT_EXCLUDED_STATUS]
produk_opts = sorted(raw["produk"].dropna().unique())
teknik_opts = sorted(raw["teknik"].dropna().unique())

# Baca parameter `?view=1` atau `?view=2` dari URL untuk menentukan apakah mode embed iframe aktif.
iframe_target = get_iframe_target(st.query_params)


# ---------- Manajemen & Sinkronisasi Dua Arah Session State Filter ----------
def _init_filter_state() -> None:
    """Inisialisasi state filter satu kali per sesi pengguna, termasuk pembacaan filter awal dari URL.

    Mendukung deep-linking melalui query parameter (contoh: `?start=2026-01-01&status=production,finished`)
    sehingga aplikasi Web OMS induk dapat membuka dashboard langsung pada konteks laporan tertentu.
    Seluruh nilai dari URL divalidasi dan dibatasi (clamped) terhadap domain data aktual untuk
    mencegah `StreamlitAPIException` apabila parameter URL berada di luar rentang data.
    """
    if "flt_initialized" in st.session_state:
        return
    q_start = st.query_params.get("start")
    q_end = st.query_params.get("end")
    try:
        init_start = max(dmin, min(dmax, pd.to_datetime(q_start).date())) if q_start else dmin
    except ValueError:
        init_start = dmin
    try:
        init_end = max(init_start, min(dmax, pd.to_datetime(q_end).date())) if q_end else dmax
    except ValueError:
        init_end = dmax

    # Sanitasi nilai kategori dari URL: hanya terima nilai yang benar-benar ada pada dataset.
    q_status = [s for s in parse_csv_query(st.query_params, "status") if s in status_opts]
    q_produk = [p for p in parse_csv_query(st.query_params, "produk") if p in produk_opts]
    q_teknik = [t for t in parse_csv_query(st.query_params, "teknik") if t in teknik_opts]

    init_per = (init_start, init_end)
    init_st = q_status or list(default_status)

    # Salin nilai awal baik ke state kanonis (`flt_*`) maupun ke seluruh state widget (`sb_*`, `d1_*`, `d2_*`).
    for prefix in ("flt",) + ALL_FILTER_PREFIXES:
        st.session_state[f"{prefix}_periode"] = init_per
        st.session_state[f"{prefix}_status"] = list(init_st)
        st.session_state[f"{prefix}_produk"] = list(q_produk)
        st.session_state[f"{prefix}_teknik"] = list(q_teknik)

    st.session_state["flt_initialized"] = True


def _make_sync_callback(source_prefix: str):
    """Buat fungsi callback `on_change` untuk menyelaraskan nilai filter lintas panel (Sidebar, Tab 1, Tab 2).

    Setiap objek `list` disalin secara eksplisit (`list(val)`) sebelum disebarkan ke key lain untuk
    menghindari bug referensi objek bersama (shared mutable list reference) pada `st.session_state`.
    """
    def _cb() -> None:
        for field in ("periode", "status", "produk", "teknik"):
            val = st.session_state[f"{source_prefix}_{field}"]
            copied = list(val) if isinstance(val, list) else val
            st.session_state[f"flt_{field}"] = copied
            for other in ALL_FILTER_PREFIXES:
                if other != source_prefix:
                    st.session_state[f"{other}_{field}"] = list(copied) if isinstance(copied, list) else copied

    return _cb


def _reset_filters() -> None:
    """Kembalikan state kanonis beserta seluruh widget filter ke konfigurasi default awal."""
    def_per = (dmin, dmax)
    for target in ("flt",) + ALL_FILTER_PREFIXES:
        st.session_state[f"{target}_periode"] = def_per
        st.session_state[f"{target}_status"] = list(default_status)
        st.session_state[f"{target}_produk"] = []
        st.session_state[f"{target}_teknik"] = []


_init_filter_state()


def _clamp_date(dt_val):
    """Jaga agar nilai tanggal tidak keluar dari batas `[dmin, dmax]` apabila dataset berubah usai refresh."""
    return max(dmin, min(dmax, dt_val))


cur_rentang = st.session_state["flt_periode"]
if isinstance(cur_rentang, (tuple, list)) and len(cur_rentang) == 2:
    clamped = (_clamp_date(cur_rentang[0]), max(_clamp_date(cur_rentang[0]), _clamp_date(cur_rentang[1])))
    if clamped != tuple(cur_rentang):
        for prefix in ("flt",) + ALL_FILTER_PREFIXES:
            st.session_state[f"{prefix}_periode"] = clamped
        cur_rentang = clamped

# Catatan perilaku `st.date_input` mode rentang: saat pengguna baru mengeklik tanggal awal dan belum
# mengeklik tanggal akhir pada kalender UI, Streamlit mengirim tuple berisi 1 elemen `(start,)`.
# Flag `date_complete` mendeteksi kondisi transisi ini agar aplikasi menunggu klik kedua secara elegan.
date_complete = isinstance(cur_rentang, (tuple, list)) and len(cur_rentang) == 2
if date_complete:
    start, end = cur_rentang[0], cur_rentang[1]
else:
    start = cur_rentang[0] if isinstance(cur_rentang, (tuple, list)) and cur_rentang else dmin
    end = dmax

status_sel = list(st.session_state["flt_status"])
produk_sel = list(st.session_state["flt_produk"])
teknik_sel = list(st.session_state["flt_teknik"])

# Hitung jumlah dimensi filter yang sedang menyimpang dari pengaturan default untuk indikator badge UI
# dan untuk mengatur status aktif/nonaktif tombol Reset.
active_filter_count = sum([
    (start, end) != (dmin, dmax),
    set(status_sel) != set(default_status),
    bool(produk_sel),
    bool(teknik_sel),
])

# Eksekusi penyaringan utama satu kali per siklus rerun; hasilnya dipakai bersama oleh ringkasan header & kedua tab.
d = calc.apply_filters(raw, start, end, status_sel, produk_sel, teknik_sel)
cur_kpi_summary = calc.kpi(d) if not d.empty else {"total_pesanan": 0, "total_quantity": 0}

# Terapkan stylesheet terpadu untuk menyelaraskan kartu filter, popover, dan tab Streamlit dengan tema aplikasi.
st.html(get_dashboard2_filter_css())


def render_themed_filter_bar(prefix: str) -> None:
    """Render komponen bar filter interaktif (Periode, Status, Produk, Teknik, Reset, dan Refresh).

    Parameter `prefix` membedakan namespace key widget antara kontainer Dashboard 1 (`'d1'`) dan
    Dashboard 2 (`'d2'`), sementara callback `sync_cb` menjaga state keduanya tetap identik.
    Juga meneruskan status `is_mock_mode()` ke header filter agar badge peringatan data simulasi
    selalu tampil transparan apabila aplikasi tidak sedang terhubung ke API produksi.
    """
    sync_cb = _make_sync_callback(prefix)
    st_summary = summarize_filter_selection(
        status_sel, status_opts, empty_means_all=False,
        label_map=D2_STATUS_SHORT, all_label="Semua Status",
    )
    pr_summary = summarize_filter_selection(
        produk_sel, produk_opts, empty_means_all=True, all_label="Semua Produk",
    )
    tk_summary = summarize_filter_selection(
        teknik_sel, teknik_opts, empty_means_all=True, all_label="Semua Teknik",
    )

    with st.container(key=f"{prefix}_filter_card"):
        st.html(
            build_filter_header_html(
                total_orders=cur_kpi_summary["total_pesanan"],
                total_qty=cur_kpi_summary["total_quantity"],
                active_filter_count=active_filter_count,
                use_mock=is_mock_mode(),
            )
        )
        c_per, c_st, c_pr, c_tk, c_act = st.columns(
            [1.45, 1.15, 1.15, 1.15, 1.0],
            gap="small",
            vertical_alignment="bottom",
        )

        with c_per:
            st.date_input(
                "Periode",
                min_value=dmin,
                max_value=dmax,
                format="DD/MM/YYYY",
                key=f"{prefix}_periode",
                on_change=sync_cb,
            )

        with c_st:
            st.html('<div class="d2-action-lbl">Status Pesanan</div>')
            with st.popover(st_summary, width="stretch"):
                st.multiselect(
                    "Pilih status pesanan",
                    status_opts,
                    format_func=lambda s: D2_STATUS_LABELS.get(s, calc.STATUS_LABELS.get(s, s)),
                    key=f"{prefix}_status",
                    on_change=sync_cb,
                )

        with c_pr:
            st.html('<div class="d2-action-lbl">Jenis Produk</div>')
            with st.popover(pr_summary, width="stretch"):
                st.multiselect(
                    "Pilih jenis produk",
                    produk_opts,
                    placeholder="Semua produk",
                    key=f"{prefix}_produk",
                    on_change=sync_cb,
                )

        with c_tk:
            st.html('<div class="d2-action-lbl">Teknik</div>')
            with st.popover(tk_summary, width="stretch"):
                st.multiselect(
                    "Pilih teknik pengerjaan",
                    teknik_opts,
                    placeholder="Semua teknik",
                    key=f"{prefix}_teknik",
                    on_change=sync_cb,
                )

        with c_act:
            st.html('<div class="d2-action-lbl">Aksi Filter</div>')
            b_rst, b_ref = st.columns(2, gap="small")
            with b_rst:
                st.button(
                    "Reset",
                    key=f"{prefix}_btn_reset",
                    width="stretch",
                    disabled=(active_filter_count == 0),
                    on_click=_reset_filters,
                    help="Kembalikan semua filter ke pengaturan awal",
                )
            with b_ref:
                if st.button(
                    "Refresh",
                    key=f"{prefix}_btn_refresh",
                    type="primary",
                    width="stretch",
                    help="Ambil ulang data terbaru dari sumber data",
                ):
                    reload_dotenv(override=True)
                    load_data.clear()
                    st.rerun()


def _check_empty_or_incomplete(d_df: pd.DataFrame) -> bool:
    """Validasi kesiapan subset data sebelum merender visualisasi; kembalikan `True` jika render harus ditunda.

    Membedakan pesan panduan antara kondisi pemilihan rentang tanggal yang belum selesai (klik pertama)
    dengan kondisi hasil filter kosong akibat kombinasi kriteria yang terlalu sempit.
    """
    if not date_complete:
        st.html(
            '<div style="background:#FFFFFF;border:1px solid #E8EEF6;border-radius:16px;'
            'padding:24px;text-align:center;color:#475569;font-family:\'Plus Jakarta Sans\',sans-serif;'
            'font-size:13px;font-weight:600;">Pilih tanggal akhir pada filter <b>Periode</b> di atas '
            'untuk memperbarui analisis.</div>'
        )
        return True
    if d_df.empty:
        st.html(
            '<div style="background:#FFFFFF;border:1px solid #E8EEF6;border-radius:16px;'
            'padding:32px 24px;text-align:center;color:#475569;font-family:\'Plus Jakarta Sans\',sans-serif;'
            'font-size:13.5px;"><b>Tidak ada pesanan yang cocok dengan filter saat ini.</b><br/>'
            '<span style="color:#94A3B8;font-size:12.5px;">Klik tombol <b>Reset</b> pada panel filter di atas '
            'atau longgarkan pilihan status/produk/teknik.</span></div>'
        )
        return True
    return False


def _mount_custom_html(markup: str, fallback_height: int = 1040) -> None:
    """Sematkan markup HTML/SVG/JS visualisasi ke DOM Streamlit.

    Mengutamakan `st.html(..., unsafe_allow_javascript=True)` (tersedia di Streamlit >= 1.50) agar
    tinggi komponen menyesuaikan konten secara alami tanpa nested scrollbar, serta menyediakan fallback
    `components.html` apabila dijalankan pada versi runtime Streamlit yang lebih lama.
    """
    try:
        st.html(wrap_for_streamlit_html(markup), unsafe_allow_javascript=True)
    except TypeError:
        components.html(markup, height=fallback_height, scrolling=True)


def render_dashboard1_section(raw_df: pd.DataFrame, d_df: pd.DataFrame,
                              start_dt, end_dt, status_list, produk_list, teknik_list) -> None:
    """Orkestrasi perhitungan metrik strategis Dashboard 1 dan teruskan ke perender visualisasi.

    Catatan aliran data:
    - `kpi_comparison` menerima `raw_df` (sebelum dipotong tanggal) karena membutuhkan akses ke
      transaksi pada jendela periode sebelumnya (`previous_period`) untuk menghitung delta pertumbuhan.
    - Lima fungsi agregasi grafik menerima `d_df` yang sudah terfilter agar tidak terjadi duplikasi
      operasi penyaringan DataFrame.
    """
    render_themed_filter_bar("d1")
    if _check_empty_or_incomplete(d_df):
        return

    cmp = calc.kpi_comparison(raw_df, start_dt, end_dt, status_list, produk_list, teknik_list)
    trend = calc.sales_trend(d_df)
    monthly_ord = calc.orders_per_month(d_df)
    yearly = calc.orders_per_year(d_df)
    prod_qty = calc.share_by(d_df, "produk", "quantity")
    tm_rows = calc.treemap(d_df)
    teknik_ord = calc.share_by(d_df, "teknik", "orders")

    markup = build_dashboard1_html(
        cmp=cmp,
        trend=trend,
        yearly=yearly,
        prod_qty=prod_qty,
        treemap_rows=tm_rows,
        teknik_orders=teknik_ord,
        monthly_orders=monthly_ord,
        last_updated=data_fetched_at,
        latest_order_date=raw_df["order_date"].max(),
    )
    _mount_custom_html(markup, fallback_height=1060)


def render_dashboard2_section(raw_df: pd.DataFrame, d_df: pd.DataFrame,
                              start_dt, end_dt, status_list, produk_list, teknik_list) -> None:
    """Orkestrasi perhitungan metrik operasional & tren jangka pendek Dashboard 2."""
    render_themed_filter_bar("d2")
    if _check_empty_or_incomplete(d_df):
        return

    cmp = calc.kpi_comparison(raw_df, start_dt, end_dt, status_list, produk_list, teknik_list)
    pipe = calc.pipeline_kpi(d_df)
    rt = calc.recent_trend(d_df, months=6)
    a7 = calc.daily_activity(d_df, days=7, end=end_dt)
    ss = calc.status_summary(d_df)
    pp = calc.product_popularity(d_df, "orders")

    markup = build_dashboard2_html(cmp=cmp, pipe=pipe, rt=rt, a7=a7, ss=ss, pp=pp)
    _mount_custom_html(markup, fallback_height=980)


if iframe_target in (1, 2):
    # Mode Embed Headless (`?view=1` atau `?view=2`):
    # Sembunyikan seluruh krom bawaan Streamlit (header, toolbar, sidebar, footer, serta scrollbar
    # internal container) agar tampilan menyatu penuh saat dimuat di dalam `<iframe>` aplikasi induk.
    st.html(
        """<style>
        header[data-testid="stHeader"],
        [data-testid="stToolbar"],
        [data-testid="stDecoration"],
        [data-testid="stStatusWidget"],
        [data-testid="stSidebar"],
        [data-testid="collapsedControl"],
        [data-testid="stSidebarCollapsedControl"],
        #MainMenu, footer {
            display: none !important;
        }
        html, body, .stApp,
        [data-testid="stAppViewContainer"],
        [data-testid="stMain"] {
            background-color: #F6F8FC !important;
            overflow: hidden !important;
            height: auto !important;
            scrollbar-width: none !important;
            -ms-overflow-style: none !important;
        }
        html::-webkit-scrollbar,
        body::-webkit-scrollbar,
        .stApp::-webkit-scrollbar,
        [data-testid="stAppViewContainer"]::-webkit-scrollbar,
        [data-testid="stMain"]::-webkit-scrollbar {
            display: none !important;
            width: 0 !important;
            height: 0 !important;
        }
        .block-container,
        [data-testid="stMainBlockContainer"] {
            padding: 14px 16px 18px 16px !important;
            max-width: 100% !important;
        }
        </style>"""
    )
    if iframe_target == 1:
        render_dashboard1_section(raw, d, start, end, status_sel, produk_sel, teknik_sel)
    else:
        render_dashboard2_section(raw, d, start, end, status_sel, produk_sel, teknik_sel)
    # Hentikan eksekusi di sini agar sidebar dan tab mode mandiri di bawah tidak ikut dirender.
    st.stop()

# ---------- Mode Mandiri: Panel Filter Sidebar + Workspace 2 Tab ----------
sync_sb = _make_sync_callback("sb")
st.sidebar.header("Filter")
if is_mock_mode():
    st.sidebar.warning("Mode data contoh (mock)")

st.sidebar.date_input(
    "Periode",
    min_value=dmin,
    max_value=dmax,
    format="DD/MM/YYYY",
    key="sb_periode",
    on_change=sync_sb,
)
st.sidebar.multiselect(
    "Status pesanan",
    status_opts,
    format_func=lambda s: calc.STATUS_LABELS.get(s, s),
    key="sb_status",
    on_change=sync_sb,
)
st.sidebar.multiselect(
    "Jenis produk",
    produk_opts,
    placeholder="Semua",
    key="sb_produk",
    on_change=sync_sb,
)
st.sidebar.multiselect(
    "Teknik",
    teknik_opts,
    placeholder="Semua",
    key="sb_teknik",
    on_change=sync_sb,
)

if st.sidebar.button("Refresh data"):
    reload_dotenv(override=True)
    load_data.clear()
    st.rerun()

# ---------- Header Halaman & Navigasi Tab Analitik ----------
st.title("Dashboard Penjualan")
tab_main, tab_alt = st.tabs(["Dashboard 1", "Dashboard 2"])

with tab_main:
    render_dashboard1_section(raw, d, start, end, status_sel, produk_sel, teknik_sel)

with tab_alt:
    render_dashboard2_section(raw, d, start, end, status_sel, produk_sel, teknik_sel)
