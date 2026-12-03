import pandas as pd
from core import calculations as c
from core.mock import generate_mock_order_items


def _df(rows):
    base = dict(order_code="X", status="finished", produk="Kaos", teknik="DTF",
                material="Drill", is_grosir_applied=False)
    return pd.DataFrame([{**base, **r} for r in rows])


def test_kpi_basic():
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
    df = _df([
        dict(order_id=1, order_date="2025-01-10", quantity=1, line_total=10.0),
        dict(order_id=2, order_date="2025-03-10", quantity=1, line_total=30.0),
    ])
    t = c.sales_trend(c.apply_filters(df))
    assert [x["period"] for x in t] == ["2025-01", "2025-02", "2025-03"]
    assert t[1]["value"] == 0.0


def test_yearly_fills_gap_year():
    df = _df([
        dict(order_id=1, order_date="2022-05-10", quantity=1, line_total=10.0),
        dict(order_id=2, order_date="2024-05-10", quantity=1, line_total=30.0),
    ])
    y = c.revenue_per_year(c.apply_filters(df))
    assert [x["period"] for x in y] == ["2022", "2023", "2024"]
    assert y[1]["value"] == 0.0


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
    assert c.sales_trend(d) == [] and c.revenue_per_year(d) == []
    assert c.share_by(d, "produk") == [] and c.treemap(d) == []


def test_mock_end_to_end():
    d = c.apply_filters(generate_mock_order_items())
    assert c.kpi(d)["total_revenue"] > 0
    assert abs(sum(x["value"] for x in c.sales_trend(d)) - d["line_total"].sum()) < 1
    assert abs(sum(x["value"] for x in c.treemap(d)) - d["line_total"].sum()) < 1