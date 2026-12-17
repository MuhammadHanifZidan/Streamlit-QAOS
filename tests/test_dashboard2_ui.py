"""Unit Test Validasi Komponen Operasional, Insight, & Mode Iframe Dashboard 2 (`dashboard/dashboard2_ui.py`).

Tujuan Pengujian:
    Memastikan format ringkas mata uang Rupiah, akurasi aturan rekomendasi operasional
    (`compute_dashboard2_insights` seperti peringatan tindak lanjut DP & analisis Pareto produk),
    serta deteksi parameter query URL untuk integrasi embed `<iframe>` ke Web OMS utama.
"""
import pandas as pd

from core import calculations as calc
from core.mock import generate_mock_order_items
from dashboard.dashboard2_ui import (
    build_dashboard2_html,
    build_filter_header_html,
    compute_dashboard2_insights,
    fmt_rupiah_inline,
    fmt_rupiah_kpi,
    get_dashboard2_filter_css,
    is_iframe_query,
    parse_csv_query,
    summarize_filter_selection,
    wrap_for_streamlit_html,
)


def test_rupiah_formatting_matches_reference_style():
    assert fmt_rupiah_kpi(186_400_000) == "Rp186,4 jt"
    assert fmt_rupiah_kpi(1_450_000) == "Rp1,45 jt"
    assert fmt_rupiah_inline(186_400_000) == "Rp 186,4 jt"
    assert fmt_rupiah_inline(58_200_000) == "Rp 58,2 jt"


def test_build_dashboard2_html_with_mock_data():
    raw = generate_mock_order_items(n_orders=120, seed=7)
    d = calc.apply_filters(raw, start="2026-06-01", end="2026-11-30")
    cmp = calc.kpi_comparison(raw, "2026-06-01", "2026-11-30")
    pipe = calc.pipeline_kpi(d)
    rt = calc.recent_trend(d, months=6)
    a7 = calc.daily_activity(d, days=7, end="2026-11-30")
    ss = calc.status_summary(d)
    pp = calc.product_popularity(d, "orders")

    html_out = build_dashboard2_html(cmp=cmp, pipe=pipe, rt=rt, a7=a7, ss=ss, pp=pp)

    for expected in (
        "Total Penjualan",
        "Total Pesanan",
        "Rata-rata Pesanan",
        "Dalam Produksi",
        "Siap Kirim &amp; DP",
        "Tren Penjualan",
        "Aktivitas (7 Hari)",
        "Total Nilai Transaksi",
        "Rata-rata:",
        "Status Pesanan",
        "Distribusi pesanan aktif &amp; selesai",
        "TOTAL",
        "Selesai</div>",
        "Produksi",
        "Menunggu DP",
        "Siap Dikirim",
        "Produk Terpopuler",
        "1 pesanan bisa &gt;1 produk",
        "Kategori Terlaris:",
        "#1 Terlaris",
        "d2-donut-cluster",
        "d2-insight",
    ):
        assert expected in html_out

    # Pastikan donut + legend tidak lagi memakai justify-content: space-between yang bikin gap jauh
    status_css = html_out.split(".d2-status-body {", 1)[1].split("}", 1)[0]
    assert "flex-start" in status_css
    assert "space-between" not in status_css

    assert "d2LineGrad" in html_out
    assert "d2AreaGrad" in html_out
    assert "d2-donut-seg" in html_out

    wrapped = wrap_for_streamlit_html(html_out)
    assert "d2-mount-point" in wrapped
    assert "dashboard2-resize" in wrapped
    script_body = wrapped.split("<script>", 1)[1].split("</script>", 1)[0]
    assert "<" not in script_body
    assert ">" not in script_body
    assert "--" not in script_body


