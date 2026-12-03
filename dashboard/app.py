"""Dashboard Penjualan UMKM Bordir.
Jalankan dari root project:  streamlit run dashboard/app.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # agar `import core` jalan

import pandas as pd
import plotly.express as px
import requests
import streamlit as st

from core import calculations as calc
from core.data_source import USE_MOCK, get_order_items

st.set_page_config(page_title="Dashboard Penjualan", page_icon="🧵", layout="wide")


# ---------- helper ----------
def rupiah(x: float) -> str:
    """Format ringkas: Rp 1,23 miliar / Rp 456,7 jt / Rp 12.000."""
    def idn(v, nd):
        return f"{v:,.{nd}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    if abs(x) >= 1e9:
        return f"Rp {idn(x / 1e9, 2)} miliar"
    if abs(x) >= 1e6:
        return f"Rp {idn(x / 1e6, 1)} jt"
    return f"Rp {idn(x, 0)}"


def show(fig):
    """Kompatibel lintas versi Streamlit (width='stretch' vs use_container_width)."""
    fig.update_layout(margin=dict(l=10, r=10, t=50, b=10))
    try:
        st.plotly_chart(fig, width="stretch")
    except TypeError:
        st.plotly_chart(fig, use_container_width=True)


@st.cache_data(ttl=300, show_spinner="Mengambil data...")
def load_data() -> pd.DataFrame:
    return calc.clean(get_order_items())


# ---------- load ----------
try:
    raw = load_data()
except requests.RequestException as e:
    st.error(f"Gagal mengambil data dari backend: {e}")
    st.stop()

if raw.empty:
    st.info("Belum ada data pesanan.")
    st.stop()

# ---------- sidebar: filter ----------
st.sidebar.header("Filter")
if USE_MOCK:
    st.sidebar.warning("Mode data contoh (mock)")

dmin, dmax = raw["order_date"].min().date(), raw["order_date"].max().date()
rentang = st.sidebar.date_input("Periode", value=(dmin, dmax), min_value=dmin, max_value=dmax)
if not isinstance(rentang, (tuple, list)) or len(rentang) != 2:
    st.info("Pilih tanggal akhir pada filter Periode.")
    st.stop()
start, end = rentang

status_opts = sorted(raw["status"].dropna().unique())
status_sel = st.sidebar.multiselect(
    "Status pesanan", status_opts,
    default=[s for s in status_opts if s not in calc.DEFAULT_EXCLUDED_STATUS])
produk_sel = st.sidebar.multiselect(
    "Jenis produk", sorted(raw["produk"].unique()), placeholder="Semua")
teknik_sel = st.sidebar.multiselect(
    "Teknik", sorted(raw["teknik"].unique()), placeholder="Semua")

if st.sidebar.button("Refresh data"):
    load_data.clear()
    st.rerun()

d = calc.apply_filters(raw, start, end, status_sel, produk_sel, teknik_sel)

# ---------- header & KPI ----------
st.title("Dashboard Penjualan")
if d.empty:
    st.info("Tidak ada pesanan yang cocok dengan filter.")
    st.stop()

k = calc.kpi(d)
c1, c2, c3, c4 = st.columns(4)
c1.metric("Total Pesanan", f"{k['total_pesanan']:,}".replace(",", "."))
c2.metric("Total Revenue", rupiah(k["total_revenue"]))
c3.metric("Total Quantity", f"{k['total_quantity']:,} pcs".replace(",", "."))
c4.metric("Rata-rata Nilai Pesanan", rupiah(k["avg_order_value"]))
st.divider()

# ---------- baris 1: tren & tahunan ----------
left, right = st.columns([3, 2])

with left:
    t = pd.DataFrame(calc.sales_trend(d))
    t["juta"] = t["value"] / 1e6
    fig = px.line(t, x="period", y="juta", markers=True,
                  title="Tren Penjualan (Revenue per Bulan)",
                  labels={"period": "Bulan", "juta": "Revenue (juta Rp)"})
    fig.update_traces(hovertemplate="%{x}<br>Rp %{y:,.1f} jt<extra></extra>")
    show(fig)

with right:
    y = pd.DataFrame(calc.revenue_per_year(d))
    y["juta"] = y["value"] / 1e6
    fig = px.bar(y, x="period", y="juta", text_auto=".0f",
                 title="Revenue per Tahun",
                 labels={"period": "Tahun", "juta": "Revenue (juta Rp)"})
    fig.update_xaxes(type="category")
    show(fig)
    if y["period"].iloc[-1] == str(pd.Timestamp.today().year):
        st.caption("Tahun berjalan belum penuh.")

# ---------- baris 2: komposisi ----------
a, b, c = st.columns([1, 1.4, 1])

with a:
    s = pd.DataFrame(calc.share_by(d, "produk", "quantity"))
    show(px.pie(s, names="label", values="value", hole=0.4,
                title="Produk Terlaris (Quantity)"))

with b:
    tm = pd.DataFrame(calc.treemap(d))
    fig = px.treemap(tm, path=[px.Constant("Semua"), "produk", "material"], values="value",
                     title="Revenue: Produk → Material")
    fig.update_traces(hovertemplate="%{label}<br>Rp %{value:,.0f}<extra></extra>")
    show(fig)

with c:
    s = pd.DataFrame(calc.share_by(d, "teknik", "orders"))
    show(px.pie(s, names="label", values="value", hole=0.4,
                title="Jenis Teknik (Jumlah Pesanan)"))

st.caption("Revenue = nilai pesanan (bukan laba dan bukan uang yang sudah diterima). "
           "Pesanan berstatus cancelled tidak dihitung kecuali dipilih di filter.")