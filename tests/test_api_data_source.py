"""Unit Test Integrasi Data Wrangling dari HTTP API Backend Express OMS (`core/data_source.py`).

Tujuan Pengujian (Data Scientist):
    Memvalidasi proses denormalisasi JSON bersarang (`GET /api/orders`) menjadi DataFrame analitik,
    termasuk akurasi konversi timezone UTC -> WIB (agar tanggal awal bulan tidak mundur H-1),
    ekstraksi metode sablon/bordir kustom, normalisasi status, dan penanganan error koneksi API.
"""
from unittest.mock import MagicMock

import pandas as pd
import pytest
import requests

from core import calculations as calc
from core import data_source as ds
from dashboard.dashboard1_ui import build_dashboard1_html
from dashboard.dashboard2_ui import build_dashboard2_html


def _sample_express_orders_payload():
    """Contoh payload asli dari GET /api/orders (buildOrderViewModel di Express.js)."""
    return [
        {
            "dbId": 101,
            "id": "QAOS-202610-001",
            "date": "01 Okt 2026",
            # Postgres DATE '2026-10-01' pada server WIB (UTC+7) diserialisasi Node.js ke UTC ISO:
            "rawOrderDate": "2026-09-30T17:00:00.000Z",
            "customer": "BEM Universitas",
            "status": "Selesai",
            "quantity": 24,
            "subtotal": 1320000,
            "discount": 0,
            "total": 1320000,
            "items": [
                {
                    "id": 1,
                    "order_id": 101,
                    "product_name": "Kaos",
                    "material": "Cotton Combed 30s",
                    "size_code": "M",
                    "quantity": 12,
                    "total_qty": 12,
                    "price_tier": "GROSIR",
                    "unit_price": "55000.00",
                    "line_total": "660000.00",
                    "custom_method": "Sablon DTF",
                    "custom_print_notes": None,
                },
                {
                    "id": 2,
                    "order_id": 101,
                    "product_name": "Kaos",
                    "material": "Cotton Combed 30s",
                    "size_code": "L",
                    "quantity": 12,
                    "total_qty": 12,
                    "price_tier": "GROSIR",
                    "unit_price": "55000.00",
                    "line_total": "660000.00",
                    "custom_method": "Sablon DTF",
                    "custom_print_notes": None,
                },
            ],
        },
        {
            "dbId": 102,
            "id": "QAOS-202611-002",
            "date": "15 Nov 2026",
            "rawOrderDate": "2026-11-15",
            "customer": "PT Maju Jaya",
            "status": "Siap Dikirim",
            "quantity": 10,
            "subtotal": 1150000,
            "discount": 50000,
            "total": 1100000,
            "items": [
                {
                    "id": 3,
                    "order_id": 102,
                    "product_name": "Kaos Polo",
                    "material": "Lacoste Cotton Pique",
                    "size_code": "XL",
                    "quantity": 10,
                    "total_qty": 10,
                    "price_tier": "SATUAN",
                    "unit_price": "115000.00",
                    "line_total": "1150000.00",
                    "custom_method": "Sablon DTF",
                    "custom_print_notes": "Metode: Sablon UV | Posisi Kustom: Dada Kanan",
                }
            ],
        },
        {
            "dbId": 103,
            "id": "QAOS-202612-003",
            "date": "05 Des 2026",
            "rawOrderDate": None,
            "customer": "Komunitas Lari",
            "status": "Quotation",
            "quantity": 5,
            "subtotal": 400000,
            "total": 400000,
            "items": [],
        },
    ]


