"""Satu-satunya pintu masuk data. Streamlit & FastAPI cukup panggil get_order_items()."""
import os
import pandas as pd
import requests

from .mock import generate_mock_order_items

USE_MOCK = os.getenv("USE_MOCK", "true").lower() == "true"
EXPRESS_URL = os.getenv("EXPRESS_URL", "http://localhost:3000")
EXPRESS_TOKEN = os.getenv("EXPRESS_TOKEN", "")

COLUMNS = ["order_id", "order_code", "order_date", "status", "produk", "teknik",
           "material", "is_grosir_applied", "quantity", "line_total"]


def get_order_items(start=None, end=None) -> pd.DataFrame:
    if USE_MOCK:
        df = generate_mock_order_items()
    else:
        params = {k: v for k, v in {"start": start, "end": end}.items() if v}
        headers = {"Authorization": f"Bearer {EXPRESS_TOKEN}"} if EXPRESS_TOKEN else {}
        r = requests.get(f"{EXPRESS_URL}/reports/order-items",
                         params=params, headers=headers, timeout=15)
        r.raise_for_status()
        df = pd.DataFrame(r.json(), columns=COLUMNS)
        # Postgres numeric biasanya datang sebagai string -> paksa ke angka
        df["line_total"] = pd.to_numeric(df["line_total"], errors="coerce")
        df["order_date"] = pd.to_datetime(df["order_date"])
    return df