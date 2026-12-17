"""Unit Test Validasi Komponen Analitik & Automated Insights Dashboard 1 (`dashboard/dashboard1_ui.py`).

Tujuan Pengujian:
    Memastikan aturan logika bisnis pada `compute_dashboard1_insights` (pertumbuhan YoY, dominasi
    produk, bahan baku utama Treemap, dan peringatan kapasitas mesin) serta rendering UI berjalan
    stabil termasuk saat filter menghasilkan data kosong (empty state).
"""
from core import calculations as calc
from core.mock import generate_mock_order_items
from dashboard.dashboard1_ui import (
    OTHER_SLICE_COLOR,
    PRODUCT_FAMILIES,
    TEKNIK_PALETTE,
    UNKNOWN_SLICE_COLOR,
    _binary_treemap,
    _build_full_trend_svg,
    _build_monthly_orders_svg,
    _build_share_donut_html,
    _build_treemap_html,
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
        "SETUP TEKNIK",
        "1 pesanan bisa &gt;1 teknik",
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


def test_trend_hover_only_and_average_line_not_occluded():
    svg = _build_full_trend_svg([
        {"period": "2026-09", "value": 30_000_000.0},
        {"period": "2026-10", "value": 30_000_000.0},
        {"period": "2026-11", "value": 45_000_000.0},
        {"period": "2026-12", "value": 25_000_000.0},
    ])
    # Tidak ada tooltip revenue statis/default (termasuk bulan paling recent maupun puncak)
    assert "d1-pt-callout-default" not in svg
    assert "d1-peak-static" not in svg
    assert svg.count('class="d1-pt-callout"') == 4

    # Urutan layer SVG: garis rata-rata berada DI BELAKANG garis tren & titik data (tidak menimpa data primer)
    avg_pos = svg.index('class="d1-avg-layer"')
    curve_pos = svg.index('class="d1-curve-layer"')
    dots_pos = svg.index('class="d1-dots-layer"')
    hover_pos = svg.index('class="d1-hover-layer"')
    assert avg_pos < curve_pos < dots_pos < hover_pos
    assert "Rata-rata: Rp 32,5 jt" in svg
    assert "+25,0%" in svg or "-44,4%" in svg


def test_donut_colors_distinct_and_synced_with_treemap():
    donut = _build_share_donut_html(
        [
            {"label": "Kaos", "value": 400.0},
            {"label": "Poloshirt", "value": 250.0},
            {"label": "Jaket", "value": 120.0},
            {"label": "Tidak diketahui", "value": 40.0},
            {"label": "Lainnya", "value": 30.0},
        ],
        unit_label="pcs",
        center_sub="TOTAL PCS",
    )
    assert "d1-donut-sep" in donut
    assert "d1-share-track" not in donut
    assert OTHER_SLICE_COLOR in donut
    assert UNKNOWN_SLICE_COLOR in donut
    # Pastikan semua 5 segmen memiliki warna unik (tidak ada tabrakan warna)
    seg_fills = [
        part.split('"', 1)[0]
        for part in donut.split('class="d1-dot" style="background:')[1:]
    ]
    assert len(seg_fills) == 5
    assert len(set(seg_fills)) == 5

    # Pastikan Donut Produk & Treemap memakai warna produk yang konsisten walau urutan Qty != Revenue,
    # serta Donut Jenis Teknik memakai palet terpisah (TEKNIK_PALETTE).
    raw = generate_mock_order_items(n_orders=60, seed=5)
    dmin, dmax = raw["order_date"].min().date(), raw["order_date"].max().date()
    html_out = build_dashboard1_html(
        cmp=calc.kpi_comparison(raw, dmin, dmax),
        trend=calc.sales_trend(calc.apply_filters(raw, dmin, dmax)),
        yearly=calc.orders_per_year(calc.apply_filters(raw, dmin, dmax)),
        prod_qty=[{"label": "Topi", "value": 500.0}, {"label": "Jaket", "value": 100.0}],
        treemap_rows=[
            {"produk": "Jaket", "material": "Fleece", "value": 25_000_000.0},
            {"produk": "Topi", "material": "Drill", "value": 10_000_000.0},
        ],
        teknik_orders=[{"label": "Bordir Komputer", "value": 30.0}, {"label": "Sablon DTF", "value": 20.0}],
    )
    assert TEKNIK_PALETTE[0] in html_out
    # Legend Treemap untuk Jaket (#2 di Donut Qty -> PRODUCT_FAMILIES[1][0]) wajib memakai warna yang sama dengan Donut Qty
    tm_leg = html_out.split('<div class="d1-tm-legend">', 1)[1].split("</div>", 1)[0]
    jaket_pill = tm_leg.split("<span>Jaket ")[0].rsplit("background:", 1)[1].split(";", 1)[0]
    assert jaket_pill == PRODUCT_FAMILIES[1][0]


def test_interactive_plotly_style_treemap_hierarchy_and_drilldown():
    rows = [
        {"produk": "Kaos", "material": "Combed 30s", "value": 40_000_000.0},
        {"produk": "Kaos", "material": "Combed 24s", "value": 20_000_000.0},
        {"produk": "Poloshirt", "material": "Lacoste", "value": 25_000_000.0},
        {"produk": "Jaket", "material": "Fleece", "value": 8_000_000.0},
        {"produk": "Kemeja", "material": "Drill", "value": 3_000_000.0},
        {"produk": "Hoodie", "material": "Fleece", "value": 2_000_000.0},
        {"produk": "Topi", "material": "Canvas", "value": 1_200_000.0},
        {"produk": "Tote Bag", "material": "Canvas", "value": 800_000.0},
    ]
    tm_html = _build_treemap_html(rows)

    # 1. Pathbar & grup animasi spatial-morphing ala Plotly tersedia untuk seluruh 7 produk
    assert "d1-tm-pathbar" in tm_html
    assert "Semua Produk" in tm_html
    assert "d1-tm-view-root" in tm_html
    assert "width: 100% !important; height: 100% !important;" in tm_html
    for idx in range(7):
        assert f"d1-tm-g{idx}" in tm_html

    # 2. Seluruh 7 produk muncul di pill legend drill-down (produk ke-7 'Tote Bag' tidak terpotong/terlewat)
    tm_leg = tm_html.split('<div class="d1-tm-legend">', 1)[1].split("</div>", 1)[0]
    assert "Tote Bag" in tm_leg

    # 3. Tooltip menampilkan dual-share (% di dalam produk & % terhadap total revenue) serta tanpa opacity pudar
    assert "Porsi di Kaos:" in tm_html
    assert "Porsi Total Revenue:" in tm_html
    assert ";opacity:" not in tm_html

    # 4. Gaya aktif tombol filter 'Semua' dan tombol tiap Produk wajib seragam (tidak full-dark berbeda sendiri)
    scoped_style = tm_html.split("<style>", 1)[1].split("</style>", 1)[0]
    root_decl = scoped_style.split(".d1-tm-leg-root { ", 1)[1].split(" }", 1)[0]
    p0_decl = scoped_style.split(".d1-tm-leg-p0 { ", 1)[1].split(" }", 1)[0]
    assert root_decl == p0_decl
    assert "#EEF2FF" in root_decl


def test_orders_bar_chart_toggle_defaults_to_monthly_for_single_year_and_yearly_for_multiyear():
    raw = generate_mock_order_items(n_orders=200, seed=7)

    # 1. Data hanya mencakup 1 tahun unik (== 1) -> default otomatis ke Bulanan
    d_1yr = calc.apply_filters(raw, "2026-01-01", "2026-12-31")
    assert d_1yr["order_date"].dt.year.nunique() == 1
    html_1yr = build_dashboard1_html(
        cmp=calc.kpi_comparison(raw, "2026-01-01", "2026-12-31"),
        trend=calc.sales_trend(d_1yr),
        yearly=calc.orders_per_year(d_1yr),
        monthly_orders=calc.orders_per_month(d_1yr),
        prod_qty=calc.share_by(d_1yr, "produk", "quantity"),
        treemap_rows=calc.treemap(d_1yr),
        teknik_orders=calc.share_by(d_1yr, "teknik", "orders"),
        current_year=2026,
    )
    assert "d1-seg-wrap" in html_1yr
    assert "Bulanan" in html_1yr and "Tahunan" in html_1yr
    assert "Total Pesanan per Bulan" in html_1yr
    assert "Total Pesanan per Tahun" in html_1yr
    assert 'class="d1-ord-radio d1-ord-mode-mo" checked />' in html_1yr
    assert 'class="d1-ord-radio d1-ord-mode-yr" />' in html_1yr

    # 2. Data melintasi > 1 tahun unik -> default otomatis berganti ke Tahunan (tetap bisa diklik ke Bulanan)
    d_multi = calc.apply_filters(raw, "2024-01-01", "2026-12-31")
    assert d_multi["order_date"].dt.year.nunique() > 1
    html_multi = build_dashboard1_html(
        cmp=calc.kpi_comparison(raw, "2024-01-01", "2026-12-31"),
        trend=calc.sales_trend(d_multi),
        yearly=calc.orders_per_year(d_multi),
        monthly_orders=calc.orders_per_month(d_multi),
        prod_qty=calc.share_by(d_multi, "produk", "quantity"),
        treemap_rows=calc.treemap(d_multi),
        teknik_orders=calc.share_by(d_multi, "teknik", "orders"),
        current_year=2026,
    )
    assert 'class="d1-ord-radio d1-ord-mode-mo" />' in html_multi
    assert 'class="d1-ord-radio d1-ord-mode-yr" checked />' in html_multi

    # 3. Verifikasi SVG bar chart bulanan & insight bulanan
    mo_svg = _build_monthly_orders_svg([
        {"period": "2026-01", "value": 10},
        {"period": "2026-02", "value": 0},
        {"period": "2026-03", "value": 15},
    ])
    assert 'aria-label="Total Pesanan per Bulan"' in mo_svg
    assert "Rata-rata: 8,3/bln" in mo_svg
    assert "d1MoPeakGrad" in mo_svg and "d1YrPeakGrad" not in mo_svg

    ins_mo = compute_dashboard1_insights(
        trend=[{"period": "2026-01", "value": 10_000_000.0}, {"period": "2026-02", "value": 12_000_000.0}],
        yearly=[{"period": "2026", "value": 25}],
        monthly_orders=[
            {"period": "2026-01", "value": 10},
            {"period": "2026-02", "value": 15},
        ],
        prod_qty=[],
        treemap_rows=[],
        teknik_orders=[],
        current_year=2026,
    )
    assert ins_mo["monthly_orders"]["tone"] == "ok"
    assert ins_mo["monthly_orders"]["tag"] == "Order Naik"
    assert "+50,0%" in ins_mo["monthly_orders"]["html"]
