"""Fungsi hitung murni: DataFrame masuk, DataFrame/dict/list keluar.
Tidak tahu soal Streamlit maupun FastAPI. Metrik utama = REVENUE (line_total, nilai pesanan).
"""
import pandas as pd

UNKNOWN = "Tidak diketahui"
CATEGORY_COLS = ["produk", "teknik", "material"]
DEFAULT_EXCLUDED_STATUS = ("cancelled",)   # <- sesuaikan dgn nilai status asli
STATUS_LABELS = {                          # urutan = urutan tampil di chart status
    "draft": "Draft",
    "confirmed": "Dikonfirmasi",
    "production": "Produksi",
    "finished": "Selesai",
    "cancelled": "Dibatalkan",
}
WAITING_STATUS = ("draft", "confirmed")    # belum masuk produksi
PRODUCTION_STATUS = ("production",)
ACTIVE_STATUS = WAITING_STATUS + PRODUCTION_STATUS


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


def orders_per_year(d: pd.DataFrame) -> list[dict]:
    """Total pesanan unik per tahun. Tahun tanpa pesanan di tengah rentang tetap muncul (0)."""
    if d.empty:
        return []
    s = d.groupby(d["order_date"].dt.year)["order_id"].nunique()
    s = s.reindex(range(int(s.index.min()), int(s.index.max()) + 1), fill_value=0)
    return [{"period": str(y), "value": int(v)} for y, v in s.items()]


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


# ---------- tab Ringkasan (Alternatif) ----------
def pct_change(current: float, previous: float | None) -> float | None:
    """Perubahan dalam persen. None kalau pembanding 0/tidak ada (tidak bisa dibagi)."""
    if not previous:
        return None
    return (current - previous) / previous * 100


def previous_period(start, end) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Periode pembanding dengan panjang hari yang sama, tepat sebelum `start` (inklusif)."""
    start, end = pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize()
    n_days = (end - start).days + 1
    prev_end = start - pd.Timedelta(days=1)
    return prev_end - pd.Timedelta(days=n_days - 1), prev_end


def kpi_comparison(df: pd.DataFrame, start, end, status=None, produk=None, teknik=None) -> dict:
    """KPI periode terpilih vs periode sebelumnya (filter lain sama)."""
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
    """Satu baris per pesanan (status melekat di level pesanan)."""
    return d.drop_duplicates("order_id")


def status_summary(d: pd.DataFrame) -> list[dict]:
    """Jumlah pesanan unik per status + persentase. Urut sesuai STATUS_LABELS."""
    if d.empty:
        return []
    s = _orders(d)["status"].value_counts()
    order = [k for k in STATUS_LABELS if k in s.index] + sorted(k for k in s.index if k not in STATUS_LABELS)
    total = int(s.sum())
    return [{"status": k, "label": STATUS_LABELS.get(k, str(k)), "value": int(s[k]),
             "pct": s[k] / total * 100} for k in order]


def pipeline_kpi(d: pd.DataFrame) -> dict:
    """Pesanan yang masih berjalan: sedang produksi & menunggu produksi (draft/confirmed)."""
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
    """Revenue bulanan N bulan terakhir + total & pertumbuhan vs N bulan sebelumnya."""
    t = sales_trend(d)
    points = t[-months:]
    prev = t[-2 * months:-months] if len(t) >= 2 * months else []
    total = float(sum(p["value"] for p in points))
    prev_total = float(sum(p["value"] for p in prev)) if prev else None
    return {"points": points, "total": total, "previous_total": prev_total,
            "change_pct": pct_change(total, prev_total)}


def daily_activity(d: pd.DataFrame, days: int = 7, end=None) -> list[dict]:
    """Jumlah pesanan & revenue per hari untuk `days` hari terakhir s/d `end`
    (default: tanggal pesanan terakhir). Hari tanpa pesanan tetap muncul (0)."""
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
    """Kontribusi tiap produk (persen, total 100%). metric: 'orders' | 'quantity' | 'line_total'.
    'orders' = jumlah pesanan yang memuat produk tsb; pesanan multi-produk dihitung di tiap produknya."""
    if d.empty:
        return []
    if metric == "orders":
        s = d.groupby("produk")["order_id"].nunique()
    else:
        s = d.groupby("produk")[metric].sum()
    s = s[s > 0].sort_values(ascending=False)
    total = s.sum()
    return [{"label": str(k), "value": float(v), "pct": float(v / total * 100)} for k, v in s.items()]