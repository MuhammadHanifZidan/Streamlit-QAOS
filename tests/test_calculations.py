"""Unit Test Validasi Perhitungan & Kualitas Data (`core/calculations.py` & `core/data_source.py`).

Tujuan Pengujian (Data Quality Assurance oleh Data Scientist):
    Memastikan seluruh rumus KPI, filter tanggal inklusif, penanganan missing values ('Tidak diketahui'),
    eksklusi pesanan batal ('cancelled'), pengisian periode kosong (zero-filling time-series),
    serta pencegahan double-counting pada pesanan multi-item bekerja akurat 100%.
"""
import pandas as pd
from core import calculations as c
from core import data_source as ds
from core.mock import generate_mock_order_items


def _df(rows):
    """Helper pembuat DataFrame uji berskema standar untuk mengisolasi skenario kasus tepi (edge-cases)."""
    base = dict(order_code="X", status="finished", produk="Kaos", teknik="DTF",
                material="Drill", is_grosir_applied=False)
    return pd.DataFrame([{**base, **r} for r in rows])


def test_kpi_basic():
    """Validasi anti double-counting: 1 pesanan dengan 2 baris item wajib dihitung 1 pesanan unik."""
    df = _df([
        dict(order_id=1, order_date="2025-01-10", quantity=2, line_total=100.0),
        dict(order_id=1, order_date="2025-01-10", quantity=3, line_total=200.0),  # order sama, 2 item
        dict(order_id=2, order_date="2025-02-10", quantity=5, line_total=300.0),
    ])
    k = c.kpi(c.apply_filters(df))
    assert k["total_pesanan"] == 2          # bukan 3: tidak double count
    assert k["total_revenue"] == 600.0
    assert k["total_quantity"] == 10
    assert k["avg_order_value"] == 300.0


def test_cancelled_excluded_by_default():
    """Pastikan pesanan batal ('cancelled') tidak masuk ke perhitungan omzet secara default."""
    df = _df([
        dict(order_id=1, order_date="2025-01-10", quantity=1, line_total=100.0),
        dict(order_id=2, order_date="2025-01-11", quantity=1, line_total=999.0, status="cancelled"),
    ])
    assert c.kpi(c.apply_filters(df))["total_revenue"] == 100.0
    assert c.kpi(c.apply_filters(df, status=["cancelled"]))["total_revenue"] == 999.0


def test_end_date_inclusive():
    df = _df([dict(order_id=1, order_date="2025-01-31", quantity=1, line_total=10.0)])
    assert len(c.apply_filters(df, end="2025-01-31")) == 1


def test_null_categories_become_unknown():
    df = _df([dict(order_id=1, order_date="2025-01-10", quantity=1, line_total=10.0, teknik=None)])
    d = c.apply_filters(df)
    assert d["teknik"].iloc[0] == c.UNKNOWN
    assert len(c.apply_filters(df, teknik=[c.UNKNOWN])) == 1


def test_trend_fills_empty_months():
    """Pastikan bulan kosong di tengah rentang waktu tetap muncul dengan nilai 0.0 (zero-filling)."""
    df = _df([
        dict(order_id=1, order_date="2025-01-10", quantity=1, line_total=10.0),
        dict(order_id=2, order_date="2025-03-10", quantity=1, line_total=30.0),
    ])
    t = c.sales_trend(c.apply_filters(df))
    assert [x["period"] for x in t] == ["2025-01", "2025-02", "2025-03"]
    assert t[1]["value"] == 0.0


def test_yearly_orders_fills_gap_and_counts_unique():
    df = _df([
        dict(order_id=1, order_date="2022-05-10", quantity=1, line_total=10.0),
        dict(order_id=1, order_date="2022-05-10", quantity=2, line_total=20.0),  # order sama, 2 item
        dict(order_id=2, order_date="2024-05-10", quantity=1, line_total=30.0),
    ])
    y = c.orders_per_year(c.apply_filters(df))
    assert [x["period"] for x in y] == ["2022", "2023", "2024"]
    assert [x["value"] for x in y] == [1, 0, 1]


def test_monthly_orders_fills_gap_and_counts_unique():
    df = _df([
        dict(order_id=1, order_date="2026-01-10", quantity=1, line_total=10.0),
        dict(order_id=1, order_date="2026-01-10", quantity=3, line_total=30.0),  # order sama, 2 item
        dict(order_id=2, order_date="2026-03-15", quantity=2, line_total=20.0),
    ])
    m = c.orders_per_month(c.apply_filters(df))
    assert [x["period"] for x in m] == ["2026-01", "2026-02", "2026-03"]
    assert [x["value"] for x in m] == [1, 0, 1]


