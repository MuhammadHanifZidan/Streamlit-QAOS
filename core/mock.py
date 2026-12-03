"""Mock data: bentuk kolomnya SAMA PERSIS dengan hasil endpoint /reports/order-items.

Kolom: order_id, order_code, order_date, status, produk, teknik, material,
       is_grosir_applied, quantity, line_total
(Tidak ada HPP/profit: UMKM tidak menyediakan data biaya, jadi metrik utama = revenue.)
"""
import numpy as np
import pandas as pd

# --- Asumsi: sesuaikan dengan isi DB asli ------------------------------------
PRODUK = {            # nama: (harga dasar per pcs, bobot laris)
    "Kaos":      (85_000, 0.30),
    "Poloshirt": (110_000, 0.20),
    "Jaket":     (210_000, 0.15),
    "Kemeja":    (150_000, 0.12),
    "Hoodie":    (190_000, 0.10),
    "Topi":      (60_000, 0.08),
    "Tote Bag":  (55_000, 0.05),
}
TEKNIK = {            # nama: (tambahan harga per pcs, bobot)
    "Bordir Komputer":  (25_000, 0.40),
    "Sablon DTF":       (15_000, 0.30),
    "Sablon Plastisol": (12_000, 0.20),
    "Sablon Rubber":    (10_000, 0.10),
}
MATERIAL = ["Cotton Combed 30s", "Cotton Combed 24s", "Drill", "Fleece", "Polyester", "Canvas"]
STATUS = {"draft": 0.03, "confirmed": 0.07, "production": 0.10,
          "finished": 0.70, "cancelled": 0.10}   # <- ganti dgn status asli
GROSIR_MIN_QTY = 12
GROSIR_DISCOUNT = 0.92
START = "2020-01-01"
END = "2026-12-03"
# -----------------------------------------------------------------------------


def _pick(rng, weights: dict):
    keys = list(weights)
    p = np.array([weights[k] for k in keys], dtype=float)
    return keys[rng.choice(len(keys), p=p / p.sum())]


def generate_mock_order_items(n_orders: int = 2500, seed: int = 42,
                              edge_cases: bool = True) -> pd.DataFrame:
    rng = np.random.default_rng(seed)

    # Tanggal order: tren naik tiap tahun + musiman
    days = pd.date_range(START, END, freq="D")
    t = np.linspace(0, 1, len(days))
    season = 1 + 0.35 * np.sin((days.month.values - 3) / 12 * 2 * np.pi)
    w = (0.4 + 1.6 * t) * season
    order_dates = np.sort(rng.choice(days.values, size=n_orders, p=w / w.sum()))

    p_weights = {k: v[1] for k, v in PRODUK.items()}
    t_weights = {k: v[1] for k, v in TEKNIK.items()}

    rows = []
    for i, od in enumerate(order_dates):
        order_id = i + 1
        ts = pd.Timestamp(od).normalize()
        status = _pick(rng, STATUS)
        n_items = int(rng.choice([1, 2, 3], p=[0.7, 0.22, 0.08]))
        for _ in range(n_items):
            produk = _pick(rng, p_weights)
            teknik = _pick(rng, t_weights)
            qty = int(np.clip(rng.lognormal(mean=2.4, sigma=0.9), 1, 500))
            grosir = qty >= GROSIR_MIN_QTY
            unit_price = (PRODUK[produk][0] + TEKNIK[teknik][0]) * (GROSIR_DISCOUNT if grosir else 1.0)
            rows.append({
                "order_id": order_id,
                "order_code": f"ORD-{ts:%y%m}-{order_id:05d}",
                "order_date": ts,
                "status": status,
                "produk": produk,
                "teknik": teknik,
                "material": str(rng.choice(MATERIAL)),
                "is_grosir_applied": grosir,
                "quantity": qty,
                "line_total": round(unit_price * qty, 2),
            })

    df = pd.DataFrame(rows)

    if edge_cases:
        # 1) produk/teknik/material NULL (LEFT JOIN tidak ketemu)
        idx = rng.choice(df.index, size=max(5, len(df) // 100), replace=False)
        third = len(idx) // 3
        df.loc[idx[:third], "teknik"] = None
        df.loc[idx[third:2 * third], "produk"] = None
        df.loc[idx[2 * third:], "material"] = None
        # 2) satu bulan kosong total (cek line chart tidak putus/error)
        gap = (df["order_date"] >= "2022-08-01") & (df["order_date"] < "2022-09-01")
        df = df[~gap]
        # 3) satu order raksasa di 2026 (cek skala chart)
        big = {
            "order_id": int(df["order_id"].max()) + 1, "order_code": "ORD-BIG-99999",
            "order_date": pd.Timestamp("2026-06-15"), "status": "finished",
            "produk": "Kaos", "teknik": "Bordir Komputer", "material": "Drill",
            "is_grosir_applied": True, "quantity": 5000, "line_total": 450_000_000.0,
        }
        df = pd.concat([df, pd.DataFrame([big])], ignore_index=True)

    df["order_id"] = df["order_id"].astype(int)
    df["order_date"] = pd.to_datetime(df["order_date"])
    df["quantity"] = df["quantity"].astype(int)
    df["line_total"] = df["line_total"].astype(float)
    df["is_grosir_applied"] = df["is_grosir_applied"].astype(bool)
    return df.sort_values(["order_date", "order_id"]).reset_index(drop=True)


if __name__ == "__main__":
    d = generate_mock_order_items()
    print(d.head(), "\n", d.dtypes, "\n", len(d), "baris,", d["order_id"].nunique(), "order")