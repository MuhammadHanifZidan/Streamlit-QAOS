"""Aplikasi Utama Dashboard Analitik Penjualan UMKM Bordir & Konveksi (Streamlit Orchestrator).

Tujuan File:
    Menghubungkan data hasil olahan `core/` dengan filter interaktif Streamlit serta mengatur
    dua mode tampilan: mode eksplorasi mandiri (Sidebar + 2 Tab) dan mode integrasi `<iframe>`
    untuk ditempelkan langsung ke halaman Web OMS utama (`?view=1` atau `?view=2`).

Keputusan Desain Analitik Data Scientist (Kenapa dibagi menjadi 2 Dashboard?):
    - Dashboard 1 (Analisis Historis & Strategi Produk/Bahan): Dirancang untuk evaluasi bisnis
      menyeluruh—melihat tren revenue sepanjang waktu, pertumbuhan pesanan tahunan (YoY),
      komposisi kuantitas produksi, kombinasi Produk -> Material paling bernilai (Treemap),
      serta beban kerja per metode/mesin (Sablon vs Bordir).
    - Dashboard 2 (Ringkasan Eksekutif & Operasional Harian): Dirancang untuk pemantauan cepat
      harian oleh admin Web OMS—fokus pada antrean produksi aktif (WIP), pesanan tertahan DP,
      momentum 6 bulan terakhir vs aktivitas harian 7 hari terakhir, dan dominasi produk (Pareto).

Jalankan dari root project:  streamlit run dashboard/app.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # agar `import core` jalan

import pandas as pd
import requests
import streamlit as st
import streamlit.components.v1 as components

from core import calculations as calc
from core.data_source import get_order_items, is_mock_mode
from dashboard.dashboard1_ui import build_dashboard1_html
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

st.set_page_config(page_title="Dashboard Penjualan", page_icon="🧵", layout="wide")

D2_STATUS_LABELS = {
    "draft": "Menunggu DP (Draft)",
    "confirmed": "Siap Dikirim (Dikonfirmasi)",
    "production": "Produksi",
    "finished": "Selesai",
    "cancelled": "Dibatalkan",
}
D2_STATUS_SHORT = {k: v[0] for k, v in STATUS_META.items()}
ALL_FILTER_PREFIXES = ("sb", "d1", "d2")


# Keputusan DS (Caching): Data di-cache selama 300 detik (5 menit) agar setiap kali user mengubah
# filter tanggal/produk/status, Streamlit tidak memanggil ulang HTTP API backend Express berulang-ulang.
# Jika admin baru saja menginput pesanan baru di OMS, tersedia tombol "Refresh" untuk clear cache instan.
@st.cache_data(ttl=300, show_spinner="Mengambil data...")
def load_data() -> pd.DataFrame:
    """Ambil data dari sumber aktif (REST API OMS atau mode Mock) lalu jalankan pembersihan tipe & kategori."""
    return calc.clean(get_order_items())


# ---------- load ----------
try:
    raw = load_data()
except (requests.RequestException, OSError, ValueError) as e:
    st.error(f"Gagal memuat data: {e}")
    if st.button("Coba Lagi", type="primary"):
        load_data.clear()
        st.rerun()
    st.stop()

if raw.empty:
    load_data.clear()
    st.info("Belum ada data pesanan di database.")
    if st.button("Refresh Data", type="primary"):
        st.rerun()
    st.stop()

# Ekstrak batas tanggal & daftar opsi filter secara dinamis dari data aktual.
# Keputusan DS: Secara default pesanan 'cancelled' tidak dicentang (`DEFAULT_EXCLUDED_STATUS`)
# agar angka omzet awal mencerminkan transaksi valid, namun tetap tersedia di opsi filter jika
# manajemen ingin mengaudit nilai pesanan yang batal.
dmin, dmax = raw["order_date"].min().date(), raw["order_date"].max().date()
unique_status = set(raw["status"].dropna().unique())
status_opts = ([k for k in calc.STATUS_LABELS if k in unique_status]
               + sorted(unique_status - set(calc.STATUS_LABELS)))
default_status = [s for s in status_opts if s not in calc.DEFAULT_EXCLUDED_STATUS]
produk_opts = sorted(raw["produk"].dropna().unique())
teknik_opts = sorted(raw["teknik"].dropna().unique())

# Deteksi apakah dashboard sedang dibuka dari dalam <iframe> Web OMS utama (?view=1 atau ?view=2)
iframe_target = get_iframe_target(st.query_params)


# ---------- Inisialisasi & Sinkronisasi State Filter (Sidebar <-> Dashboard 1 <-> Dashboard 2) ----------
def _init_filter_state() -> None:
    """Inisialisasi state filter awal, mendukung pengiriman parameter filter lewat URL query
    (mis. `?start=2026-01-01&status=production,finished`) untuk mempermudah integrasi dengan Web OMS."""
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

    q_status = [s for s in parse_csv_query(st.query_params, "status") if s in status_opts]
    q_produk = [p for p in parse_csv_query(st.query_params, "produk") if p in produk_opts]
    q_teknik = [t for t in parse_csv_query(st.query_params, "teknik") if t in teknik_opts]

    init_per = (init_start, init_end)
    init_st = q_status or list(default_status)

    for prefix in ("flt",) + ALL_FILTER_PREFIXES:
        st.session_state[f"{prefix}_periode"] = init_per
        st.session_state[f"{prefix}_status"] = list(init_st)
        st.session_state[f"{prefix}_produk"] = list(q_produk)
        st.session_state[f"{prefix}_teknik"] = list(q_teknik)

    st.session_state["flt_initialized"] = True


def _make_sync_callback(source_prefix: str):
    """Sinkronkan perubahan filter antar-panel agar pilihan user di Tab 1, Tab 2, dan Sidebar selalu konsisten."""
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
    """Kembalikan seluruh filter ke kondisi default awal (seluruh rentang tanggal, tanpa pesanan batal)."""
    def_per = (dmin, dmax)
    for target in ("flt",) + ALL_FILTER_PREFIXES:
        st.session_state[f"{target}_periode"] = def_per
        st.session_state[f"{target}_status"] = list(default_status)
        st.session_state[f"{target}_produk"] = []
        st.session_state[f"{target}_teknik"] = []


_init_filter_state()


def _clamp_date(dt_val):
    return max(dmin, min(dmax, dt_val))


cur_rentang = st.session_state["flt_periode"]
if isinstance(cur_rentang, (tuple, list)) and len(cur_rentang) == 2:
    clamped = (_clamp_date(cur_rentang[0]), max(_clamp_date(cur_rentang[0]), _clamp_date(cur_rentang[1])))
    if clamped != tuple(cur_rentang):
        for prefix in ("flt",) + ALL_FILTER_PREFIXES:
            st.session_state[f"{prefix}_periode"] = clamped
        cur_rentang = clamped

date_complete = isinstance(cur_rentang, (tuple, list)) and len(cur_rentang) == 2
if date_complete:
    start, end = cur_rentang[0], cur_rentang[1]
else:
    start = cur_rentang[0] if isinstance(cur_rentang, (tuple, list)) and cur_rentang else dmin
    end = dmax

status_sel = list(st.session_state["flt_status"])
produk_sel = list(st.session_state["flt_produk"])
teknik_sel = list(st.session_state["flt_teknik"])

active_filter_count = sum([
    (start, end) != (dmin, dmax),
    set(status_sel) != set(default_status),
    bool(produk_sel),
    bool(teknik_sel),
])

d = calc.apply_filters(raw, start, end, status_sel, produk_sel, teknik_sel)
cur_kpi_summary = calc.kpi(d) if not d.empty else {"total_pesanan": 0, "total_quantity": 0}

# Suntikkan CSS kustom (hasil redesign UI dengan bantuan Gen AI) untuk menyelaraskan tampilan
# widget filter & tab bawaan Streamlit dengan desain visual Web OMS utama.
st.html(get_dashboard2_filter_css())


def render_themed_filter_bar(prefix: str) -> None:
    """Render panel filter interaktif Streamlit (Periode, Status, Produk, Teknik, Reset & Refresh)
    yang sudah di-styling kustom serta memuat badge transparansi bila berjalan dalam mode data Mock."""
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
                    load_data.clear()
                    st.rerun()


def _check_empty_or_incomplete(d_df: pd.DataFrame) -> bool:
    """Tampilkan kartu pemberitahuan bertema bila rentang tanggal belum lengkap atau data kosong."""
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
    """Pasang komponen HTML/CSS/SVG kustom ke halaman Streamlit dengan fallback `components.html`
    untuk menjaga kompatibilitas lintas versi Streamlit."""
    try:
        st.html(wrap_for_streamlit_html(markup), unsafe_allow_javascript=True)
    except TypeError:
        components.html(markup, height=fallback_height, scrolling=True)


def render_dashboard1_section(raw_df: pd.DataFrame, d_df: pd.DataFrame,
                              start_dt, end_dt, status_list, produk_list, teknik_list) -> None:
    """Hitung seluruh agregasi Data Science untuk Dashboard 1 dari `core.calculations`,
    lalu kirim hasilnya ke layer presentasi HTML/SVG (`build_dashboard1_html`)."""
    render_themed_filter_bar("d1")
    if _check_empty_or_incomplete(d_df):
        return

    cmp = calc.kpi_comparison(raw_df, start_dt, end_dt, status_list, produk_list, teknik_list)
    trend = calc.sales_trend(d_df)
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
    )
    _mount_custom_html(markup, fallback_height=1060)


def render_dashboard2_section(raw_df: pd.DataFrame, d_df: pd.DataFrame,
                              start_dt, end_dt, status_list, produk_list, teknik_list) -> None:
    """Hitung metrik operasional, tren 6 bulan, aktivitas 7 hari, dan popularitas produk dari
    `core.calculations`, lalu render ke layer tampilan Dashboard 2 (`build_dashboard2_html`)."""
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
    # Mode Integrasi Web OMS (`?view=1` atau `?view=2`):
    # CSS di bawah ini dibuat untuk menyembunyikan header, toolbar, footer, dan sidebar bawaan
    # Streamlit (redesign tampilan embed dengan bantuan Gen AI) agar saat dipasang di `<iframe>`
    # Web OMS utama, dashboard tampak menyatu seperti komponen native aplikasi web.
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
    st.stop()

# ---------- mode normal: sidebar + 2 tab ----------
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
    load_data.clear()
    st.rerun()

# ---------- header & Tab ----------
st.title("Dashboard Penjualan")
tab_main, tab_alt = st.tabs(["Dashboard 1", "Dashboard 2"])

with tab_main:
    render_dashboard1_section(raw, d, start, end, status_sel, produk_sel, teknik_sel)

with tab_alt:
    render_dashboard2_section(raw, d, start, end, status_sel, produk_sel, teknik_sel)