def test_normalize_express_orders_payload_and_dashboards():
    df = ds.normalize_api_payload(_sample_express_orders_payload())
    assert list(df.columns) == ds.COLUMNS
    assert len(df) == 4  # 2 ukuran di order 101 + 1 item di order 102 + 1 fallback di order 103

    # Timezone WIB tidak boleh mundur ke 30 September
    ord_101 = df[df["order_id"] == 101]
    assert (ord_101["order_date"] == pd.Timestamp("2026-10-01")).all()
    assert ord_101["is_grosir_applied"].all()
    assert ord_101["status"].iloc[0] == "finished"

    # Metode kustom dari custom_print_notes & status 'Siap Dikirim' -> 'confirmed'
    ord_102 = df[df["order_id"] == 102].iloc[0]
    assert ord_102["teknik"] == "Sablon UV"
    assert not ord_102["is_grosir_applied"]
    assert ord_102["status"] == "confirmed"

    # Fallback tanggal bahasa Indonesia ('05 Des 2026') & status 'Quotation' -> 'draft'
    ord_103 = df[df["order_id"] == 103].iloc[0]
    assert ord_103["order_date"] == pd.Timestamp("2026-12-05")
    assert ord_103["status"] == "draft"
    assert ord_103["line_total"] == 400_000.0

    # KPI tidak boleh double-count order multi-size
    cleaned = calc.apply_filters(df)
    k = calc.kpi(cleaned)
    assert k["total_pesanan"] == 3
    assert k["total_quantity"] == 39
    assert k["total_revenue"] == 2_870_000.0

    pipe = calc.pipeline_kpi(cleaned)
    assert pipe["confirmed"] == 1
    assert pipe["draft"] == 1

    # Pastikan kedua UI dashboard merender data dari API tanpa error
    dmin, dmax = cleaned["order_date"].min().date(), cleaned["order_date"].max().date()
    cmp = calc.kpi_comparison(cleaned, dmin, dmax)
    h1 = build_dashboard1_html(
        cmp=cmp,
        trend=calc.sales_trend(cleaned),
        yearly=calc.orders_per_year(cleaned),
        prod_qty=calc.share_by(cleaned, "produk", "quantity"),
        treemap_rows=calc.treemap(cleaned),
        teknik_orders=calc.share_by(cleaned, "teknik", "orders"),
    )
    h2 = build_dashboard2_html(
        cmp=cmp,
        pipe=pipe,
        rt=calc.recent_trend(cleaned, months=6),
        a7=calc.daily_activity(cleaned, days=7, end=dmax),
        ss=calc.status_summary(cleaned),
        pp=calc.product_popularity(cleaned, "orders"),
    )
    assert "Kaos Polo" in h1
    assert "Sablon UV" in h1
    assert "Siap Dikirim" in h2


def test_normalize_empty_api_payload_is_clean_compatible():
    df = ds.normalize_api_payload([])
    assert df.empty
    assert list(df.columns) == ds.COLUMNS
    cleaned = calc.clean(df)
    assert cleaned.empty


def test_build_orders_and_login_urls():
    assert ds._build_orders_url("http://localhost:5000") == "http://localhost:5000/api/orders"
    assert ds._build_orders_url("http://localhost:5000/") == "http://localhost:5000/api/orders"
    assert ds._build_orders_url("http://localhost:5000/api") == "http://localhost:5000/api/orders"
    assert ds._build_orders_url("http://localhost:5000/api/orders") == "http://localhost:5000/api/orders"
    assert ds._build_login_url("http://localhost:5000/api/orders") == "http://localhost:5000/api/auth/login"


def test_get_order_items_via_api_and_date_filter(monkeypatch):
    monkeypatch.setenv("DATA_SOURCE", "api")
    monkeypatch.setenv("USE_MOCK", "false")
    monkeypatch.setenv("EXPRESS_URL", "http://localhost:5000")
    monkeypatch.setenv("DS_SERVICE_API_KEY", "")
    monkeypatch.setenv("EXPRESS_API_KEY", "")
    monkeypatch.setenv("EXPRESS_TOKEN", "jwt-test-token")

    captured = {}

    def fake_get(url, params=None, headers=None, timeout=15):
        captured["url"] = url
        captured["headers"] = headers
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status.return_value = None
        resp.json.return_value = _sample_express_orders_payload()
        return resp

    monkeypatch.setattr(ds.requests, "get", fake_get)

    nov_df = ds.get_order_items(start="2026-11-01", end="2026-11-30")
    assert captured["url"] == "http://localhost:5000/api/orders"
    assert captured["headers"] == {"Authorization": "Bearer jwt-test-token"}
    assert len(nov_df) == 1
    assert nov_df["order_code"].iloc[0] == "QAOS-202611-002"