def test_compute_dashboard2_insights_scenarios():
    # Skenario tren naik + ada pesanan menunggu DP + dominasi Pareto 2 produk
    rt_up = {
        "points": [
            {"period": "2026-09", "value": 20_000_000.0},
            {"period": "2026-10", "value": 35_000_000.0},
            {"period": "2026-11", "value": 42_000_000.0},
        ],
        "total": 97_000_000.0,
        "change_pct": 15.0,
    }
    a7 = [
        {"date": "2026-11-29", "orders": 0, "revenue": 0.0},
        {"date": "2026-11-30", "orders": 6, "revenue": 9_000_000.0},
    ]
    ss_dp = [
        {"status": "draft", "label": "Draft", "value": 3, "pct": 15.0},
        {"status": "production", "label": "Produksi", "value": 5, "pct": 25.0},
        {"status": "finished", "label": "Selesai", "value": 12, "pct": 60.0},
    ]
    pipe_dp = {"dalam_produksi": 5, "confirmed": 0, "draft": 3}
    pp = [
        {"label": "Kaos Oblong", "value": 12, "pct": 60.0},
        {"label": "Polo Shirt", "value": 5, "pct": 25.0},
        {"label": "Topi", "value": 3, "pct": 15.0},
    ]

    ins = compute_dashboard2_insights(rt=rt_up, a7=a7, ss=ss_dp, pp=pp, pipe=pipe_dp)
    assert ins["trend"]["tone"] == "ok"
    assert ins["trend"]["tag"] == "Tren Meningkat"
    assert "+20,0%" in ins["trend"]["html"]
    assert ins["status"]["tone"] == "warn"
    assert ins["status"]["tag"] == "Tindak Lanjut DP"
    assert "3 pesanan" in ins["status"]["html"]
    assert ins["product"]["tag"] == "Dominasi Produk"
    assert "85%" in ins["product"]["html"]

    # Skenario tren turun & seluruh pesanan 100% selesai
    rt_down = {
        "points": [
            {"period": "2026-10", "value": 50_000_000.0},
            {"period": "2026-11", "value": 30_000_000.0},
        ],
        "total": 80_000_000.0,
        "change_pct": -10.0,
    }
    ss_done = [{"status": "finished", "label": "Selesai", "value": 10, "pct": 100.0}]
    ins2 = compute_dashboard2_insights(
        rt=rt_down,
        a7=a7,
        ss=ss_done,
        pp=pp[:1],
        pipe={"dalam_produksi": 0, "confirmed": 0, "draft": 0},
    )
    assert ins2["trend"]["tone"] == "warn"
    assert "Perlu Perhatian" == ins2["trend"]["tag"]
    assert ins2["status"]["tone"] == "ok"
    assert "100%" in ins2["status"]["html"]


def test_filter_ui_helpers():
    css = get_dashboard2_filter_css()
    assert ".st-key-d2_filter_card" in css

    hdr = build_filter_header_html(total_orders=16, total_qty=683, active_filter_count=2, use_mock=True)
    assert "2 filter aktif" in hdr
    assert "16 pesanan" in hdr
    assert "683 pcs" in hdr
    assert "Mode Data Contoh (Mock)" in hdr

    opts = ["Kaos", "Polo", "Hoodie", "Topi"]
    assert summarize_filter_selection([], opts, empty_means_all=True, all_label="Semua Produk") == "Semua Produk"
    assert summarize_filter_selection(["Kaos"], opts) == "Kaos"
    assert summarize_filter_selection(["Kaos", "Polo"], opts) == "Kaos +1"
    assert summarize_filter_selection(opts, opts, all_label="Semua") == "Semua (4)"


def test_build_dashboard2_html_single_month_and_special_chars():
    df = pd.DataFrame([
        {
            "order_id": 1,
            "order_code": "INV-1",
            "order_date": pd.Timestamp("2026-11-10"),
            "status": "production",
            "produk": "Kaos Custom & Sablon",
            "teknik": "Sablon DTF",
            "material": "Cotton Combed 30s",
            "is_grosir_applied": False,
            "quantity": 20,
            "line_total": 1_500_000.0,
        }
    ])
    d = calc.apply_filters(df)
    cmp = calc.kpi_comparison(df, "2026-11-01", "2026-11-30")
    html_out = build_dashboard2_html(
        cmp=cmp,
        pipe=calc.pipeline_kpi(d),
        rt=calc.recent_trend(d, months=6),
        a7=calc.daily_activity(d, days=7, end="2026-11-30"),
        ss=calc.status_summary(d),
        pp=calc.product_popularity(d, "orders"),
    )
    assert "Kaos Custom &amp; Sablon" in html_out
    assert "November 2026" in html_out


def test_build_dashboard2_html_empty_state_does_not_crash():
    raw = generate_mock_order_items(n_orders=20, seed=1)
    d = calc.apply_filters(raw, start="2100-01-01", end="2100-01-31")
    html_out = build_dashboard2_html(
        cmp=calc.kpi_comparison(raw, "2100-01-01", "2100-01-31"),
        pipe=calc.pipeline_kpi(d),
        rt=calc.recent_trend(d, months=6),
        a7=calc.daily_activity(d, days=7),
        ss=calc.status_summary(d),
        pp=calc.product_popularity(d, "orders"),
    )
    assert "Kategori Terlaris: -" in html_out


def test_iframe_query_param_detection_and_csv_parsing():
    assert not is_iframe_query({})
    assert is_iframe_query({"view": "2"})
    assert is_iframe_query({"dashboard": "2"})
    assert is_iframe_query({"tab": "dashboard2"})
    assert is_iframe_query({"iframe": "1"})
    assert is_iframe_query({"mode": "iframe"})
    assert parse_csv_query({"status": "production, finished , draft"}, "status") == [
        "production",
        "finished",
        "draft",
    ]
    assert parse_csv_query({}, "produk") == []
