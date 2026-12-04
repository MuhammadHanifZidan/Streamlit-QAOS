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


BULAN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]


def angka(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def persen(x: float | None, sign: bool = True) -> str | None:
    """12.345 -> '+12,3%'. None tetap None (st.metric tidak menampilkan delta)."""
    if x is None:
        return None
    return f"{x:{'+' if sign else ''}.1f}%".replace(".", ",")


def bulan_label(period: str) -> str:
    """'2026-06' -> 'Jun 2026'."""
    y, m = period.split("-")
    return f"{BULAN[int(m) - 1]} {y}"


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

tab_main, tab_alt = st.tabs(["Dashboard 1", "Dashboard 2"])

with tab_main:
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
        y = pd.DataFrame(calc.orders_per_year(d))
        fig = px.bar(y, x="period", y="value", text_auto=True,
                     title="Total Pesanan per Tahun",
                     labels={"period": "Tahun", "value": "Total Pesanan"})
        fig.update_traces(hovertemplate="%{x}<br>%{y:,} pesanan<extra></extra>")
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

with tab_alt:
    # ---------- KPI dengan pembanding periode sebelumnya ----------
    cmp = calc.kpi_comparison(raw, start, end, status_sel, produk_sel, teknik_sel)
    cur, chg = cmp["current"], cmp["change_pct"]
    pipe = calc.pipeline_kpi(d)
    vs = (f"vs {cmp['previous_start']:%d/%m/%Y} – {cmp['previous_end']:%d/%m/%Y}")

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Total Penjualan", rupiah(cur["total_revenue"]),
              delta=persen(chg["total_revenue"]), delta_description=vs)
    c2.metric("Total Pesanan", angka(cur["total_pesanan"]),
              delta=persen(chg["total_pesanan"]), delta_description=vs)
    c3.metric("Rata-rata Pesanan", rupiah(cur["avg_order_value"]),
              delta=persen(chg["avg_order_value"]), delta_description="nilai / pesanan")
    c4.metric("Dalam Produksi", angka(pipe["dalam_produksi"]),
              delta=f"{persen(pipe['pct_produksi_dari_aktif'], sign=False)} dari pesanan aktif",
              delta_color="off", delta_arrow="off",
              help="Pesanan berstatus production. Pesanan aktif = draft + confirmed + production.")
    c5.metric("Menunggu Produksi", angka(pipe["menunggu_produksi"]),
              delta=f"{pipe['confirmed']} dikonfirmasi · {pipe['draft']} draft",
              delta_color="off", delta_arrow="off",
              help="Pesanan berstatus draft / confirmed yang belum masuk produksi.")
    st.caption("Persentase pada KPI dibandingkan dengan periode sebelumnya yang panjangnya sama.")
    st.divider()

    # ---------- baris 1: tren & status ----------
    left, right = st.columns([3, 2])

    with left:
        mode = st.segmented_control("Tampilan", ["Tren Penjualan", "Aktivitas (7 Hari)"],
                                    default="Tren Penjualan", required=True,
                                    label_visibility="collapsed", key="alt_trend_mode")
        if mode == "Tren Penjualan":
            rt = calc.recent_trend(d, months=6)
            t = pd.DataFrame(rt["points"])
            t["juta"] = t["value"] / 1e6
            t["bulan"] = t["period"].map(bulan_label)
            rentang_bln = f"{t['bulan'].iloc[0]} — {t['bulan'].iloc[-1]}"
            growth = persen(rt["change_pct"])
            fig = px.area(t, x="bulan", y="juta", markers=True, line_shape="spline",
                          title=(f"Tren Penjualan — Total {rupiah(rt['total'])}"
                                 + (f" ({growth} vs 6 bulan sebelumnya)" if growth else "")
                                 + f"<br><sup>Nilai penjualan per bulan ({rentang_bln})</sup>"),
                          labels={"bulan": "Bulan", "juta": "Revenue (juta Rp)"})
            fig.update_traces(hovertemplate="%{x}<br>Rp %{y:,.1f} jt<extra></extra>")
            fig.update_xaxes(type="category")
        else:
            a7 = pd.DataFrame(calc.daily_activity(d, days=7, end=end))
            a7["hari"] = pd.to_datetime(a7["date"]).dt.strftime("%d/%m")
            a7["revenue_fmt"] = a7["revenue"].map(rupiah)
            fig = px.bar(a7, x="hari", y="orders", text_auto=True, custom_data=["revenue_fmt"],
                         title=(f"Aktivitas 7 Hari Terakhir — {angka(int(a7['orders'].sum()))} pesanan"
                                "<br><sup>Jumlah pesanan per hari</sup>"),
                         labels={"hari": "Tanggal", "orders": "Jumlah pesanan"})
            fig.update_traces(hovertemplate="%{x}<br>%{y} pesanan<br>%{customdata[0]}<extra></extra>")
            fig.update_xaxes(type="category")
        show(fig)

    with right:
        ss = pd.DataFrame(calc.status_summary(d))
        fig = px.pie(ss, names="label", values="value", hole=0.6,
                     title="Status Pesanan<br><sup>Distribusi pesanan aktif & selesai</sup>")
        fig.update_traces(sort=False, hovertemplate="%{label}<br>%{value} pesanan (%{percent})<extra></extra>")
        fig.add_annotation(text=f"<b>{angka(int(ss['value'].sum()))}</b><br>Total",
                           showarrow=False, font=dict(size=20))
        show(fig)

    # ---------- baris 2: produk terpopuler ----------
    pp = pd.DataFrame(calc.product_popularity(d, "orders"))
    top = pp.iloc[0]
    pp["pct_fmt"] = pp["pct"].map(lambda v: persen(v, sign=False))
    fig = px.bar(pp, x="pct", y="label", orientation="h", text="pct_fmt",
                 title=(f"Produk Terpopuler — Terlaris: {top['label']} ({persen(top['pct'], sign=False)})"
                        "<br><sup>Persentase kontribusi pesanan berdasarkan jenis produk</sup>"),
                 labels={"pct": "Kontribusi (%)", "label": "Produk"})
    fig.update_yaxes(categoryorder="total ascending")
    fig.update_traces(customdata=pp[["value"]],
                      hovertemplate="%{y}<br>%{customdata[0]:,.0f} pesanan (%{x:.1f}%)<extra></extra>")
    show(fig)

    st.caption("Penjualan = nilai pesanan (line_total). Kontribusi produk dihitung dari jumlah pesanan "
               "yang memuat produk tsb; pesanan berisi beberapa produk dihitung di tiap produknya.")
