"""Fungsi hitung murni: DataFrame masuk, DataFrame/dict/list keluar.
Tidak tahu soal Streamlit maupun FastAPI. Metrik utama = REVENUE (line_total, nilai pesanan).
"""
import pandas as pd

UNKNOWN = "Tidak diketahui"
CATEGORY_COLS = ["produk", "teknik", "material"]
DEFAULT_EXCLUDED_STATUS = ("cancelled",)   # <- sesuaikan dgn nilai status asli


def clean(df: pd.DataFrame) -> pd.DataFrame:
    """Rapikan tipe data & isi NULL pada kolom kategori."""
    d = df.copy()
    d["order_date"] = pd.to_datetime(d["order_date"])
    d["line_total"] = pd.to_numeric(d["line_total"], errors="coerce").fillna(0.0)
    d["quantity"] = pd.to_numeric(d["quantity"], errors="coerce").fillna(0).astype(int)
    for c in CATEGORY_COLS:
        d[c] = d[c].astype("object").where(d[c].notna(), UNKNOWN)
    return d


def apply_filters(df, start=None, end=None, status=None, produk=None, teknik=None):
    """status=None -> buang status default (cancelled). Kalau list -> pakai persis list itu.
    start/end inklusif (tanggal)."""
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
    n_orders = int(d["order_id"].nunique())
    revenue = float(d["line_total"].sum())
    return {
        "total_pesanan": n_orders,
        "total_revenue": revenue,
        "total_quantity": int(d["quantity"].sum()),
        "avg_order_value": revenue / n_orders if n_orders else 0.0,
    }


def sales_trend(d: pd.DataFrame) -> list[dict]:
    """Revenue per bulan. Bulan tanpa pesanan tetap muncul dengan nilai 0."""
    if d.empty:
        return []
    s = d.set_index("order_date")["line_total"].resample("MS").sum()
    return [{"period": p.strftime("%Y-%m"), "value": float(v)} for p, v in s.items()]


def revenue_per_year(d: pd.DataFrame) -> list[dict]:
    """Revenue per tahun. Tahun tanpa pesanan di tengah rentang tetap muncul (0)."""
    if d.empty:
        return []
    s = d.groupby(d["order_date"].dt.year)["line_total"].sum()
    s = s.reindex(range(int(s.index.min()), int(s.index.max()) + 1), fill_value=0.0)
    return [{"period": str(y), "value": float(v)} for y, v in s.items()]


def share_by(d: pd.DataFrame, col: str, metric: str = "quantity", top_n: int = 6) -> list[dict]:
    """Porsi per kategori. metric: 'quantity' | 'line_total' | 'orders' (jumlah pesanan unik).
    Sisanya di luar top_n digabung jadi 'Lainnya'."""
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
    """Hierarki produk -> material."""
    if d.empty:
        return []
    g = d.groupby(["produk", "material"])[metric].sum().reset_index()
    g = g[g[metric] > 0].rename(columns={metric: "value"})
    return g.to_dict("records")