def test_share_top_n_groups_rest():
    rows = [dict(order_id=i, order_date="2025-01-10", quantity=i + 1, line_total=1.0, produk=f"P{i}")
            for i in range(10)]
    s = c.share_by(c.apply_filters(_df(rows)), "produk", "quantity", top_n=3)
    assert len(s) == 4 and s[-1]["label"] == "Lainnya"
    assert sum(x["value"] for x in s) == sum(range(1, 11))


def test_share_orders_counts_unique():
    df = _df([
        dict(order_id=1, order_date="2025-01-10", quantity=1, line_total=1.0),
        dict(order_id=1, order_date="2025-01-10", quantity=1, line_total=1.0),
    ])
    assert c.share_by(c.apply_filters(df), "teknik", "orders")[0]["value"] == 1.0


def test_empty_inputs_do_not_crash():
    d = c.apply_filters(generate_mock_order_items(), start="2100-01-01")
    assert d.empty
    assert c.kpi(d)["avg_order_value"] == 0.0
    assert c.sales_trend(d) == [] and c.orders_per_month(d) == [] and c.orders_per_year(d) == []
    assert c.share_by(d, "produk") == [] and c.treemap(d) == []


def test_mock_end_to_end():
    d = c.apply_filters(generate_mock_order_items())
    assert c.kpi(d)["total_revenue"] > 0
    assert abs(sum(x["value"] for x in c.sales_trend(d)) - d["line_total"].sum()) < 1
    assert abs(sum(x["value"] for x in c.treemap(d)) - d["line_total"].sum()) < 1
    assert sum(x["value"] for x in c.orders_per_year(d)) == c.kpi(d)["total_pesanan"]
    assert sum(x["value"] for x in c.orders_per_month(d)) == c.kpi(d)["total_pesanan"]


# ---------- tab Ringkasan (Alternatif) ----------
def test_pct_change():
    assert c.pct_change(120, 100) == 20.0
    assert c.pct_change(50, 100) == -50.0
    assert c.pct_change(10, 0) is None and c.pct_change(10, None) is None


def test_previous_period_same_length():
    """Pastikan durasi hari pada periode pembanding sama persis (apple-to-apple) dengan periode aktif."""
    ps, pe = c.previous_period("2025-02-01", "2025-02-28")   # 28 hari
    assert pe == pd.Timestamp("2025-01-31")
    assert ps == pd.Timestamp("2025-01-04")
    assert (pe - ps).days + 1 == 28


def test_kpi_comparison():
    df = _df([
        dict(order_id=1, order_date="2025-01-15", quantity=1, line_total=100.0),   # periode lalu
        dict(order_id=2, order_date="2025-02-10", quantity=1, line_total=100.0),
        dict(order_id=3, order_date="2025-02-20", quantity=1, line_total=50.0),
        dict(order_id=4, order_date="2025-01-20", quantity=1, line_total=999.0, status="cancelled"),
    ])
    r = c.kpi_comparison(df, "2025-02-01", "2025-02-28")
    assert r["current"]["total_revenue"] == 150.0
    assert r["previous"]["total_revenue"] == 100.0          # cancelled tidak ikut
    assert r["change_pct"]["total_revenue"] == 50.0
    assert r["change_pct"]["total_pesanan"] == 100.0
    assert r["change_pct"]["avg_order_value"] == -25.0       # 75 vs 100


def test_kpi_comparison_no_previous_data():
    df = _df([dict(order_id=1, order_date="2025-02-10", quantity=1, line_total=100.0)])
    r = c.kpi_comparison(df, "2025-02-01", "2025-02-28")
    assert r["change_pct"]["total_revenue"] is None


def test_status_summary_counts_unique_orders():
    df = _df([
        dict(order_id=1, order_date="2025-01-10", quantity=1, line_total=1.0, status="finished"),
        dict(order_id=1, order_date="2025-01-10", quantity=1, line_total=1.0, status="finished"),
        dict(order_id=2, order_date="2025-01-10", quantity=1, line_total=1.0, status="production"),
        dict(order_id=3, order_date="2025-01-10", quantity=1, line_total=1.0, status="draft"),
    ])
    s = c.status_summary(c.apply_filters(df))
    assert [x["status"] for x in s] == ["draft", "production", "finished"]   # urut STATUS_LABELS
    assert [x["value"] for x in s] == [1, 1, 1]
    assert s[1]["label"] == "Produksi"
    assert abs(sum(x["pct"] for x in s) - 100) < 1e-9