def test_load_from_api_with_x_api_key_skips_login(monkeypatch):
    monkeypatch.setattr(ds, "_CACHED_LOGIN_TOKEN", "")
    monkeypatch.setenv("DATA_SOURCE", "api")
    monkeypatch.setenv("USE_MOCK", "false")
    monkeypatch.setenv("EXPRESS_URL", "https://smartorder-backend-neon.vercel.app")
    monkeypatch.setenv("DS_SERVICE_API_KEY", "qaos_ds_test_key")
    monkeypatch.setenv("EXPRESS_API_KEY", "")
    monkeypatch.setenv("EXPRESS_TOKEN", "")
    monkeypatch.setenv("EXPRESS_EMAIL", "admin@qaoskreasi.id")
    monkeypatch.setenv("EXPRESS_PASSWORD", "QaosAdmin#2026")

    def fail_if_login_called(*args, **kwargs):
        raise AssertionError("Endpoint login tidak boleh dipanggil saat DS_SERVICE_API_KEY sukses (200)")

    captured = {}

    def fake_get(url, params=None, headers=None, timeout=15):
        captured["url"] = url
        captured["headers"] = headers
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status.return_value = None
        resp.json.return_value = _sample_express_orders_payload()
        return resp

    monkeypatch.setattr(ds.requests, "post", fail_if_login_called)
    monkeypatch.setattr(ds.requests, "get", fake_get)

    df = ds.get_order_items()
    assert captured["url"] == "https://smartorder-backend-neon.vercel.app/api/orders"
    assert captured["headers"] == {"x-api-key": "qaos_ds_test_key"}
    assert len(df) == 4


def test_load_from_api_auto_login_and_connection_error(monkeypatch):
    monkeypatch.setattr(ds, "_CACHED_LOGIN_TOKEN", "")
    monkeypatch.setenv("EXPRESS_URL", "http://localhost:5000")
    monkeypatch.setenv("DS_SERVICE_API_KEY", "")
    monkeypatch.setenv("EXPRESS_API_KEY", "")
    monkeypatch.setenv("EXPRESS_TOKEN", "")
    monkeypatch.setenv("EXPRESS_EMAIL", "admin@qaoskreasi.id")
    monkeypatch.setenv("EXPRESS_PASSWORD", "QaosAdmin#2026")

    def fake_post(url, json=None, timeout=15):
        assert url == "http://localhost:5000/api/auth/login"
        assert json["identifier"] == "admin@qaoskreasi.id"
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = {"token": "auto-jwt-123"}
        return resp

    def fake_get(url, params=None, headers=None, timeout=15):
        assert headers == {"Authorization": "Bearer auto-jwt-123"}
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status.return_value = None
        resp.json.return_value = []
        return resp

    monkeypatch.setattr(ds.requests, "post", fake_post)
    monkeypatch.setattr(ds.requests, "get", fake_get)

    df = ds.load_from_api()
    assert df.empty

    # Uji pesan error ramah pengguna saat server Express belum dinyalakan
    def broken_get(*args, **kwargs):
        raise requests.ConnectionError("Connection refused")

    monkeypatch.setattr(ds.requests, "get", broken_get)
    with pytest.raises(requests.ConnectionError, match="Tidak dapat terhubung ke API backend Express"):
        ds.load_from_api()


def test_reload_dotenv_overwrites_stale_empty_env_vars(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("EXPRESS_EMAIL=\nEXPRESS_PASSWORD=\n", encoding="utf-8")
    monkeypatch.setenv("EXPRESS_EMAIL", "")
    monkeypatch.setenv("EXPRESS_PASSWORD", "")

    ds.reload_dotenv(env_file, override=False)
    assert ds.os.getenv("EXPRESS_EMAIL") == ""

    # Saat pengguna mengisi .env dan menyimpan ulang, nilai kosong lama di os.environ wajib tergantikan
    env_file.write_text(
        "EXPRESS_EMAIL=admin@qaoskreasi.id\nEXPRESS_PASSWORD=QaosAdmin#2026\n",
        encoding="utf-8",
    )
    ds.reload_dotenv(env_file, override=True)
    assert ds.os.getenv("EXPRESS_EMAIL") == "admin@qaoskreasi.id"
    assert ds.os.getenv("EXPRESS_PASSWORD") == "QaosAdmin#2026"
