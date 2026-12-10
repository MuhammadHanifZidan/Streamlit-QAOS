"""Unit Test Validasi Komponen Analitik & Automated Insights Dashboard 1 (`dashboard/dashboard1_ui.py`).

Tujuan Pengujian:
    Memastikan aturan logika bisnis pada `compute_dashboard1_insights` (pertumbuhan YoY, dominasi
    produk, bahan baku utama Treemap, dan peringatan kapasitas mesin) serta rendering UI berjalan
    stabil termasuk saat filter menghasilkan data kosong (empty state).
"""
from core import calculations as calc
from core.mock import generate_mock_order_items
from dashboard.dashboard1_ui import (
    _binary_treemap,
    build_dashboard1_html,
    compute_dashboard1_insights,
)
from dashboard.dashboard2_ui import (
    build_dashboard2_html,
    get_iframe_target,
    wrap_for_streamlit_html,
)


def test_binary_treemap_preserves_total_area():
    items = [(0, 50.0), (1, 30.0), (2, 15.0), (3, 5.0)]
    rects = _binary_treemap(items, 0.0, 0.0, 100.0, 100.0)
    assert len(rects) == 4
    total_area = sum(w * h for _, _, _, w, h in rects)
    assert abs(total_area - 10_000.0) < 1e-6


def test_build_dashboard1_html_with_multiyear_mock_data():
    raw = generate_mock_order_items(n_orders=400, seed=42)
    dmin, dmax = raw["order_date"].min().date(), raw["order_date"].max().date()
    d = calc.apply_filters(raw, dmin, dmax)

    html_out = build_dashboard1_html(
        cmp=calc.kpi_comparison(raw, dmin, dmax),
        trend=calc.sales_trend(d),
        yearly=calc.orders_per_year(d),
        prod_qty=calc.share_by(d, "produk", "quantity"),
        treemap_rows=calc.treemap(d),
        teknik_orders=calc.share_by(d, "teknik", "orders"),
        current_year=2026,
    )

    for expected in (
        "Total Pesanan",
        "Total Revenue",
        "Total Quantity",
        "Rata-rata Nilai Pesanan",
        "Tren Penjualan (Revenue per Bulan)",
        "Total Pesanan per Tahun",
        "* 2026 berjalan",
        "Produk Terlaris (Quantity)",
        "TOTAL PCS",
        "Revenue: Produk → Material",
        "Jenis Teknik",
        "d1-tm-tile",
        "d1-donut-cluster",
        "d1-insight",
        "Rata-rata:",
    ):
        assert expected in html_out

    w1 = wrap_for_streamlit_html(html_out)
    script_body = w1.split("<script>", 1)[1].split("</script>", 1)[0]
    assert "<" not in script_body
    assert ">" not in script_body
    assert "--" not in script_body


def test_dashboard1_and_dashboard2_no_mount_id_collision():
    raw = calc.clean(generate_mock_order_items(n_orders=60, seed=11))
    dmin, dmax = raw["order_date"].min().date(), raw["order_date"].max().date()
    d = calc.apply_filters(raw, dmin, dmax)
    cmp = calc.kpi_comparison(raw, dmin, dmax)

    h1 = build_dashboard1_html(
        cmp=cmp,
        trend=calc.sales_trend(d),
        yearly=calc.orders_per_year(d),
        prod_qty=calc.share_by(d, "produk", "quantity"),
        treemap_rows=calc.treemap(d),
        teknik_orders=calc.share_by(d, "teknik", "orders"),
    )
    h2 = build_dashboard2_html(
        cmp=cmp,
        pipe=calc.pipeline_kpi(d),
        rt=calc.recent_trend(d, months=6),
        a7=calc.daily_activity(d, days=7, end=dmax),
        ss=calc.status_summary(d),
        pp=calc.product_popularity(d, "orders"),
    )

    # Pastikan mount ID unik saat Dashboard 1 & Dashboard 2 berada di halaman tab yang sama
    w1 = wrap_for_streamlit_html(h1)
    w2 = wrap_for_streamlit_html(h2)
    id1 = w1.split('id="', 1)[1].split('"', 1)[0]
    id2 = w2.split('id="', 1)[1].split('"', 1)[0]
    assert id1 != id2


def test_compute_dashboard1_insights_and_empty_state():
    ins = compute_dashboard1_insights(
        trend=[{"period": "2025-10", "value": 20_000_000.0}, {"period": "2025-11", "value": 30_000_000.0}],
        yearly=[{"period": "2024", "value": 50}, {"period": "2025", "value": 75}],
        prod_qty=[{"label": "Kaos", "value": 500.0}, {"label": "Polo", "value": 200.0}],
        treemap_rows=[
            {"produk": "Kaos", "material": "Combed 30s", "value": 35_000_000.0},
            {"produk": "Polo", "material": "Lacoste", "value": 15_000_000.0},
        ],
        teknik_orders=[{"label": "Sablon DTF", "value": 70.0}, {"label": "Bordir", "value": 30.0}],
        current_year=2026,
    )
    assert ins["trend"]["tone"] == "ok"
    assert "+50,0%" in ins["trend"]["html"]
    assert ins["yearly"]["tone"] == "ok"
    assert "Pertumbuhan YoY" == ins["yearly"]["tag"]
    assert ins["produk_qty"]["tag"] == "Dominasi Produksi"
    assert ins["treemap"]["tag"] == "Kombinasi Emas"
    assert "Combed 30s" in ins["treemap"]["html"]
    assert ins["teknik"]["tag"] == "Kapasitas Mesin"

    # Empty state aman tanpa crash
    empty_html = build_dashboard1_html(
        cmp=calc.kpi_comparison(generate_mock_order_items(n_orders=10, seed=1), "2100-01-01", "2100-01-31"),
        trend=[],
        yearly=[],
        prod_qty=[],
        treemap_rows=[],
        teknik_orders=[],
    )
    assert "Belum ada data" in empty_html


def test_iframe_target_supports_both_dashboards():
    assert get_iframe_target({}) is None
    assert get_iframe_target({"view": "1"}) == 1
    assert get_iframe_target({"dashboard": "1"}) == 1
    assert get_iframe_target({"tab": "main"}) == 1
    assert get_iframe_target({"view": "2"}) == 2
    assert get_iframe_target({"iframe": "1"}) == 2