def test_pipeline_kpi():
    df = _df([
        dict(order_id=1, order_date="2025-01-10", quantity=1, line_total=1.0, status="production"),
        dict(order_id=1, order_date="2025-01-10", quantity=1, line_total=1.0, status="production"),
        dict(order_id=2, order_date="2025-01-10", quantity=1, line_total=1.0, status="confirmed"),
        dict(order_id=3, order_date="2025-01-10", quantity=1, line_total=1.0, status="draft"),
        dict(order_id=4, order_date="2025-01-10", quantity=1, line_total=1.0, status="finished"),
    ])
    p = c.pipeline_kpi(c.apply_filters(df))
    assert p["dalam_produksi"] == 1 and p["menunggu_produksi"] == 2
    assert p["draft"] == 1 and p["confirmed"] == 1 and p["total_aktif"] == 3
    assert abs(p["pct_produksi_dari_aktif"] - 100 / 3) < 1e-9


def test_recent_trend_growth():
    rows = [dict(order_id=m, order_date=f"2025-{m:02d}-10", quantity=1, line_total=float(v))
            for m, v in zip(range(1, 5), [10, 10, 20, 10])]
    r = c.recent_trend(c.apply_filters(_df(rows)), months=2)
    assert [p["period"] for p in r["points"]] == ["2025-03", "2025-04"]
    assert r["total"] == 30.0 and r["previous_total"] == 20.0
    assert r["change_pct"] == 50.0


def test_recent_trend_not_enough_history():
    df = _df([dict(order_id=1, order_date="2025-01-10", quantity=1, line_total=10.0)])
    r = c.recent_trend(c.apply_filters(df), months=6)
    assert len(r["points"]) == 1 and r["change_pct"] is None


def test_daily_activity_fills_empty_days():
    df = _df([
        dict(order_id=1, order_date="2025-01-10", quantity=1, line_total=10.0),
        dict(order_id=1, order_date="2025-01-10", quantity=1, line_total=5.0),
        dict(order_id=2, order_date="2025-01-07", quantity=1, line_total=7.0),
        dict(order_id=3, order_date="2025-01-01", quantity=1, line_total=99.0),   # di luar 7 hari
    ])
    a = c.daily_activity(c.apply_filters(df), days=7)
    assert [x["date"] for x in a][0] == "2025-01-04" and a[-1]["date"] == "2025-01-10"
    assert len(a) == 7
    assert a[-1]["orders"] == 1 and a[-1]["revenue"] == 15.0
    assert sum(x["orders"] for x in a) == 2
    assert c.daily_activity(c.apply_filters(df), days=3, end="2025-01-20")[-1]["orders"] == 0


def test_product_popularity_sums_to_100():
    df = _df([
        dict(order_id=1, order_date="2025-01-10", quantity=1, line_total=1.0, produk="Kaos"),
        dict(order_id=1, order_date="2025-01-10", quantity=1, line_total=1.0, produk="Kaos"),
        dict(order_id=2, order_date="2025-01-10", quantity=1, line_total=1.0, produk="Kaos"),
        dict(order_id=2, order_date="2025-01-10", quantity=1, line_total=1.0, produk="Topi"),
        dict(order_id=3, order_date="2025-01-10", quantity=1, line_total=1.0, produk="Hoodie"),
    ])
    p = c.product_popularity(c.apply_filters(df))
    assert p[0]["label"] == "Kaos" and p[0]["value"] == 2.0     # order 1 tidak double count
    assert p[0]["pct"] == 50.0
    assert abs(sum(x["pct"] for x in p) - 100) < 1e-9


def test_alt_tab_empty_inputs_do_not_crash():
    d = c.apply_filters(generate_mock_order_items(), start="2100-01-01")
    assert c.status_summary(d) == [] and c.product_popularity(d) == []
    assert c.daily_activity(d) == []
    assert c.pipeline_kpi(d)["pct_produksi_dari_aktif"] == 0.0
    assert c.recent_trend(d)["points"] == [] and c.recent_trend(d)["change_pct"] is None


# ---------- normalisasi status & mode mock ----------
def test_status_normalization_and_date_filter(monkeypatch):
    assert ds.normalize_status("Selesai") == "finished"
    assert ds.normalize_status("Proses Sablon/Bordir") == "production"
    assert ds.normalize_status("Dibatalkan") == "cancelled"
    assert ds.normalize_status("Menunggu Produksi") == "confirmed"
    assert ds.normalize_status("Siap Dikirim") == "confirmed"
    assert ds.normalize_status("READY_TO_SHIP") == "confirmed"
    assert ds.normalize_status("Quotation") == "draft"
    assert ds.normalize_status("Menunggu DP") == "draft"
    assert ds.normalize_status("WAITING_DP") == "draft"
    assert ds.normalize_status("IN_PRODUCTION") == "production"
    assert ds.normalize_status("COMPLETED") == "finished"
    assert ds.normalize_status("") == "draft"

    monkeypatch.setenv("DATA_SOURCE", "mock")
    monkeypatch.setenv("USE_MOCK", "true")
    oct_only = ds.get_order_items(start="2025-10-01", end="2025-10-31")
    assert not oct_only.empty
    assert (oct_only["order_date"].dt.month == 10).all()
