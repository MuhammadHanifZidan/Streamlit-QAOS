"""Layer Visualisasi & Automated Business Insight — Dashboard 1 (Analisis Strategis & Historis UMKM).

Pembagian Peran di File Ini (Data Scientist vs Gen AI UI Redesign):
    1. Kontribusi & Keputusan Data Scientist:
       - Menentukan struktur informasi & jenis visualisasi yang menjawab pertanyaan bisnis strategis UMKM:
         * 4 KPI Utama + Delta Periode Sebelumnya (mengukur skala bisnis & AOV).
         * Spline Area Chart Tren Bulanan + Garis Rata-rata (mendeteksi musiman/seasonality & puncak omzet).
         * Bar Chart Volume Pesanan Mode Ganda Bulanan | Tahunan (otomatis menampilkan pesanan bulanan
           saat data masih mencakup 1 tahun, dan beralih ke evaluasi tahunan / YoY saat > 1 tahun).
         * Donut Chart Produk Terlaris berdasarkan Quantity/Pcs (mengukur serapan beban produksi fisik).
         * Treemap 2-Level Produk -> Material berdasarkan Revenue (menemukan kombinasi bahan baku 'cash cow').
         * Donut Chart Jenis Teknik berdasarkan Jumlah Pesanan (melihat beban antrean mesin Sablon vs Bordir).
       - Menyusun logika `compute_dashboard1_insights()`: sistem Rule-Based Data Storytelling yang
         menghasilkan kesimpulan & rekomendasi stok/kapasitas mesin secara otomatis murni berdasarkan
         angka aktual data (tanpa klaim spekulatif di luar data).
    2. Redesign Template Streamlit (HTML / CSS / SVG dengan Bantuan Gen AI):
       - Karena tampilan chart & kartu bawaan Streamlit terbatas dan kurang menyatu dengan desain Web OMS,
         kode perakitan markup HTML, styling CSS, serta penggambaran vektor SVG di bawah ini dibuat
         dengan bantuan Generative AI untuk me-redesign tampilan Streamlit berdasarkan output data
         matang dari `core/calculations.py`.
"""
from __future__ import annotations

import hashlib
import html
import math
from datetime import date, datetime, timedelta, timezone

import pandas as pd

from dashboard.dashboard2_ui import (
    BULAN_PENUH,
    BULAN_SINGKAT,
    fmt_angka,
    fmt_pct,
    fmt_product_pct,
    fmt_rupiah_inline,
    fmt_rupiah_kpi,
)

# Palet kategori selaras penuh dengan 4 Pilar Warna Tema KPI Dashboard & SmartOrder OMS
# (1. Deep Indigo #312E81, 2. Sky Cyan #0EA5E9, 3. Emerald #10B981, 4. Amethyst Violet #8B5CF6,
#  5. Golden Amber #F59E0B, 6. Orchid Rose #EC4899) — menjaga harmoni visual seluruh halaman
# sekaligus mempertahankan jarak perseptual tinggi (CIELAB Delta-E >= 44,5 antar pasangan aktif).
# Format PRODUCT_FAMILIES: (warna_donut, warna_treemap_gelap, warna_treemap_terang)
PRODUCT_FAMILIES = [
    ("#312E81", "#2D2A7A", "#4338CA"),  # 1. Brand Deep Indigo (Primary Theme)
    ("#0EA5E9", "#0284C7", "#0EA5E9"),  # 2. Brand Sky Cyan (Secondary Theme / KPI Revenue)
    ("#10B981", "#059669", "#10B981"),  # 3. Theme Emerald Green (KPI Quantity / Success)
    ("#8B5CF6", "#6D28D9", "#8B5CF6"),  # 4. Theme Amethyst Violet (KPI AOV / Purple)
    ("#F59E0B", "#D97706", "#F59E0B"),  # 5. Theme Warm Amber (Aksen hangat sekunder)
    ("#EC4899", "#DB2777", "#EC4899"),  # 6. Theme Orchid Rose (Aksen rose)
    ("#2563EB", "#1D4ED8", "#3B82F6"),  # 7. Theme Royal Blue (Cadangan #7)
    ("#14B8A6", "#0D9488", "#14B8A6"),  # 8. Theme Mint Teal (Cadangan #8)
]

CATEGORY_PALETTE = [fam[0] for fam in PRODUCT_FAMILIES] + ["#64748B"]
TREEMAP_FAMILIES = [(fam[1], fam[2], "#EEF2FF") for fam in PRODUCT_FAMILIES]

# Palet Donut Chart "Jenis Teknik": 100% memakai token warna tema Dashboard & OMS,
# diawali urutan aksen sekunder (Cerulean Sky -> Deep Indigo -> Mint Teal -> Violet -> Amber -> Rose,
# CIELAB Delta-E >= 43,5) agar serasi tema sekaligus tidak tertukar dengan warna Produk di kiri.
TEKNIK_PALETTE = [
    "#0284C7",  # 1. Brand Cerulean Sky
    "#312E81",  # 2. Brand Deep Indigo
    "#14B8A6",  # 3. Theme Mint Teal
    "#8B5CF6",  # 4. Theme Amethyst Violet
    "#F59E0B",  # 5. Theme Warm Amber
    "#EC4899",  # 6. Theme Orchid Rose
    "#2563EB",  # 7. Theme Royal Blue
    "#10B981",  # 8. Theme Emerald
]

OTHER_SLICE_COLOR = "#64748B"    # Slate netral khusus gabungan 'Lainnya'
UNKNOWN_SLICE_COLOR = "#CBD5E1"  # Abu-abu netral khusus data kosong 'Tidak diketahui'


# ---------- Fungsi Helper Formatting & Geometri Visual (pendukung rendering chart SVG) ----------
def _period_short_label(period: str, include_year: bool = False) -> str:
    """Ubah kode periode 'YYYY-MM' menjadi label sumbu-X singkat (mis. 'Okt' atau \"Okt '26\")."""
    y, m = period.split("-")
    b = BULAN_SINGKAT[int(m) - 1]
    return f"{b} '{y[2:]}" if include_year else b


def _period_full_label(period: str) -> str:
    y, m = period.split("-")
    return f"{BULAN_PENUH[int(m) - 1]} {y}"


def _period_range_text(periods: list[str]) -> str:
    if not periods:
        return "-"
    if periods[0] == periods[-1]:
        return _period_full_label(periods[0])
    y1, m1 = periods[0].split("-")
    y2, m2 = periods[-1].split("-")
    if y1 == y2:
        return f"{BULAN_PENUH[int(m1) - 1]} — {BULAN_PENUH[int(m2) - 1]} {y2}"
    return f"{BULAN_PENUH[int(m1) - 1]} {y1} — {BULAN_PENUH[int(m2) - 1]} {y2}"


def _nice_step_4(max_val: float) -> float:
    """Hitung jarak interval sumbu-Y yang bulat (4 tingkat grid) agar skala grafik mudah dibaca."""
    if max_val <= 0:
        return 5.0
    raw = (max_val * 1.08) / 4.0
    mag = 10 ** math.floor(math.log10(raw))
    norm = raw / mag
    for cand in (1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 7.5, 8.0, 10.0):
        if cand >= norm - 1e-9:
            return cand * mag
    return 10.0 * mag


def _fmt_y_juta(val: float) -> str:
    if val == 0:
        return "0"
    if abs(val - round(val)) < 1e-6:
        return f"{int(round(val))} jt"
    return f"{val:.1f}".replace(".", ",") + " jt"


def _svg_text_width(text: str, font_size: float) -> float:
    """Estimasi lebar render teks proporsional (Plus Jakarta Sans 700) dalam koordinat SVG
    agar padding kiri & kanan pill/badge benar-benar simetris."""
    em = 0.0
    for ch in text:
        if ch in " .,:;'!|ilI":
            em += 0.285
        elif ch in "jtrf-/()1":
            em += 0.396
        elif ch in "mwMW%★":
            em += 0.85
        elif ch.isupper() or ch == "+":
            em += 0.67
        else:
            em += 0.568
    return em * font_size


def _monotone_bezier_path(pts: list[tuple[float, float]]) -> str:
    """Helper geometri SVG (dibuat dengan bantuan Gen AI): membentuk kurva garis halus (monotone cubic
    spline) antar-titik data bulanan tanpa pernah melengkung menembus nilai negatif di bawah sumbu 0."""
    n = len(pts)
    if n == 0:
        return ""
    if n == 1:
        return f"M {pts[0][0]:.2f},{pts[0][1]:.2f}"
    if n == 2:
        return f"M {pts[0][0]:.2f},{pts[0][1]:.2f} L {pts[1][0]:.2f},{pts[1][1]:.2f}"

    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    deltas = [
        (ys[k + 1] - ys[k]) / (xs[k + 1] - xs[k]) if xs[k + 1] != xs[k] else 0.0
        for k in range(n - 1)
    ]

    ms = [0.0] * n
    ms[0], ms[-1] = deltas[0], deltas[-1]
    for k in range(1, n - 1):
        ms[k] = 0.5 * (deltas[k - 1] + deltas[k]) if deltas[k - 1] * deltas[k] > 0 else 0.0

    for k in range(n - 1):
        d = deltas[k]
        if d == 0:
            ms[k] = 0.0
            ms[k + 1] = 0.0
        else:
            alpha, beta = ms[k] / d, ms[k + 1] / d
            h = math.hypot(alpha, beta)
            if h > 3.0:
                tau = 3.0 / h
                ms[k] = tau * alpha * d
                ms[k + 1] = tau * beta * d

    cmds = [f"M {xs[0]:.2f},{ys[0]:.2f}"]
    for k in range(n - 1):
        dx = xs[k + 1] - xs[k]
        cp1x, cp1y = xs[k] + dx / 3.0, ys[k] + ms[k] * dx / 3.0
        cp2x, cp2y = xs[k + 1] - dx / 3.0, ys[k + 1] - ms[k + 1] * dx / 3.0
        cmds.append(f"C {cp1x:.2f},{cp1y:.2f} {cp2x:.2f},{cp2y:.2f} {xs[k + 1]:.2f},{ys[k + 1]:.2f}")
    return " ".join(cmds)


def _binary_treemap(items: list[tuple[int, float]], x: float, y: float, w: float, h: float) -> list[tuple[int, float, float, float, float]]:
    """Helper layout Treemap (dibuat dengan bantuan Gen AI): membagi kanvas persegi panjang secara
    rekursif seimbang sesuai proporsi nilai revenue agar kotak Treemap tidak terlalu gepeng."""
    if not items:
        return []
    if len(items) == 1 or w <= 0 or h <= 0:
        return [(items[0][0], x, y, max(0.0, w), max(0.0, h))]

    total = sum(v for _, v in items)
    if total <= 0:
        return [(items[0][0], x, y, max(0.0, w), max(0.0, h))]

    # Cari titik potong mendekati 50% total bobot agar rasio kotak proporsional (tidak gepeng)
    acc = 0.0
    split_idx = 1
    best_diff = float("inf")
    for i in range(1, len(items)):
        acc += items[i - 1][1]
        diff = abs(acc - total * 0.5)
        if diff < best_diff:
            best_diff = diff
            split_idx = i

    left_items = items[:split_idx]
    right_items = items[split_idx:]
    left_sum = sum(v for _, v in left_items)
    ratio = max(0.05, min(0.95, left_sum / total))

    if w >= h:
        w1 = w * ratio
        return _binary_treemap(left_items, x, y, w1, h) + _binary_treemap(right_items, x + w1, y, w - w1, h)
    h1 = h * ratio
    return _binary_treemap(left_items, x, y, w, h1) + _binary_treemap(right_items, x, y + h1, w, h - h1)


# ---------- Logika Data Storytelling & Rekomendasi Bisnis Otomatis (Karya Data Scientist) ----------
def compute_dashboard1_insights(
    trend: list[dict],
    yearly: list[dict],
    prod_qty: list[dict],
    treemap_rows: list[dict],
    teknik_orders: list[dict],
    current_year: int | None = None,
    monthly_orders: list[dict] | None = None,
) -> dict[str, dict[str, str]]:
    """Hasilkan narasi temuan & rekomendasi bisnis berbasis aturan statistik (Rule-Based Storytelling).

    Keputusan Data Scientist:
    - Pemilik/admin UMKM sering kali tidak punya waktu menginterpretasi grafik mentah. Fungsi ini
      menerjemahkan angka agregasi menjadi insight yang langsung bisa ditindaklanjuti (actionable):
      1. Tren Bulanan: Menyorot bulan puncak omzet, rata-rata bulanan, perubahan MoM (+/-5% sebagai
         ambang tren naik/turun signifikan), serta jumlah bulan kosong tanpa transaksi.
      2. Pesanan Tahunan: Membedakan tahun penuh vs tahun berjalan (`is_ongoing`) agar penurunan angka
         di tahun yang belum selesai tidak salah disimpulkan sebagai penurunan performa YoY!
      3. Produk (Qty): Menghitung konsentrasi beban produksi pada Top-1 & Top-2 produk (prinsip Pareto).
      4. Treemap (Produk -> Bahan): Mengidentifikasi paket produk-bahan penyumbang revenue tertinggi
         dan bahan baku lintas-produk terpenting agar UMKM memprioritaskan stok kain tersebut.
      5. Teknik Pengerjaan: Memberi peringatan kapasitas mesin/operator (`tone='warn'`) bila satu metode
         pengerjaan memonopoli >= 65% dari seluruh antrean pesanan.
    """
    if current_year is None:
        current_year = int(pd.Timestamp.today().year)

    # 1. Tren Penjualan Bulanan (seluruh periode)
    t_vals = [float(x["value"]) for x in trend]
    t_total = sum(t_vals)
    if not trend or t_total <= 0:
        trend_ins = {
            "tone": "neutral",
            "tag": "Info Tren",
            "html": "Belum ada revenue tercatat pada rentang filter saat ini.",
        }
    elif len(trend) == 1:
        m_lbl = html.escape(_period_full_label(trend[0]["period"]))
        rp_lbl = html.escape(fmt_rupiah_inline(t_vals[0]))
        trend_ins = {
            "tone": "info",
            "tag": "Satu Bulan",
            "html": f"Revenue pada <b>{m_lbl}</b> tercatat <b>{rp_lbl}</b>. Perluas periode untuk membandingkan tren antarbulan.",
        }
    else:
        avg_m = t_total / len(t_vals)
        pk_i = max(range(len(t_vals)), key=lambda i: t_vals[i])
        pk_lbl = html.escape(_period_full_label(trend[pk_i]["period"]))
        pk_rp = html.escape(fmt_rupiah_inline(t_vals[pk_i]))
        pk_share = t_vals[pk_i] / t_total * 100.0
        avg_rp = html.escape(fmt_rupiah_inline(avg_m))
        empty_m = sum(1 for v in t_vals if v <= 0)
        last_v, prev_v = t_vals[-1], t_vals[-2]
        last_lbl = html.escape(_period_short_label(trend[-1]["period"], include_year=True))

        if prev_v > 0:
            mom = (last_v - prev_v) / prev_v * 100.0
            mom_s = fmt_pct(mom, with_plus=True)
            tone = "ok" if mom >= 5 else ("warn" if mom <= -5 else "info")
            tag = "Tren Naik" if mom >= 5 else ("Perlu Dorongan" if mom <= -5 else "Tren Stabil")
            tail = f"Bulan terakhir (<b>{last_lbl}</b>) bergerak <b>{mom_s}</b> vs bulan sebelumnya."
        else:
            tone, tag = "info", "Sorotan Revenue"
            tail = f"Rata-rata revenue bulanan berada di <b>{avg_rp}/bln</b>."

        gap_note = f" Terdapat <b>{empty_m} bulan</b> tanpa transaksi." if empty_m > 0 else ""
        trend_ins = {
            "tone": tone,
            "tag": tag,
            "html": (
                f"Omzet tertinggi di <b>{pk_lbl}</b> (<b>{pk_rp}</b> · {pk_share:.0f}% total; rata-rata {avg_rp}/bln). "
                f"{tail}{gap_note}"
            ),
        }

    # 2. Total Pesanan per Tahun
    y_vals = [int(x["value"]) for x in yearly]
    y_tot = sum(y_vals)
    if not yearly or y_tot <= 0:
        year_ins = {
            "tone": "neutral",
            "tag": "Info Tahunan",
            "html": "Belum ada data pesanan tahunan pada filter ini.",
        }
    elif len(yearly) == 1:
        yr = html.escape(str(yearly[0]["period"]))
        ongoing = " (tahun berjalan belum penuh)" if yr == str(current_year) else ""
        year_ins = {
            "tone": "info",
            "tag": "Volume Tahunan",
            "html": f"Tercatat <b>{fmt_angka(y_vals[0])} pesanan</b> sepanjang tahun <b>{yr}</b>{ongoing}.",
        }
    else:
        best_yi = max(range(len(y_vals)), key=lambda i: y_vals[i])
        best_yr = html.escape(str(yearly[best_yi]["period"]))
        best_yv = fmt_angka(y_vals[best_yi])
        last_yr = str(yearly[-1]["period"])
        is_ongoing = last_yr == str(current_year)
        prev_yv, last_yv = y_vals[-2], y_vals[-1]

        if is_ongoing:
            tone = "info"
            tag = "Tahun Berjalan"
            note = (
                f"Tahun <b>{html.escape(last_yr)}</b> mencatat <b>{fmt_angka(last_yv)} pesanan</b> "
                f"(masih berjalan/belum penuh dibanding {html.escape(str(yearly[-2]['period']))}: {fmt_angka(prev_yv)} pesanan)."
            )
        elif prev_yv > 0:
            yoy = (last_yv - prev_yv) / prev_yv * 100.0
            yoy_s = fmt_pct(yoy, with_plus=True)
            tone = "ok" if yoy >= 0 else "warn"
            tag = "Pertumbuhan YoY" if yoy >= 0 else "Penurunan YoY"
            note = f"Volume tahun <b>{html.escape(last_yr)}</b> berubah <b>{yoy_s}</b> dibanding tahun sebelumnya."
        else:
            tone, tag = "info", "Rekap Tahunan"
            note = f"Tahun terakhir mencatat <b>{fmt_angka(last_yv)} pesanan</b>."

        year_ins = {
            "tone": tone,
            "tag": tag,
            "html": f"Rekor tertinggi di tahun <b>{best_yr}</b> (<b>{best_yv} pesanan</b>). {note}",
        }

    # 2b. Total Pesanan per Bulan (aktif saat mode toggle Bulanan dipilih / default 1 tahun)
    mo_list = monthly_orders if monthly_orders is not None else []
    mo_vals = [int(x["value"]) for x in mo_list]
    mo_tot = sum(mo_vals)
    if not mo_list or mo_tot <= 0:
        month_ord_ins = {
            "tone": "neutral",
            "tag": "Info Bulanan",
            "html": "Belum ada data pesanan bulanan pada filter ini.",
        }
    elif len(mo_list) == 1:
        mo_lbl = html.escape(_period_full_label(str(mo_list[0]["period"])))
        month_ord_ins = {
            "tone": "info",
            "tag": "Volume Bulanan",
            "html": (
                f"Tercatat <b>{fmt_angka(mo_vals[0])} pesanan</b> pada <b>{mo_lbl}</b>. "
                f"Perluas rentang tanggal untuk melihat perbandingan volume antarbulan."
            ),
        }
    else:
        best_mi = max(range(len(mo_vals)), key=lambda i: mo_vals[i])
        best_mo_lbl = html.escape(_period_full_label(str(mo_list[best_mi]["period"])))
        best_mv = fmt_angka(mo_vals[best_mi])
        avg_mo = mo_tot / len(mo_vals)
        avg_mo_s = (
            fmt_angka(avg_mo)
            if (avg_mo >= 10 or abs(avg_mo - round(avg_mo)) < 0.05)
            else f"{avg_mo:.1f}".replace(".", ",")
        )
        empty_mo = sum(1 for v in mo_vals if v <= 0)
        prev_mv, last_mv = mo_vals[-2], mo_vals[-1]
        last_mo_lbl = html.escape(_period_short_label(str(mo_list[-1]["period"]), include_year=True))

        if prev_mv > 0:
            mom_ord = (last_mv - prev_mv) / prev_mv * 100.0
            mom_ord_s = fmt_pct(mom_ord, with_plus=True)
            mo_tone = "ok" if mom_ord >= 5 else ("warn" if mom_ord <= -5 else "info")
            mo_tag = "Order Naik" if mom_ord >= 5 else ("Order Melambat" if mom_ord <= -5 else "Order Stabil")
            mo_note = (
                f"Bulan terakhir (<b>{last_mo_lbl}</b>: {fmt_angka(last_mv)} pesanan) "
                f"bergerak <b>{mom_ord_s}</b> vs bulan sebelumnya."
            )
        else:
            mo_tone, mo_tag = "info", "Volume Bulanan"
            mo_note = f"Bulan terakhir (<b>{last_mo_lbl}</b>) mencatat <b>{fmt_angka(last_mv)} pesanan</b>."

        mo_gap = f" Terdapat <b>{empty_mo} bulan</b> tanpa pesanan." if empty_mo > 0 else ""
        month_ord_ins = {
            "tone": mo_tone,
            "tag": mo_tag,
            "html": (
                f"Volume tertinggi di <b>{best_mo_lbl}</b> (<b>{best_mv} pesanan</b> · rata-rata {avg_mo_s}/bln). "
                f"{mo_note}{mo_gap}"
            ),
        }

    # 3. Produk Terlaris (berdasarkan Quantity / Pcs)
    q_tot = sum(float(x["value"]) for x in prod_qty)
    if not prod_qty or q_tot <= 0:
        prod_ins = {
            "tone": "neutral",
            "tag": "Volume Pcs",
            "html": "Belum ada kuantitas produk pada filter ini.",
        }
    else:
        top_p = prod_qty[0]
        top_lbl = html.escape(str(top_p["label"]))
        top_pcs = fmt_angka(top_p["value"])
        top_pct = float(top_p["value"]) / q_tot * 100.0
        if len(prod_qty) >= 2 and prod_qty[1]["label"] != "Lainnya":
            p2 = prod_qty[1]
            top2_pct = (float(top_p["value"]) + float(p2["value"])) / q_tot * 100.0
            prod_ins = {
                "tone": "ok" if top_pct >= 45 else "info",
                "tag": "Dominasi Produksi",
                "html": (
                    f"<b>{top_lbl}</b> menyerap <b>{top_pcs} pcs</b> (<b>{top_pct:.0f}%</b> volume). "
                    f"2 produk teratas menyumbang <b>{top2_pct:.0f}%</b> beban produksi."
                ),
            }
        else:
            prod_ins = {
                "tone": "info",
                "tag": "Fokus Kuantitas",
                "html": f"<b>{top_lbl}</b> mendominasi <b>{top_pct:.0f}%</b> produksi (<b>{top_pcs} pcs</b>).",
            }

    # 4. Treemap Revenue: Produk -> Material
    tm_tot = sum(float(x["value"]) for x in treemap_rows)
    if not treemap_rows or tm_tot <= 0:
        tm_ins = {
            "tone": "neutral",
            "tag": "Produk → Bahan",
            "html": "Belum ada kombinasi produk &amp; material yang menghasilkan revenue.",
        }
    else:
        sorted_tm = sorted(treemap_rows, key=lambda r: float(r["value"]), reverse=True)
        best_pair = sorted_tm[0]
        bp_prod = html.escape(str(best_pair["produk"]))
        bp_mat = html.escape(str(best_pair["material"]))
        bp_rp = html.escape(fmt_rupiah_inline(float(best_pair["value"])))
        bp_pct = float(best_pair["value"]) / tm_tot * 100.0

        # Cari material paling bernilai lintas seluruh produk
        mat_totals: dict[str, float] = {}
        for r in treemap_rows:
            m_name = str(r["material"])
            mat_totals[m_name] = mat_totals.get(m_name, 0.0) + float(r["value"])
        top_mat, top_mat_val = max(mat_totals.items(), key=lambda kv: kv[1])
        top_mat_pct = top_mat_val / tm_tot * 100.0

        tm_ins = {
            "tone": "ok" if bp_pct >= 35 else "info",
            "tag": "Kombinasi Emas",
            "html": (
                f"Paket <b>{bp_prod} · {bp_mat}</b> menghasilkan omzet terbesar (<b>{bp_rp}</b> / {bp_pct:.0f}%). "
                f"Bahan <b>{html.escape(top_mat)}</b> menopang <b>{top_mat_pct:.0f}%</b> total revenue — jaga stok bahan ini."
            ),
        }

    # 5. Jenis Teknik (Jumlah Pesanan)
    tk_tot = sum(float(x["value"]) for x in teknik_orders)
    if not teknik_orders or tk_tot <= 0:
        tk_ins = {
            "tone": "neutral",
            "tag": "Beban Teknik",
            "html": "Belum ada data metode pengerjaan pada filter ini.",
        }
    else:
        t0 = teknik_orders[0]
        t0_lbl = html.escape(str(t0["label"]))
        t0_cnt = fmt_angka(t0["value"])
        t0_pct = float(t0["value"]) / tk_tot * 100.0
        if len(teknik_orders) >= 2:
            t1 = teknik_orders[1]
            t1_lbl = html.escape(str(t1["label"]))
            t1_pct = float(t1["value"]) / tk_tot * 100.0
            tk_ins = {
                "tone": "warn" if t0_pct >= 65 else "info",
                "tag": "Kapasitas Mesin" if t0_pct >= 65 else "Bauran Teknik",
                "html": (
                    f"<b>{t0_lbl}</b> paling diminati (<b>{t0_cnt} pesanan</b> · {t0_pct:.0f}%), "
                    f"diikuti <b>{t1_lbl}</b> ({t1_pct:.0f}%). Sesuaikan jadwal antrean mesin/operator."
                ),
            }
        else:
            tk_ins = {
                "tone": "info",
                "tag": "Fokus Teknik",
                "html": f"Seluruh pesanan (<b>{t0_cnt} pesanan</b>) dikerjakan dengan teknik <b>{t0_lbl}</b>.",
            }

    return {
        "trend": trend_ins,
        "yearly": year_ins,
        "monthly_orders": month_ord_ins,
        "produk_qty": prod_ins,
        "treemap": tm_ins,
        "teknik": tk_ins,
    }


# ---------- Komponen Rendering HTML / CSS / SVG (Redesign UI Streamlit dibantu Gen AI) ----------
WIB = timezone(timedelta(hours=7), name="WIB")
HARI_ID = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]


def _fmt_tanggal_id(dt: date | datetime | pd.Timestamp, with_day: bool = False) -> str:
    """Format tanggal ke gaya Indonesia, mis. '17 Des 2026' atau 'Kamis, 17 Des 2026'."""
    txt = f"{dt.day} {BULAN_SINGKAT[dt.month - 1]} {dt.year}"
    return f"{HARI_ID[dt.weekday()]}, {txt}" if with_day else txt


def _build_last_update_html(
    last_updated: datetime | pd.Timestamp | None,
    latest_order_date: date | datetime | pd.Timestamp | None,
) -> str:
    """Strip informasi 'Last Update' data: waktu sinkronisasi data dari sumber (API/mock) dan
    tanggal transaksi terakhir yang tercatat, agar pengguna tahu seberapa mutakhir angka di dasbor."""
    parts: list[str] = []
    if last_updated is not None and not pd.isna(last_updated):
        ts = pd.Timestamp(last_updated)
        ts = ts.tz_localize(WIB) if ts.tzinfo is None else ts.tz_convert(WIB)
        parts.append(
            '<span class="d1-upd-item" title="Waktu data terakhir diambil dari sumber data">'
            '<span class="d1-upd-dot"></span>'
            '<span class="d1-upd-lbl">Last update:</span> '
            f'<b>{html.escape(_fmt_tanggal_id(ts, with_day=True))} · {ts:%H:%M} WIB</b>'
            '</span>'
        )
    if latest_order_date is not None and not pd.isna(latest_order_date):
        od = pd.Timestamp(latest_order_date)
        parts.append(
            '<span class="d1-upd-item" title="Tanggal pesanan terbaru yang tercatat pada data">'
            '<span class="d1-upd-lbl">Transaksi terakhir:</span> '
            f'<b>{html.escape(_fmt_tanggal_id(od))}</b>'
            '</span>'
        )
    if not parts:
        return ""
    ico = (
        '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">'
        '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>'
    )
    sep = '<span class="d1-upd-sep">|</span>'
    return f'<div class="d1-update-bar"><span class="d1-upd-ico">{ico}</span>{sep.join(parts)}</div>'


def _render_insight_box(info: dict[str, str]) -> str:
    """Bungkus hasil teks insight Data Science ke komponen kotak alert HTML bertema warna status."""
    tone = info.get("tone", "info")
    tag = html.escape(info.get("tag", "Wawasan"))
    body_html = info.get("html", "")
    ico = (
        '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4'
        'M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83"/>'
        '</svg>'
    )
    return (
        f'<div class="d1-insight d1-insight-{tone}">'
        f'  <span class="d1-insight-badge">{ico}<span>{tag}</span></span>'
        f'  <span class="d1-insight-text">{body_html}</span>'
        f'</div>'
    )


def _kpi_delta_html(pct_val: float | None, desc: str, tooltip: str = "", accent_indigo: bool = False) -> str:
    """Format indikator panah kenaikan/penurunan (%) pada bagian bawah kartu KPI HTML."""
    esc_desc = html.escape(desc)
    tip_attr = f' title="{html.escape(tooltip)}"' if tooltip else ""
    if accent_indigo and pct_val is None:
        return (
            f'<div class="d1-kpi-foot"{tip_attr}>'
            f'<span class="d1-delta d1-delta-indigo">●</span>'
            f'<span class="d1-kpi-desc">{esc_desc}</span>'
            f'</div>'
        )
    if pct_val is None:
        return (
            f'<div class="d1-kpi-foot"{tip_attr}>'
            f'<span class="d1-delta d1-delta-neutral">—</span>'
            f'<span class="d1-kpi-desc">{esc_desc}</span>'
            f'</div>'
        )
    is_up = pct_val >= 0
    cls = "d1-delta-up" if is_up else "d1-delta-down"
    arrow = "↗" if is_up else "↘"
    p_txt = fmt_pct(abs(pct_val), with_plus=False)
    return (
        f'<div class="d1-kpi-foot"{tip_attr}>'
        f'<span class="d1-delta {cls}">{arrow} {p_txt}</span>'
        f'<span class="d1-kpi-desc">{esc_desc}</span>'
        f'</div>'
    )


def _build_full_trend_svg(points: list[dict]) -> str:
    """Visualisasi 1 — Spline Area Chart Tren Revenue Bulanan (rendering SVG kustom dibantu Gen AI).

    Alasan Pemilihan Chart (Data Scientist):
    - Line/Area Chart adalah standar terbaik untuk data deret waktu kontinu (bulanan) guna melihat arah
      pertumbuhan dan pola musiman. Garis putus-putus Rata-rata Bulanan ditempatkan di belakang garis
      tren utama (agar tidak menimpa data primer) dengan badge nilai di luar area plot, serta tooltip
      revenue yang hanya muncul saat titik bulan di-hover.
    """
    vw, vh = 640, 255
    pad_l, pad_r, pad_t, pad_b = 48, 24, 38, 34
    plot_l, plot_r = pad_l, vw - pad_r
    plot_t, plot_b = pad_t, vh - pad_b
    plot_w, plot_h = plot_r - plot_l, plot_b - plot_t

    if not points:
        return (
            f'<svg viewBox="0 0 {vw} {vh}" class="d1-svg" role="img">'
            f'<text x="{vw/2}" y="{vh/2}" text-anchor="middle" fill="#94A3B8" font-size="13">'
            'Belum ada data tren penjualan</text></svg>'
        )

    raw_vals = [float(p["value"]) for p in points]
    jutas = [v / 1e6 for v in raw_vals]
    max_juta = max(jutas)
    step = _nice_step_4(max_juta)
    y_max = step * 4.0

    def y_of(v: float) -> float:
        return plot_b - (max(0.0, v) / y_max) * plot_h

    n = len(points)
    xs = [plot_l + plot_w * 0.5] if n == 1 else [plot_l + (i / (n - 1)) * plot_w for i in range(n)]
    ys = [y_of(v) for v in jutas]
    coords = list(zip(xs, ys))

    # Garis grid horizontal
    grid_parts = []
    for idx in range(5):
        tv = step * idx
        gy = y_of(tv)
        grid_parts.append(
            f'<line x1="8" y1="{gy:.2f}" x2="{plot_r:.2f}" y2="{gy:.2f}" stroke="#EFF3F9" stroke-width="1" />'
            f'<text x="8" y="{gy - 5:.2f}" fill="#A3B1C6" font-size="10.5" font-weight="500">'
            f'{html.escape(_fmt_y_juta(tv))}</text>'
        )
    grid_parts.append(
        f'<line x1="8" y1="{plot_b + 8:.2f}" x2="{plot_r:.2f}" y2="{plot_b + 8:.2f}" stroke="#EEF2F7" stroke-width="1" />'
    )

    if n >= 2:
        line_d = _monotone_bezier_path(coords)
        area_d = f"{line_d} L {xs[-1]:.2f},{plot_b:.2f} L {xs[0]:.2f},{plot_b:.2f} Z"
        sw_line = "2.5" if n > 30 else "3.0"
        area_svg = f'<path d="{area_d}" fill="url(#d1AreaGrad)" />'
        curve_svg = (
            f'<g class="d1-curve-layer">'
            f'<path d="{line_d}" fill="none" stroke="url(#d1LineGrad)" '
            f'stroke-width="{sw_line}" stroke-linecap="round" stroke-linejoin="round" />'
            f'</g>'
        )
    else:
        cx, cy = coords[0]
        area_svg = ""
        curve_svg = (
            f'<g class="d1-curve-layer">'
            f'<line x1="{plot_l:.2f}" y1="{cy:.2f}" x2="{plot_r:.2f}" y2="{cy:.2f}" '
            f'stroke="#38BDF8" stroke-width="2" stroke-dasharray="5 5" opacity="0.55" />'
            f'</g>'
        )

    # Garis rata-rata bulanan: berada DI BELAKANG garis tren & titik data (agar tidak menimpa garis tren),
    # tetapi di atas gradasi area tipis dengan warna kontras serta badge informasi di luar area plot.
    avg_svg = ""
    if n >= 2 and sum(raw_vals) > 0:
        avg_val = sum(raw_vals) / n
        avg_y = y_of(avg_val / 1e6)
        avg_lbl_raw = f"Rata-rata: {fmt_rupiah_inline(avg_val)}"
        avg_lbl = html.escape(avg_lbl_raw)
        leg_w = 28.0 + _svg_text_width(avg_lbl_raw, 9.8) + 8.0
        leg_x = max(plot_l, plot_r - leg_w)
        leg_y = 5.0
        avg_svg = (
            f'<g class="d1-avg-layer" pointer-events="none">'
            f'<line x1="{plot_l:.2f}" y1="{avg_y:.2f}" x2="{plot_r:.2f}" y2="{avg_y:.2f}" '
            f'stroke="#D97706" stroke-width="1.5" stroke-dasharray="6 4" stroke-opacity="0.85" stroke-linecap="round" />'
            f'<rect x="{leg_x:.2f}" y="{leg_y:.2f}" width="{leg_w:.2f}" height="18" rx="5" '
            f'fill="#FFFBEB" stroke="#FCD34D" stroke-width="0.95" />'
            f'<line x1="{leg_x + 8:.2f}" y1="{leg_y + 9:.2f}" x2="{leg_x + 23:.2f}" y2="{leg_y + 9:.2f}" '
            f'stroke="#D97706" stroke-width="1.8" stroke-dasharray="4 2.5" stroke-linecap="round" />'
            f'<text x="{leg_x + 28:.2f}" y="{leg_y + 12.4:.2f}" fill="#92400E" font-size="9.8" font-weight="700">'
            f'{avg_lbl}</text>'
            f'</g>'
        )

    peak_idx = max(range(n), key=lambda i: raw_vals[i]) if max_juta > 0 else -1
    multi_year = len({p["period"].split("-")[0] for p in points}) > 1
    # Penjarangan label sumbu X bila rentang > 12 bulan agar tidak bertumpuk
    label_step = max(1, math.ceil(n / 9))
    dense_mode = n > 20

    x_labels = []
    static_dots = []
    hover_markers = []
    hit_w = (plot_w / max(n - 1, 1)) if n > 1 else 44.0

    for i, p in enumerate(points):
        cx, cy = coords[i]
        is_last = i == n - 1
        is_peak = (i == peak_idx) and (n >= 2)
        show_lbl = (i == 0) or is_last or (i % label_step == 0 and (n - 1 - i) >= max(1, label_step // 2))
        if show_lbl:
            x_txt = html.escape(_period_short_label(p["period"], include_year=multi_year))
            l_fill = "#312E81" if is_last else ("#0F172A" if is_peak else "#94A3B8")
            l_w = "700" if (is_last or is_peak) else "500"
            x_labels.append(
                f'<text x="{cx:.2f}" y="{vh - 8:.2f}" text-anchor="middle" '
                f'fill="{l_fill}" font-size="10.8" font-weight="{l_w}">{x_txt}</text>'
            )

        p_lbl_raw = _period_short_label(p["period"], include_year=True)
        p_lbl = html.escape(p_lbl_raw)
        mom_sfx = ""
        if i > 0 and raw_vals[i - 1] > 0:
            mom = (raw_vals[i] - raw_vals[i - 1]) / raw_vals[i - 1] * 100.0
            mom_sfx = f" ({fmt_pct(mom, with_plus=True)})"

        star = "★ " if is_peak else ""
        val_raw = fmt_rupiah_inline(raw_vals[i]) + mom_sfx
        val_txt = html.escape(val_raw)
        pill_w = max(116, (len(star) + len(p_lbl_raw) + 2 + len(val_raw)) * 6.4 + 20)
        pill_h = 27
        pill_x = min(max(cx - pill_w / 2, 10), vw - pill_w - 10)
        pill_y = cy - pill_h - 13
        if pill_y < 3:
            pill_y = min(cy + 14, plot_b - pill_h - 4)

        stroke_col = "#312E81" if is_last else ("#059669" if is_peak else "#2563EB")
        show_dot = (not dense_mode) or is_last or is_peak or i == 0
        r_dot = "6.0" if is_last else ("5.4" if is_peak else "4.2")
        sw_dot = "3.0" if (is_last or is_peak) else "2.4"
        halo = (
            f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="11" fill="#312E81" fill-opacity="0.09" />'
            if is_last
            else (f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="10" fill="#10B981" fill-opacity="0.14" />' if is_peak else "")
        )
        if show_dot:
            static_dots.append(
                f'{halo}'
                f'<circle class="d1-pt-dot" cx="{cx:.2f}" cy="{cy:.2f}" r="{r_dot}" '
                f'fill="#FFFFFF" stroke="{stroke_col}" stroke-width="{sw_dot}" />'
            )

        hover_markers.append(
            f'<g class="d1-pt-group">'
            f'<line class="d1-hover-guide" x1="{cx:.2f}" y1="{plot_t:.2f}" x2="{cx:.2f}" y2="{plot_b:.2f}" '
            f'stroke="#94A3B8" stroke-width="1" stroke-dasharray="3 3" opacity="0" />'
            f'<circle class="d1-pt-hover-ring" cx="{cx:.2f}" cy="{cy:.2f}" r="9.5" '
            f'fill="{stroke_col}" fill-opacity="0" />'
            f'<circle class="d1-pt-dot d1-pt-dot-hoveronly" cx="{cx:.2f}" cy="{cy:.2f}" r="{r_dot}" '
            f'fill="#FFFFFF" stroke="{stroke_col}" stroke-width="{sw_dot}" />'
            f'<g class="d1-pt-callout" filter="url(#d1Shadow)">'
            f'<rect x="{pill_x:.2f}" y="{pill_y:.2f}" width="{pill_w:.2f}" height="{pill_h}" rx="8" fill="#1E293B" />'
            f'<text x="{pill_x + pill_w / 2:.2f}" y="{pill_y + 17.5:.2f}" text-anchor="middle" font-size="11.2">'
            f'<tspan fill="#38BDF8" font-weight="600">{star}{p_lbl}:</tspan> '
            f'<tspan fill="#FFFFFF" font-weight="700">{val_txt}</tspan>'
            f'</text>'
            f'</g>'
            f'<rect x="{cx - hit_w / 2:.2f}" y="{plot_t:.2f}" width="{max(12.0, hit_w):.2f}" '
            f'height="{plot_h:.2f}" fill="transparent" />'
            f'</g>'
        )

    return f"""
    <svg viewBox="0 0 {vw} {vh}" class="d1-svg d1-interactive-svg" role="img" aria-label="Tren Penjualan Bulanan">
      <defs>
        <linearGradient id="d1LineGrad" x1="0%" y1="0%" x2="100%" y2="0%">
          <stop offset="0%" stop-color="#38BDF8" />
          <stop offset="52%" stop-color="#2563EB" />
          <stop offset="100%" stop-color="#312E81" />
        </linearGradient>
        <linearGradient id="d1AreaGrad" x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stop-color="#38BDF8" stop-opacity="0.24" />
          <stop offset="78%" stop-color="#38BDF8" stop-opacity="0.05" />
          <stop offset="100%" stop-color="#FFFFFF" stop-opacity="0.0" />
        </linearGradient>
        <filter id="d1Shadow" x="-15%" y="-20%" width="130%" height="150%">
          <feDropShadow dx="0" dy="3" stdDeviation="4" flood-color="#0F172A" flood-opacity="0.20" />
        </filter>
      </defs>
      {''.join(grid_parts)}
      {area_svg}
      {avg_svg}
      {curve_svg}
      <g class="d1-dots-layer" pointer-events="none">{''.join(static_dots)}</g>
      {''.join(x_labels)}
      <g class="d1-hover-layer">{''.join(hover_markers)}</g>
    </svg>
    """


def _orders_avg_label(vals: list[int], unit: str) -> str:
    """Format teks rata-rata pesanan (per bulan / per tahun) apabila minimal terdapat 2 periode aktif."""
    if len(vals) < 2 or sum(vals) <= 0:
        return ""
    avg_v = sum(vals) / len(vals)
    avg_disp = (
        fmt_angka(avg_v)
        if (avg_v >= 10 or abs(avg_v - round(avg_v)) < 0.05)
        else f"{avg_v:.1f}".replace(".", ",")
    )
    return f"Rata-rata: {avg_disp}/{unit}"


def _build_yearly_orders_svg(yearly: list[dict], current_year: int) -> str:
    """Visualisasi 2 — Vertical Bar Chart Total Pesanan per Tahun (rendering SVG kustom dibantu Gen AI).

    Alasan Pemilihan Chart (Data Scientist):
    - Bar Chart vertikal dipilih untuk membandingkan besaran diskrit antar-tahun. Tahun yang sedang
      berjalan diberi warna berbeda & tanda bintang (`*`) agar adil saat dibandingkan dengan tahun penuh.
    """
    vw, vh = 540, 240
    pad_l, pad_r, pad_t, pad_b = 34, 6, 22, 32
    plot_l, plot_r = pad_l, vw - pad_r
    plot_t, plot_b = pad_t, vh - pad_b
    plot_w, plot_h = plot_r - plot_l, plot_b - plot_t

    if not yearly:
        return (
            f'<svg viewBox="0 0 {vw} {vh}" class="d1-svg" role="img">'
            f'<text x="{vw/2}" y="{vh/2}" text-anchor="middle" fill="#94A3B8" font-size="13">'
            'Belum ada data tahunan</text></svg>'
        )

    vals = [int(x["value"]) for x in yearly]
    max_v = max(vals) if vals else 0
    step = max(1, math.ceil(_nice_step_4(max_v))) if max_v > 0 else 1
    y_max = step * 4.0

    def y_of(v: float) -> float:
        return plot_b - (max(0.0, v) / y_max) * plot_h

    grid_parts = []
    for idx in range(5):
        tv = int(step * idx)
        gy = y_of(tv)
        grid_parts.append(
            f'<line x1="2" y1="{gy:.2f}" x2="{plot_r:.2f}" y2="{gy:.2f}" stroke="#EFF3F9" stroke-width="1" />'
            f'<text x="2" y="{gy - 5:.2f}" fill="#A3B1C6" font-size="10.2" font-weight="500">'
            f'{html.escape(fmt_angka(tv))}</text>'
        )

    avg_svg = ""
    atxt = _orders_avg_label(vals, "thn")
    if atxt:
        avg_v = sum(vals) / len(vals)
        ay = y_of(avg_v)
        avg_svg = (
            f'<g class="d1-avg-layer" pointer-events="none">'
            f'<title>{html.escape(atxt)}</title>'
            f'<line x1="{plot_l:.2f}" y1="{ay:.2f}" x2="{plot_r:.2f}" y2="{ay:.2f}" '
            f'stroke="#D97706" stroke-width="1.5" stroke-dasharray="6 4" stroke-opacity="0.85" stroke-linecap="round" />'
            f'</g>'
        )

    n = len(yearly)
    slot_w = plot_w / max(n, 1)
    bar_w = min(52.0, slot_w * 0.56)
    peak_i = max(range(n), key=lambda i: vals[i]) if max_v > 0 else -1

    bars_visual = []
    bars_hover = []
    for i, item in enumerate(yearly):
        yr_str = str(item["period"])
        cnt = vals[i]
        is_peak = i == peak_i
        is_ongoing = yr_str == str(current_year)
        cx = plot_l + slot_w * (i + 0.5)
        bx = cx - bar_w / 2
        by = y_of(cnt)
        bh = max(3.0 if cnt == 0 else 6.0, plot_b - by)
        by_adj = plot_b - bh

        if cnt == 0:
            fill = "#E2E8F0"
        elif is_peak:
            fill = "url(#d1YrPeakGrad)"
        elif is_ongoing:
            fill = "url(#d1YrOngoingGrad)"
        else:
            fill = "url(#d1YrGrad)"

        x_disp = f"{yr_str}*" if is_ongoing else yr_str
        l_fill = "#312E81" if is_peak else ("#0284C7" if is_ongoing else "#64748B")
        l_w = "700" if (is_peak or is_ongoing) else "600"

        yoy_sfx = ""
        if i > 0 and vals[i - 1] > 0:
            yoy = (cnt - vals[i - 1]) / vals[i - 1] * 100.0
            yoy_sfx = f" ({fmt_pct(yoy, with_plus=True)} YoY)"

        star = "★ " if is_peak else ""
        pill_val = f"{fmt_angka(cnt)} pesanan{yoy_sfx}"
        pill_w = max(124, _svg_text_width(f"{star}{yr_str}: {pill_val}", 10.8) + 22.0)
        pill_h = 27
        pill_x = min(max(cx - pill_w / 2, 4.0), vw - pill_w - 4.0)
        pill_y = by_adj - pill_h - 8.0
        if pill_y < 2.0:
            pill_y = min(by_adj + 10.0, plot_b - pill_h - 4.0)

        top_fill = "#312E81" if is_peak else "#475569"
        top_num = (
            f'<text x="{cx:.2f}" y="{max(14.0, by_adj - 5):.2f}" text-anchor="middle" '
            f'fill="{top_fill}" font-size="10.2" font-weight="700">{html.escape(fmt_angka(cnt))}</text>'
            if cnt > 0 else ""
        )

        bars_visual.append(
            f'<rect x="{bx:.2f}" y="{by_adj:.2f}" width="{bar_w:.2f}" height="{bh:.2f}" '
            f'rx="7" fill="{fill}" class="d1-yr-bar" />'
            f'{top_num}'
            f'<text x="{cx:.2f}" y="{vh - 8:.2f}" text-anchor="middle" '
            f'fill="{l_fill}" font-size="11" font-weight="{l_w}">{html.escape(x_disp)}</text>'
        )

        bars_hover.append(
            f'<g class="d1-pt-group">'
            f'<rect x="{bx:.2f}" y="{by_adj:.2f}" width="{bar_w:.2f}" height="{bh:.2f}" '
            f'rx="7" fill="#FFFFFF" class="d1-yr-bar-hover" />'
            f'<g class="d1-pt-callout" filter="url(#d1YrShadow)">'
            f'<rect x="{pill_x:.2f}" y="{pill_y:.2f}" width="{pill_w:.2f}" height="{pill_h}" rx="8" fill="#1E293B" />'
            f'<text x="{pill_x + pill_w / 2:.2f}" y="{pill_y + 17.5:.2f}" text-anchor="middle" font-size="10.8">'
            f'<tspan fill="#38BDF8" font-weight="600">{star}{html.escape(yr_str)}:</tspan> '
            f'<tspan fill="#FFFFFF" font-weight="700">{html.escape(pill_val)}</tspan>'
            f'</text>'
            f'</g>'
            f'<rect x="{cx - slot_w / 2:.2f}" y="{plot_t:.2f}" width="{slot_w:.2f}" '
            f'height="{plot_h:.2f}" fill="transparent" />'
            f'</g>'
        )

    return f"""
    <svg viewBox="0 0 {vw} {vh}" class="d1-svg d1-interactive-svg" role="img" aria-label="Total Pesanan per Tahun">
      <defs>
        <linearGradient id="d1YrGrad" x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stop-color="#38BDF8" />
          <stop offset="100%" stop-color="#2563EB" />
        </linearGradient>
        <linearGradient id="d1YrPeakGrad" x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stop-color="#4F46E5" />
          <stop offset="100%" stop-color="#312E81" />
        </linearGradient>
        <linearGradient id="d1YrOngoingGrad" x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stop-color="#7DD3FC" />
          <stop offset="100%" stop-color="#0284C7" />
        </linearGradient>
        <filter id="d1YrShadow" x="-15%" y="-20%" width="130%" height="150%">
          <feDropShadow dx="0" dy="3" stdDeviation="4" flood-color="#0F172A" flood-opacity="0.20" />
        </filter>
      </defs>
      {''.join(grid_parts)}
      {avg_svg}
      <g class="d1-bars-layer">{''.join(bars_visual)}</g>
      <g class="d1-hover-layer">{''.join(bars_hover)}</g>
    </svg>
    """


def _build_monthly_orders_svg(monthly_orders: list[dict]) -> str:
    """Visualisasi 2b — Vertical Bar Chart Total Pesanan per Bulan (pasangan mode Bulanan | Tahunan).

    Alasan Pemilihan Chart (Data Scientist):
    - Ketika histori data baru mencakup 1 tahun unik (atau saat pengguna ingin mengevaluasi fluktuasi
      jumlah nota bulanan), tampilan 1 batang tahunan kurang informatif sehingga bar chart dipecah ke
      resolusi bulanan dengan skala lebar batang & penjarangan label sumbu-X yang adaptif.
    """
    vw, vh = 540, 240
    pad_l, pad_r, pad_t, pad_b = 34, 6, 22, 32
    plot_l, plot_r = pad_l, vw - pad_r
    plot_t, plot_b = pad_t, vh - pad_b
    plot_w, plot_h = plot_r - plot_l, plot_b - plot_t

    if not monthly_orders:
        return (
            f'<svg viewBox="0 0 {vw} {vh}" class="d1-svg" role="img">'
            f'<text x="{vw/2}" y="{vh/2}" text-anchor="middle" fill="#94A3B8" font-size="13">'
            'Belum ada data bulanan</text></svg>'
        )

    vals = [int(x["value"]) for x in monthly_orders]
    max_v = max(vals) if vals else 0
    step = max(1, math.ceil(_nice_step_4(max_v))) if max_v > 0 else 1
    y_max = step * 4.0

    def y_of(v: float) -> float:
        return plot_b - (max(0.0, v) / y_max) * plot_h

    grid_parts = []
    for idx in range(5):
        tv = int(step * idx)
        gy = y_of(tv)
        grid_parts.append(
            f'<line x1="2" y1="{gy:.2f}" x2="{plot_r:.2f}" y2="{gy:.2f}" stroke="#EFF3F9" stroke-width="1" />'
            f'<text x="2" y="{gy - 5:.2f}" fill="#A3B1C6" font-size="10.2" font-weight="500">'
            f'{html.escape(fmt_angka(tv))}</text>'
        )

    avg_svg = ""
    atxt = _orders_avg_label(vals, "bln")
    if atxt:
        avg_v = sum(vals) / len(vals)
        ay = y_of(avg_v)
        avg_svg = (
            f'<g class="d1-avg-layer" pointer-events="none">'
            f'<title>{html.escape(atxt)}</title>'
            f'<line x1="{plot_l:.2f}" y1="{ay:.2f}" x2="{plot_r:.2f}" y2="{ay:.2f}" '
            f'stroke="#D97706" stroke-width="1.5" stroke-dasharray="6 4" stroke-opacity="0.85" stroke-linecap="round" />'
            f'</g>'
        )

    n = len(monthly_orders)
    slot_w = plot_w / max(n, 1)
    bar_ratio = 0.56 if n <= 8 else (0.62 if n <= 16 else (0.70 if n <= 36 else 0.75))
    bar_w = min(48.0, max(1.8, slot_w * bar_ratio))
    bar_rx = min(7.0, max(1.0, bar_w * 0.32))
    peak_i = max(range(n), key=lambda i: vals[i]) if max_v > 0 else -1
    multi_year = len({str(x["period"]).split("-")[0] for x in monthly_orders}) > 1

    max_ticks = 7 if multi_year else 12
    label_step = max(1, math.ceil(n / max_ticks)) if n > max_ticks else 1
    min_tail_gap = max(1, math.ceil(label_step * 0.65)) if label_step > 1 else 1

    bars_visual = []
    bars_hover = []
    for i, item in enumerate(monthly_orders):
        p_str = str(item["period"])
        cnt = vals[i]
        is_peak = i == peak_i
        is_last = i == n - 1
        cx = plot_l + slot_w * (i + 0.5)
        bx = cx - bar_w / 2
        by = y_of(cnt)
        bh = max(2.8 if cnt == 0 else 5.5, plot_b - by)
        by_adj = plot_b - bh

        if cnt == 0:
            fill = "#E2E8F0"
        elif is_peak:
            fill = "url(#d1MoPeakGrad)"
        elif is_last and n >= 2:
            fill = "url(#d1MoLatestGrad)"
        else:
            fill = "url(#d1MoGrad)"

        show_top_num = cnt > 0 and (n <= 12 or is_peak)
        top_num = ""
        if show_top_num:
            top_fill = "#312E81" if is_peak else "#475569"
            num_fs = "9.8" if n >= 10 else "10.2"
            num_x = min(max(cx, plot_l + 8.0), plot_r - 8.0)
            top_num = (
                f'<text x="{num_x:.2f}" y="{max(14.0, by_adj - 5):.2f}" text-anchor="middle" '
                f'fill="{top_fill}" font-size="{num_fs}" font-weight="700">{html.escape(fmt_angka(cnt))}</text>'
            )

        show_lbl = (
            True
            if label_step == 1
            else ((i == 0) or is_last or (i % label_step == 0 and (n - 1 - i) >= min_tail_gap))
        )
        x_lbl_svg = ""
        if show_lbl:
            x_disp = _period_short_label(p_str, include_year=multi_year or n == 1)
            l_fill = "#312E81" if is_peak else ("#0284C7" if (is_last and n >= 2) else "#64748B")
            l_w = "700" if (is_peak or is_last) else "600"
            lbl_fs = "10.2" if (not multi_year and n >= 10) else "10.5"
            lx = min(max(cx, 20.0), vw - 18.0) if (multi_year or n > 12) else cx
            x_lbl_svg = (
                f'<text x="{lx:.2f}" y="{vh - 8:.2f}" text-anchor="middle" '
                f'fill="{l_fill}" font-size="{lbl_fs}" font-weight="{l_w}">{html.escape(x_disp)}</text>'
            )

        mom_sfx = ""
        if i > 0 and vals[i - 1] > 0:
            mom = (cnt - vals[i - 1]) / vals[i - 1] * 100.0
            mom_sfx = f" ({fmt_pct(mom, with_plus=True)} MoM)"

        star = "★ " if is_peak else ""
        p_lbl_raw = _period_short_label(p_str, include_year=True)
        pill_val = f"{fmt_angka(cnt)} pesanan{mom_sfx}"
        pill_w = max(124.0, _svg_text_width(f"{star}{p_lbl_raw}: {pill_val}", 10.8) + 22.0)
        pill_h = 27
        pill_x = min(max(cx - pill_w / 2, 4.0), vw - pill_w - 4.0)
        pill_y = by_adj - pill_h - 8.0
        if pill_y < 2.0:
            pill_y = min(by_adj + 10.0, plot_b - pill_h - 4.0)

        bars_visual.append(
            f'<rect x="{bx:.2f}" y="{by_adj:.2f}" width="{bar_w:.2f}" height="{bh:.2f}" '
            f'rx="{bar_rx:.2f}" fill="{fill}" class="d1-yr-bar" />'
            f'{top_num}'
            f'{x_lbl_svg}'
        )

        bars_hover.append(
            f'<g class="d1-pt-group">'
            f'<rect x="{cx - slot_w / 2:.2f}" y="{plot_t:.2f}" width="{slot_w:.2f}" '
            f'height="{plot_h:.2f}" rx="4" fill="#312E81" class="d1-mo-slot-hover" />'
            f'<rect x="{bx:.2f}" y="{by_adj:.2f}" width="{bar_w:.2f}" height="{bh:.2f}" '
            f'rx="{bar_rx:.2f}" fill="#FFFFFF" class="d1-yr-bar-hover" />'
            f'<g class="d1-pt-callout" filter="url(#d1MoShadow)">'
            f'<rect x="{pill_x:.2f}" y="{pill_y:.2f}" width="{pill_w:.2f}" height="{pill_h}" rx="8" fill="#1E293B" />'
            f'<text x="{pill_x + pill_w / 2:.2f}" y="{pill_y + 17.5:.2f}" text-anchor="middle" font-size="10.8">'
            f'<tspan fill="#38BDF8" font-weight="600">{star}{html.escape(p_lbl_raw)}:</tspan> '
            f'<tspan fill="#FFFFFF" font-weight="700">{html.escape(pill_val)}</tspan>'
            f'</text>'
            f'</g>'
            f'<rect x="{cx - slot_w / 2:.2f}" y="{plot_t:.2f}" width="{max(6.0, slot_w):.2f}" '
            f'height="{plot_h:.2f}" fill="transparent" />'
            f'</g>'
        )

    return f"""
    <svg viewBox="0 0 {vw} {vh}" class="d1-svg d1-interactive-svg" role="img" aria-label="Total Pesanan per Bulan">
      <defs>
        <linearGradient id="d1MoGrad" x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stop-color="#38BDF8" />
          <stop offset="100%" stop-color="#2563EB" />
        </linearGradient>
        <linearGradient id="d1MoPeakGrad" x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stop-color="#4F46E5" />
          <stop offset="100%" stop-color="#312E81" />
        </linearGradient>
        <linearGradient id="d1MoLatestGrad" x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stop-color="#7DD3FC" />
          <stop offset="100%" stop-color="#0284C7" />
        </linearGradient>
        <filter id="d1MoShadow" x="-15%" y="-20%" width="130%" height="150%">
          <feDropShadow dx="0" dy="3" stdDeviation="4" flood-color="#0F172A" flood-opacity="0.20" />
        </filter>
      </defs>
      {''.join(grid_parts)}
      {avg_svg}
      <g class="d1-bars-layer">{''.join(bars_visual)}</g>
      <g class="d1-hover-layer">{''.join(bars_hover)}</g>
    </svg>
    """


def _resolve_slice_color(
    label: str,
    active_rank: int,
    palette: list[str],
    color_map: dict[str, str] | None = None,
) -> str:
    """Pilih warna kategori yang konsisten & tidak ambigu; pisahkan warna netral untuk Lainnya/Tidak diketahui."""
    if label == "Lainnya":
        return OTHER_SLICE_COLOR
    if label == "Tidak diketahui":
        return UNKNOWN_SLICE_COLOR
    if color_map and label in color_map:
        return color_map[label]
    return palette[active_rank % len(palette)]


def _build_share_donut_html(
    rows: list[dict],
    unit_label: str,
    center_sub: str,
    palette: list[str] | None = None,
    color_map: dict[str, str] | None = None,
) -> str:
    """Visualisasi 3 & 5 — Donut Chart + Tabel Proporsi Rapat (rendering SVG/HTML dibantu Gen AI).

    Alasan Pemilihan Chart & Desain Warna (Data Scientist):
    - Digunakan untuk menampilkan komposisi part-to-whole (Produk berdasarkan Pcs & Teknik berdasarkan
      Pesanan). Dipilih Donut Chart dengan palet kualitatif kontras tinggi (selang-seling dingin-hangat),
      garis pemisah putih adaptif antar-irisan (agar irisan tipis tidak hilang/tertutup), serta
      sinkronisasi sorotan hover irisan <-> baris legend agar pembaca tidak pernah salah mengaitkan warna.
    """
    valid_rows = [r for r in rows if float(r["value"]) > 0]
    total = sum(float(r["value"]) for r in valid_rows)
    if not valid_rows or total <= 0:
        return '<div class="d1-empty">Belum ada data pada filter ini.</div>'

    pal = palette if palette else [fam[0] for fam in PRODUCT_FAMILIES]
    r_in, r_out, r_mid = 54.0, 78.0, 66.0
    circ_mid = 2.0 * math.pi * r_mid

    # Hitung warna, persentase, dan sudut setiap irisan terlebih dahulu
    prepared = []
    active_rank = 0
    for idx, item in enumerate(valid_rows):
        val = float(item["value"])
        lbl = str(item["label"])
        color = _resolve_slice_color(lbl, active_rank, pal, color_map=color_map)
        if lbl not in ("Lainnya", "Tidak diketahui"):
            active_rank += 1
        pct = val / total * 100.0
        prepared.append((idx, lbl, val, pct, color))

    slices_svg = [
        '<circle cx="100" cy="100" r="83.5" fill="none" stroke="#F1F5F9" stroke-width="1.2" />',
        '<circle cx="100" cy="100" r="46.5" fill="#F8FAFC" stroke="#EEF2F7" stroke-width="1" />',
        f'<circle cx="100" cy="100" r="{r_mid}" fill="none" stroke="#F1F5F9" stroke-width="24" />',
    ]
    separators_svg = []
    center_hover_items = []
    legend_rows = []

    n_seg = len(prepared)
    accum_val = 0.0
    boundary_angles: list[tuple[float, float]] = []

    for seg_i, (idx, lbl, val, pct, color) in enumerate(prepared):
        pct_disp = fmt_product_pct(pct)
        tip = html.escape(f"{lbl}: {fmt_angka(val)} {unit_label} ({pct:.1f}%)".replace(".", ","))

        if n_seg == 1:
            slices_svg.append(
                f'<circle class="d1-donut-seg" data-seg="{seg_i}" cx="100" cy="100" r="{r_mid}" '
                f'fill="none" stroke="{color}" stroke-width="24">'
                f'<title>{tip}</title>'
                f'</circle>'
            )
        else:
            a0 = -math.pi / 2.0 + 2.0 * math.pi * (accum_val / total)
            a1 = -math.pi / 2.0 + 2.0 * math.pi * ((accum_val + val) / total)
            prev_val = prepared[seg_i - 1][2]
            min_arc = min(prev_val, val) / total * circ_mid
            boundary_angles.append((a0, min_arc))

            x0_out, y0_out = 100.0 + r_out * math.cos(a0), 100.0 + r_out * math.sin(a0)
            x1_out, y1_out = 100.0 + r_out * math.cos(a1), 100.0 + r_out * math.sin(a1)
            x1_in, y1_in = 100.0 + r_in * math.cos(a1), 100.0 + r_in * math.sin(a1)
            x0_in, y0_in = 100.0 + r_in * math.cos(a0), 100.0 + r_in * math.sin(a0)
            large_arc = 1 if (a1 - a0) > math.pi else 0
            path_d = (
                f"M {x0_out:.3f},{y0_out:.3f} "
                f"A {r_out:.1f} {r_out:.1f} 0 {large_arc} 1 {x1_out:.3f},{y1_out:.3f} "
                f"L {x1_in:.3f},{y1_in:.3f} "
                f"A {r_in:.1f} {r_in:.1f} 0 {large_arc} 0 {x0_in:.3f},{y0_in:.3f} Z"
            )
            slices_svg.append(
                f'<path class="d1-donut-seg" data-seg="{seg_i}" d="{path_d}" fill="{color}">'
                f'<title>{tip}</title>'
                f'</path>'
            )
        accum_val += val

        short_lbl = lbl if len(lbl) <= 13 else (lbl[:12] + "…")
        text_col = "#475569" if color == UNKNOWN_SLICE_COLOR else color
        center_hover_items.append(
            f'<div class="d1-donut-center-item" data-seg="{seg_i}">'
            f'  <div class="d1-donut-hover-pct" style="color:{text_col};">{html.escape(pct_disp)}</div>'
            f'  <div class="d1-donut-hover-name">{html.escape(short_lbl)}</div>'
            f'  <div class="d1-donut-hover-val">{html.escape(fmt_angka(val))} {html.escape(unit_label)}</div>'
            f'</div>'
        )

        dom_cls = " d1-share-row-top" if seg_i == 0 else ""
        top_tag = '<span class="d1-mini-rank">#1</span>' if seg_i == 0 else ""
        legend_rows.append(
            f'<div class="d1-share-row{dom_cls}" data-seg="{seg_i}" title="{tip}">'
            f'  <span class="d1-share-left">'
            f'    <span class="d1-dot" style="background:{color};"></span>'
            f'    <span class="d1-share-name">{html.escape(lbl)}</span>'
            f'    {top_tag}'
            f'  </span>'
            f'  <span class="d1-share-right">'
            f'    <span class="d1-share-val">{html.escape(fmt_angka(val))} <span class="d1-share-unit">{html.escape(unit_label)}</span></span>'
            f'    <span class="d1-share-pct">{html.escape(pct_disp)}</span>'
            f'  </span>'
            f'</div>'
        )

    # Garis pemisah putih adaptif antar-irisan: tegas memisahkan warna bersebelahan tanpa menelan irisan kecil
    for ang, min_arc in boundary_angles:
        sep_w = min(2.0, max(0.45, min_arc * 0.32))
        x_in, y_in = 100.0 + (r_in - 0.6) * math.cos(ang), 100.0 + (r_in - 0.6) * math.sin(ang)
        x_out, y_out = 100.0 + (r_out + 0.6) * math.cos(ang), 100.0 + (r_out + 0.6) * math.sin(ang)
        separators_svg.append(
            f'<line class="d1-donut-sep" x1="{x_in:.3f}" y1="{y_in:.3f}" '
            f'x2="{x_out:.3f}" y2="{y_out:.3f}" stroke="#FFFFFF" stroke-width="{sep_w:.2f}" '
            f'pointer-events="none" />'
        )

    top_pct = prepared[0][3]
    top_col = "#475569" if prepared[0][4] == UNKNOWN_SLICE_COLOR else prepared[0][4]

    return f"""
    <div class="d1-donut-cluster">
      <div class="d1-donut-wrap">
        <svg viewBox="0 0 200 200" class="d1-donut-svg" role="img">
          {''.join(slices_svg)}
          {''.join(separators_svg)}
        </svg>
        <div class="d1-donut-center">
          <div class="d1-donut-center-default">
            <div class="d1-donut-num">{html.escape(fmt_angka(total))}</div>
            <div class="d1-donut-lbl">{html.escape(center_sub)}</div>
            <div class="d1-donut-top-pill" style="color:{top_col};border-color:{top_col}33;background:{top_col}12;">#1: {top_pct:.0f}%</div>
          </div>
          {''.join(center_hover_items)}
        </div>
      </div>
      <div class="d1-share-list">
        {''.join(legend_rows)}
      </div>
    </div>
    """


def _lerp_hex(c1: str, c2: str, t: float) -> str:
    """Interpolasi warna HEX solid (100% opaque, tanpa CSS opacity) agar kontras teks putih tetap tajam."""
    t = max(0.0, min(1.0, t))
    r1, g1, b1 = int(c1[1:3], 16), int(c1[3:5], 16), int(c1[5:7], 16)
    r2, g2, b2 = int(c2[1:3], 16), int(c2[3:5], 16), int(c2[5:7], 16)
    return (
        f"#{round(r1 + (r2 - r1) * t):02X}"
        f"{round(g1 + (g2 - g1) * t):02X}"
        f"{round(b1 + (b2 - b1) * t):02X}"
    )


def _tm_tip_pos_cls(gx_center: float, gy_top: float, gy_bot: float) -> str:
    """Pilih kuadran posisi floating tooltip Treemap agar tidak pernah terpotong tepi kartu atau menutupi tile."""
    h_cls = "d1-tm-tip-l" if gx_center < 34.0 else ("d1-tm-tip-r" if gx_center > 66.0 else "d1-tm-tip-c")
    v_cls = "d1-tm-tip-up" if (gy_top >= 28.0 or gy_bot > 72.0) else "d1-tm-tip-dn"
    return f"{h_cls} {v_cls}"


def _tm_zpos_attr(zx_center: float, zy_top: float, zy_bot: float) -> str:
    """Kode kuadran posisi tooltip saat kotak produk sedang dalam kondisi di-perbesar (zoom 100%)."""
    h = "l" if zx_center < 34.0 else ("r" if zx_center > 66.0 else "c")
    v = "up" if (zy_top >= 28.0 or zy_bot > 72.0) else "dn"
    return f"{h}-{v}"


def _build_treemap_html(
    tm_rows: list[dict],
    prod_family_map: dict[str, tuple[str, str, str]] | None = None,
) -> str:
    """Visualisasi 4 — Interactive Plotly-Style Animated Hierarchical Treemap Produk -> Material.

    Alasan Pemilihan Chart & Animasi Interaktif (Data Scientist):
    - Mengadopsi animasi *spatial morphing zoom* persis seperti Plotly Treemap:
      1. Klik kotak Produk mana pun (atau chip produk di bawah) maka kotak Produk tersebut membesar
         secara mulus (*smooth expand animation* dari posisi aslinya ke `100% × 100%` kanvas) sambil
         memperlihatkan rincian seluruh bahan bakunya — sehingga kombinasi bahan kecil tidak pernah terlewat.
      2. Klik kembali `Semua Produk` di pathbar atas, header produk, atau area kotak untuk mengecilkan
         (*smooth collapse*) kembali ke tata letak penuh semua produk.
      3. Teks & tooltip disusun ringkas dan tenang agar ramah bagi admin/owner UMKM tanpa memicu beban visual.
    """
    total = sum(float(r["value"]) for r in tm_rows if float(r["value"]) > 0)
    if not tm_rows or total <= 0:
        return '<div class="d1-empty">Belum ada data revenue produk &amp; material.</div>'

    prod_groups: dict[str, list[dict]] = {}
    for r in tm_rows:
        if float(r["value"]) <= 0:
            continue
        prod_groups.setdefault(str(r["produk"]), []).append(r)

    ordered_prods = sorted(
        prod_groups.items(),
        key=lambda kv: sum(float(x["value"]) for x in kv[1]),
        reverse=True,
    )

    sig_src = "|".join(f"{p}:{len(ms)}:{sum(float(x['value']) for x in ms):.1f}" for p, ms in ordered_prods)
    uid = hashlib.md5(sig_src.encode("utf-8")).hexdigest()[:8]
    root_id = f"d1-tm-{uid}-root"

    prod_weights = [(idx, sum(float(x["value"]) for x in mats)) for idx, (_, mats) in enumerate(ordered_prods)]
    outer_rects = _binary_treemap(prod_weights, 0.0, 0.0, 100.0, 100.0)

    def _family_for_prod(p_name: str, fallback_idx: int) -> tuple[str, str, str]:
        if p_name == "Tidak diketahui":
            return (UNKNOWN_SLICE_COLOR, "#64748B", "#94A3B8")
        if p_name == "Lainnya":
            return (OTHER_SLICE_COLOR, "#475569", "#64748B")
        if prod_family_map and p_name in prod_family_map:
            return prod_family_map[p_name]
        return PRODUCT_FAMILIES[fallback_idx % len(PRODUCT_FAMILIES)]

    radios_html = [
        f'<input type="radio" name="d1_tm_{uid}" id="{root_id}" class="d1-tm-radio" checked />'
    ]
    active_pill_decl = (
        "background: #EEF2FF; border-color: #4F46E5; color: #312E81; "
        "box-shadow: 0 1px 3px rgba(79, 70, 229, 0.12);"
    )
    wrap_sel = f"#d1-tm-wrap-{uid}"
    scoped_css = [
        f"{wrap_sel}:has(#{root_id}:checked) .d1-tm-path-root {{ display: flex; }}",
        f"{wrap_sel}:has(#{root_id}:checked) .d1-tm-leg-root {{ {active_pill_decl} }}",
        f"{wrap_sel}:has(#{root_id}:checked) .d1-tm-leg-root b {{ color: #312E81; }}",
        # Saat sedang drill-down (bukan root), sesuaikan posisi kuadran tooltip ke skala penuh 100%
        f'{wrap_sel}:not(:has(#{root_id}:checked)) .d1-tm-tile[data-zpos^="l-"] > .d1-tm-tip {{ left: 0; right: auto; transform: translateY(0); }}',
        f'{wrap_sel}:not(:has(#{root_id}:checked)) .d1-tm-tile[data-zpos^="r-"] > .d1-tm-tip {{ right: 0; left: auto; transform: translateY(0); }}',
        f'{wrap_sel}:not(:has(#{root_id}:checked)) .d1-tm-tile[data-zpos^="c-"] > .d1-tm-tip {{ left: 50%; right: auto; transform: translateX(-50%); }}',
        f'{wrap_sel}:not(:has(#{root_id}:checked)) .d1-tm-tile[data-zpos$="-up"] > .d1-tm-tip {{ bottom: calc(100% + 6px); top: auto; }}',
        f'{wrap_sel}:not(:has(#{root_id}:checked)) .d1-tm-tile[data-zpos$="-dn"] > .d1-tm-tip {{ top: calc(100% + 6px); bottom: auto; }}',
    ]

    pathbars_html = [
        f'<div class="d1-tm-path d1-tm-path-root">'
        f'  <div class="d1-tm-crumbs">'
        f'    <span class="d1-tm-crumb-cur">Semua Produk</span>'
        f'    <span class="d1-tm-crumb-meta">· {html.escape(fmt_rupiah_inline(total))}</span>'
        f'  </div>'
        f'  <span class="d1-tm-hint">Klik kotak produk untuk perbesar rincian bahan</span>'
        f'</div>'
    ]

    groups_html = []
    fam_pills = [
        f'<label for="{root_id}" class="d1-tm-leg-pill d1-tm-leg-root" title="Tampilkan seluruh produk">'
        f'  <span class="d1-tm-all-swatch"></span>'
        f'  <span>Semua <b>100%</b></span>'
        f'</label>'
    ]

    rect_by_pidx = {p_idx: (px_l, py_t, pw, ph) for p_idx, px_l, py_t, pw, ph in outer_rects}

    for p_idx, (p_name, mats) in enumerate(ordered_prods):
        p_id = f"d1-tm-{uid}-p{p_idx}"
        g_cls = f"d1-tm-g{p_idx}"
        radios_html.append(
            f'<input type="radio" name="d1_tm_{uid}" id="{p_id}" class="d1-tm-radio" />'
        )
        # Animasi spatial morphing ala Plotly: grup yang dipilih membesar mulus dari posisi aslinya ke 100% kanvas!
        scoped_css.extend([
            f"{wrap_sel}:has(#{p_id}:checked) .d1-tm-path-p{p_idx} {{ display: flex; }}",
            f"{wrap_sel}:has(#{p_id}:checked) .d1-tm-leg-p{p_idx} {{ {active_pill_decl} }}",
            f"{wrap_sel}:has(#{p_id}:checked) .d1-tm-leg-p{p_idx} b {{ color: #312E81; }}",
            f"{wrap_sel}:has(#{p_id}:checked) .d1-tm-group:not(.{g_cls}) {{ opacity: 0; pointer-events: none; transform: scale(0.96); z-index: 1; }}",
            f"{wrap_sel}:has(#{p_id}:checked) .{g_cls} {{ left: 0% !important; top: 0% !important; width: 100% !important; height: 100% !important; z-index: 20; padding: 2px; }}",
            f"{wrap_sel}:has(#{p_id}:checked) .{g_cls} .d1-tm-group-hdr-compact {{ max-height: 28px; padding: 4px 9px; opacity: 1; }}",
            f"{wrap_sel}:has(#{p_id}:checked) .{g_cls} .d1-tm-group-hdr {{ padding: 4px 9px 5px 9px; }}",
            f"{wrap_sel}:has(#{p_id}:checked) .{g_cls} .d1-tm-gh-ov {{ display: none; }}",
            f"{wrap_sel}:has(#{p_id}:checked) .{g_cls} .d1-tm-gh-zm {{ display: inline-flex; }}",
            f"{wrap_sel}:has(#{p_id}:checked) .{g_cls} .d1-tm-group-hdr > .d1-tm-tip {{ display: none; }}",
            f"{wrap_sel}:has(#{p_id}:checked) .{g_cls} .d1-tm-hit-in {{ display: none; }}",
            f"{wrap_sel}:has(#{p_id}:checked) .{g_cls} .d1-tm-hit-out {{ display: block; }}",
            f"{wrap_sel}:has(#{p_id}:checked) .{g_cls} .d1-tm-ov-txt {{ display: none; }}",
            f"{wrap_sel}:has(#{p_id}:checked) .{g_cls} .d1-tm-zm-txt {{ display: flex; }}",
            f"{wrap_sel}:has(#{p_id}:checked) .{g_cls} .d1-tm-cta-in {{ display: none; }}",
            f"{wrap_sel}:has(#{p_id}:checked) .{g_cls} .d1-tm-cta-out {{ display: block; }}",
        ])

        mats_sorted = sorted(mats, key=lambda x: float(x["value"]), reverse=True)
        p_sum = sum(float(x["value"]) for x in mats_sorted)
        p_pct = p_sum / total * 100.0
        p_pct_str = fmt_product_pct(p_pct)
        donut_col, base_col, light_col = _family_for_prod(p_name, p_idx)
        hdr_col = _lerp_hex(base_col, "#1E1B4B", 0.12)
        n_mats = len(mats_sorted)

        pathbars_html.append(
            f'<div class="d1-tm-path d1-tm-path-p{p_idx}">'
            f'  <div class="d1-tm-crumbs">'
            f'    <label for="{root_id}" class="d1-tm-crumb-link">Semua Produk</label>'
            f'    <span class="d1-tm-crumb-sep">/</span>'
            f'    <span class="d1-tm-crumb-cur">'
            f'      <span class="d1-dot" style="background:{donut_col};"></span>'
            f'      {html.escape(p_name)}'
            f'    </span>'
            f'    <span class="d1-tm-crumb-meta">· {html.escape(fmt_rupiah_inline(p_sum))} ({html.escape(p_pct_str)} total)</span>'
            f'  </div>'
            f'  <label for="{root_id}" class="d1-tm-back-btn">← Kembali</label>'
            f'</div>'
        )

        fam_pills.append(
            f'<label for="{p_id}" class="d1-tm-leg-pill d1-tm-leg-p{p_idx}" '
            f'title="Klik untuk memperbesar rincian bahan {html.escape(p_name)}">'
            f'  <span class="d1-dot" style="background:{donut_col};"></span>'
            f'  <span>{html.escape(p_name)} <b>{html.escape(p_pct_str)}</b></span>'
            f'</label>'
        )

        px_l, py_t, pw, ph = rect_by_pidx[p_idx]
        show_group_hdr = (pw >= 16.0) and (ph >= 18.0)
        sub_weights = [(m_i, float(m["value"])) for m_i, m in enumerate(mats_sorted)]
        inner_rects = _binary_treemap(sub_weights, 0.0, 0.0, 100.0, 100.0)

        top_m_name = str(mats_sorted[0]["material"])
        hdr_pos_cls = _tm_tip_pos_cls(px_l + pw * 0.5, py_t, py_t + 8.0)
        hdr_compact_cls = "" if show_group_hdr else " d1-tm-group-hdr-compact"
        group_hdr_html = (
            f'<div class="d1-tm-group-hdr{hdr_compact_cls}">'
            f'  <label for="{p_id}" class="d1-tm-hit-in"></label>'
            f'  <label for="{root_id}" class="d1-tm-hit-out"></label>'
            f'  <span class="d1-tm-gh-name">{html.escape(p_name)}</span>'
            f'  <span class="d1-tm-gh-pct d1-tm-gh-ov">{html.escape(p_pct_str)}</span>'
            f'  <span class="d1-tm-gh-pct d1-tm-gh-zm">{html.escape(fmt_rupiah_inline(p_sum))} · ← Kembali</span>'
            f'  <span class="d1-tm-tip {hdr_pos_cls}">'
            f'    <span class="d1-tm-tip-head">'
            f'      <span class="d1-dot" style="background:{donut_col};"></span>'
            f'      <span>{html.escape(p_name)} ({n_mats} jenis bahan)</span>'
            f'    </span>'
            f'    <span class="d1-tm-tip-row"><span>Total Omzet:</span><b>{html.escape(fmt_rupiah_inline(p_sum))}</b></span>'
            f'    <span class="d1-tm-tip-row"><span>Porsi Total Revenue:</span><b>{html.escape(p_pct_str)}</b></span>'
            f'    <span class="d1-tm-tip-row"><span>Bahan Utama:</span><b>{html.escape(top_m_name)}</b></span>'
            f'    <span class="d1-tm-tip-cta d1-tm-cta-in">Klik untuk perbesar rincian bahan ↗</span>'
            f'  </span>'
            f'</div>'
        )

        tiles_html = []
        eff_ph = max(2.0, ph - 7.0) if show_group_hdr else ph
        for m_i, rx, ry, rw, rh in inner_rects:
            m_row = mats_sorted[m_i]
            m_name = str(m_row["material"])
            val = float(m_row["value"])
            pct_tot = val / total * 100.0
            pct_in_prod = (val / p_sum * 100.0) if p_sum > 0 else 0.0
            t_shade = 0.0 if n_mats <= 1 else (m_i / max(n_mats - 1, 1))
            c_top = _lerp_hex(light_col, base_col, max(0.0, 0.35 - t_shade * 0.3))
            c_bot = _lerp_hex(base_col, light_col, t_shade * 0.75)
            bg_grad = f"linear-gradient(145deg, {c_top} 0%, {c_bot} 100%)"

            rp_full = fmt_rupiah_inline(val)
            rp_short = fmt_rupiah_kpi(val)
            pct_tot_str = fmt_product_pct(pct_tot)
            pct_prod_str = fmt_product_pct(pct_in_prod)

            # Teks ringkas saat mode Overview (hanya muncul bila ruang benar-benar lega agar tidak pusing)
            eff_w = pw * (rw / 100.0)
            eff_h = eff_ph * (rh / 100.0)
            if show_group_hdr:
                if eff_w >= 14.0 and eff_h >= 14.0:
                    ov_txt = (
                        f'<div class="d1-tm-prod">{html.escape(m_name)}</div>'
                        f'<div class="d1-tm-val">{html.escape(rp_short)} · {html.escape(pct_tot_str)}</div>'
                    )
                elif eff_w >= 9.5 and eff_h >= 11.5:
                    ov_txt = (
                        f'<div class="d1-tm-prod">{html.escape(m_name)}</div>'
                        f'<div class="d1-tm-val">{html.escape(pct_tot_str)}</div>'
                    )
                elif eff_w >= 8.5 and eff_h >= 7.5:
                    ov_txt = f'<div class="d1-tm-prod">{html.escape(m_name)}</div>'
                elif eff_w >= 5.0 and eff_h >= 7.5:
                    ov_txt = f'<div class="d1-tm-val">{html.escape(pct_tot_str)}</div>'
                else:
                    ov_txt = ""
            else:
                if eff_w >= 10.0 and eff_h >= 13.0:
                    ov_txt = (
                        f'<div class="d1-tm-prod">{html.escape(p_name)}</div>'
                        f'<div class="d1-tm-val">{html.escape(pct_tot_str)}</div>'
                    )
                elif eff_w >= 5.0 and eff_h >= 7.5:
                    ov_txt = f'<div class="d1-tm-val">{html.escape(pct_tot_str)}</div>'
                else:
                    ov_txt = ""

            # Teks lengkap saat produk diperbesar 100% (muncul dengan animasi halus)
            if rw >= 22.0 and rh >= 24.0:
                zm_txt = (
                    f'<div class="d1-tm-prod">{html.escape(m_name)}</div>'
                    f'<div class="d1-tm-mat">{html.escape(rp_full)}</div>'
                    f'<div class="d1-tm-val">{html.escape(pct_prod_str)} di {html.escape(p_name)} · {html.escape(pct_tot_str)} total</div>'
                )
            elif rw >= 13.0 and rh >= 15.0:
                zm_txt = (
                    f'<div class="d1-tm-prod">{html.escape(m_name)}</div>'
                    f'<div class="d1-tm-val">{html.escape(rp_short)} · {html.escape(pct_prod_str)}</div>'
                )
            elif rw >= 8.0 and rh >= 10.0:
                zm_txt = (
                    f'<div class="d1-tm-prod">{html.escape(m_name)}</div>'
                    f'<div class="d1-tm-val">{html.escape(pct_prod_str)}</div>'
                )
            elif rw >= 4.5 and rh >= 7.0:
                zm_txt = f'<div class="d1-tm-val">{html.escape(pct_prod_str)}</div>'
            else:
                zm_txt = ""

            gx_c = px_l + pw * ((rx + rw * 0.5) / 100.0)
            gy_t = py_t + (7.0 if show_group_hdr else 0.0) + eff_ph * (ry / 100.0)
            gy_b = py_t + (7.0 if show_group_hdr else 0.0) + eff_ph * ((ry + rh) / 100.0)
            pos_cls = _tm_tip_pos_cls(gx_c, gy_t, gy_b)
            zpos = _tm_zpos_attr(rx + rw * 0.5, 9.0 + 0.91 * ry, 9.0 + 0.91 * (ry + rh))

            tiles_html.append(
                f'<div class="d1-tm-tile" data-zpos="{zpos}" '
                f'style="left:{rx:.2f}%;top:{ry:.2f}%;width:{rw:.2f}%;height:{rh:.2f}%;">'
                f'  <label for="{p_id}" class="d1-tm-hit-in"></label>'
                f'  <label for="{root_id}" class="d1-tm-hit-out"></label>'
                f'  <div class="d1-tm-inner" style="background:{bg_grad};">'
                f'    <div class="d1-tm-ov-txt">{ov_txt}</div>'
                f'    <div class="d1-tm-zm-txt">{zm_txt}</div>'
                f'  </div>'
                f'  <span class="d1-tm-tip {pos_cls}">'
                f'    <span class="d1-tm-tip-head">'
                f'      <span class="d1-dot" style="background:{donut_col};"></span>'
                f'      <span>{html.escape(p_name)} → {html.escape(m_name)}</span>'
                f'    </span>'
                f'    <span class="d1-tm-tip-row"><span>Revenue:</span><b>{html.escape(rp_full)}</b></span>'
                f'    <span class="d1-tm-tip-row"><span>Porsi di {html.escape(p_name)}:</span><b>{html.escape(pct_prod_str)}</b></span>'
                f'    <span class="d1-tm-tip-row"><span>Porsi Total Revenue:</span><b>{html.escape(pct_tot_str)}</b></span>'
                f'    <span class="d1-tm-tip-cta d1-tm-cta-in">Klik untuk perbesar {html.escape(p_name)} ↗</span>'
                f'    <span class="d1-tm-tip-cta d1-tm-cta-out">Klik untuk kembali ke Semua Produk ↩</span>'
                f'  </span>'
                f'</div>'
            )

        groups_html.append(
            f'<div class="d1-tm-group {g_cls}" style="left:{px_l:.2f}%;top:{py_t:.2f}%;width:{pw:.2f}%;height:{ph:.2f}%;">'
            f'  <div class="d1-tm-group-frame" style="background:{hdr_col};">'
            f'    {group_hdr_html}'
            f'    <div class="d1-tm-subcanvas">{"".join(tiles_html)}</div>'
            f'  </div>'
            f'</div>'
        )

    return f"""
    <div class="d1-tm-wrap" id="d1-tm-wrap-{uid}">
      <style>{' '.join(scoped_css)}</style>
      {''.join(radios_html)}
      <div class="d1-tm-pathbar">
        {''.join(pathbars_html)}
      </div>
      <div class="d1-tm-canvas">
        <div class="d1-tm-stage d1-tm-view-root">
          {''.join(groups_html)}
        </div>
      </div>
      <div class="d1-tm-legend">
        {''.join(fam_pills)}
      </div>
    </div>
    """


def build_dashboard1_html(
    cmp: dict,
    trend: list[dict],
    yearly: list[dict],
    prod_qty: list[dict],
    treemap_rows: list[dict],
    teknik_orders: list[dict],
    current_year: int | None = None,
    monthly_orders: list[dict] | None = None,
    last_updated: datetime | pd.Timestamp | None = None,
    latest_order_date: date | datetime | pd.Timestamp | None = None,
) -> str:
    """Rakit keseluruhan tata letak kartu KPI, 5 visualisasi, insight bisnis, serta stylesheet CSS
    Dashboard 1 (template HTML/CSS ini dirancang ulang dengan bantuan Gen AI agar tampil modern
    dan konsisten saat diintegrasikan ke dalam Web OMS utama)."""
    if current_year is None:
        current_year = int(pd.Timestamp.today().year)

    resolved_monthly_orders = list(monthly_orders) if monthly_orders is not None else []
    cur = cmp["current"]
    chg = cmp["change_pct"]
    prev_tip = f"Pembanding: {cmp['previous_start']:%d/%m/%Y} – {cmp['previous_end']:%d/%m/%Y}"
    insights = compute_dashboard1_insights(
        trend=trend,
        yearly=yearly,
        prod_qty=prod_qty,
        treemap_rows=treemap_rows,
        teknik_orders=teknik_orders,
        current_year=current_year,
        monthly_orders=resolved_monthly_orders,
    )

    # Ikon SVG untuk 4 kartu KPI Dashboard 1
    ico_orders = (
        '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#3B82F6" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M6 7h12l1 13H5L6 7z"/><path d="M9 7V5a3 3 0 0 1 6 0v2"/>'
        '</svg>'
    )
    ico_rev = (
        '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#0EA5E9" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        '<rect x="2" y="6" width="20" height="12" rx="2.5"/><circle cx="12" cy="12" r="2.5"/>'
        '<path d="M6 12h.01M18 12h.01"/>'
        '</svg>'
    )
    ico_qty = (
        '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#10B981" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M12 2L2 7l10 5 10-5-10-5z"/><path d="M2 17l10 5 10-5"/><path d="M2 12l10 5 10-5"/>'
        '</svg>'
    )
    ico_avg = (
        '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#9333EA" '
        'stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">'
        '<polyline points="22 7 13.5 15.5 8.5 10.5 2 17"/><polyline points="16 7 22 7 22 13"/>'
        '</svg>'
    )

    n_ord = int(cur["total_pesanan"])
    n_qty = int(cur["total_quantity"])
    tot_rev = float(cur["total_revenue"])
    pcs_per_order = f"~{fmt_angka(n_qty / n_ord)} pcs/pesanan" if n_ord > 0 else "volume produksi"
    rp_per_pcs = f"~{fmt_rupiah_kpi(tot_rev / n_qty)}/pcs" if n_qty > 0 else "nilai / pesanan"

    # ---- Panel Baris 1 Kiri: Tren Penjualan ----
    periods = [p["period"] for p in trend]
    trend_sub = f"Nilai penjualan bulanan ({_period_range_text(periods)})"
    active_months = sum(1 for p in trend if float(p["value"]) > 0)
    avg_month_rev = (tot_rev / len(trend)) if trend else 0.0
    trend_svg = _build_full_trend_svg(trend)
    trend_ins_html = _render_insight_box(insights["trend"])

    # ---- Panel Baris 1 Kanan: Volume Pesanan (Toggle Bulanan | Tahunan) ----
    # Hitung jumlah tahun unik aktif pada data:
    # - Jika tahun unik == 1 -> default otomatis ke "Bulanan"
    # - Jika tahun unik > 1  -> default otomatis ke "Tahunan" (tetap dapat diklik manual kapan saja)
    active_years = {
        str(x["period"]).split("-")[0]
        for x in yearly
        if float(x.get("value", 0)) > 0
    } | {
        str(x["period"]).split("-")[0]
        for x in resolved_monthly_orders
        if float(x.get("value", 0)) > 0
    }
    if not active_years:
        active_years = {
            str(x["period"]).split("-")[0] for x in yearly if x.get("period")
        } | {
            str(x["period"]).split("-")[0] for x in resolved_monthly_orders if x.get("period")
        }
    n_unique_years = len(active_years)
    default_orders_monthly = n_unique_years == 1

    ord_sig = (
        f"ny={n_unique_years}|"
        + ",".join(f"{x['period']}:{x['value']}" for x in yearly)
        + "|"
        + ",".join(f"{x['period']}:{x['value']}" for x in resolved_monthly_orders)
    )
    ord_uid = hashlib.md5(ord_sig.encode("utf-8")).hexdigest()[:8]
    mo_radio_id = f"d1-ord-mo-{ord_uid}"
    yr_radio_id = f"d1-ord-yr-{ord_uid}"
    mo_checked = " checked" if default_orders_monthly else ""
    yr_checked = "" if default_orders_monthly else " checked"

    mo_periods = [str(x["period"]) for x in resolved_monthly_orders]
    mo_sub = (
        f"Rekap pesanan unik bulanan ({_period_range_text(mo_periods)})"
        if mo_periods
        else "Rekap pesanan unik bulanan"
    )
    mo_active_cnt = sum(1 for x in resolved_monthly_orders if int(x["value"]) > 0)
    mo_avg_txt = _orders_avg_label([int(x["value"]) for x in resolved_monthly_orders], "bln")
    mo_avg_badge = (
        f'<span class="d1-avg-pill"><span class="d1-avg-dash"></span><span>{html.escape(mo_avg_txt)}</span></span>'
        if mo_avg_txt else ""
    )
    mo_meta_badge = (
        f'<span class="d1-ord-meta-pill">{mo_active_cnt} bln aktif</span>'
        if resolved_monthly_orders
        else ""
    )
    monthly_orders_svg = _build_monthly_orders_svg(resolved_monthly_orders)
    monthly_orders_ins_html = _render_insight_box(insights["monthly_orders"])

    if yearly:
        y_first, y_last = yearly[0]["period"], yearly[-1]["period"]
        yr_sub = f"Rekap pesanan unik tahunan ({y_first} — {y_last})" if y_first != y_last else f"Tahun {y_first}"
        has_ongoing_yr = str(y_last) == str(current_year)
    else:
        yr_sub = "Rekap pesanan unik tahunan"
        has_ongoing_yr = False

    yr_avg_txt = _orders_avg_label([int(x["value"]) for x in yearly], "thn")
    yr_avg_badge = (
        f'<span class="d1-avg-pill"><span class="d1-avg-dash"></span><span>{html.escape(yr_avg_txt)}</span></span>'
        if yr_avg_txt else ""
    )
    ongoing_badge = (
        f'<span class="d1-ongoing-pill">* {current_year} berjalan</span>'
        if has_ongoing_yr else ""
    )
    yearly_svg = _build_yearly_orders_svg(yearly, current_year=current_year)
    yearly_ins_html = _render_insight_box(insights["yearly"])

    # ---- Panel Baris 2: 3 Kartu Komposisi ----
    # Sinkronkan identitas warna Produk antara Donut Quantity (kiri) dan Treemap Revenue (tengah)
    # agar satu produk yang sama tidak pernah berganti warna di dua grafik bersebelahan.
    prod_family_map: dict[str, tuple[str, str, str]] = {}
    fam_cursor = 0
    for item in prod_qty:
        lbl = str(item["label"])
        if float(item["value"]) <= 0 or lbl in ("Lainnya", "Tidak diketahui"):
            continue
        if lbl not in prod_family_map:
            prod_family_map[lbl] = PRODUCT_FAMILIES[fam_cursor % len(PRODUCT_FAMILIES)]
            fam_cursor += 1

    tm_prod_totals: dict[str, float] = {}
    for r in treemap_rows:
        v = float(r["value"])
        if v > 0:
            p_nm = str(r["produk"])
            tm_prod_totals[p_nm] = tm_prod_totals.get(p_nm, 0.0) + v
    for p_nm, _ in sorted(tm_prod_totals.items(), key=lambda kv: kv[1], reverse=True):
        if p_nm in ("Lainnya", "Tidak diketahui"):
            continue
        if p_nm not in prod_family_map:
            prod_family_map[p_nm] = PRODUCT_FAMILIES[fam_cursor % len(PRODUCT_FAMILIES)]
            fam_cursor += 1

    prod_donut_color_map = {k: v[0] for k, v in prod_family_map.items()}
    prod_donut_html = _build_share_donut_html(
        prod_qty,
        unit_label="pcs",
        center_sub="TOTAL PCS",
        palette=[fam[0] for fam in PRODUCT_FAMILIES],
        color_map=prod_donut_color_map,
    )
    prod_ins_html = _render_insight_box(insights["produk_qty"])
    prod_valid = [x for x in prod_qty if float(x["value"]) > 0]
    if prod_valid:
        p_tot_q = sum(float(x["value"]) for x in prod_valid)
        top_prod_badge = f"Top: {prod_valid[0]['label']} · {float(prod_valid[0]['value']) / p_tot_q * 100.0:.0f}%"
        if len(top_prod_badge) > 26:
            top_prod_badge = top_prod_badge[:24] + "…"
    else:
        top_prod_badge = "Top: -"

    treemap_html = _build_treemap_html(treemap_rows, prod_family_map=prod_family_map)
    tm_ins_html = _render_insight_box(insights["treemap"])
    if treemap_rows:
        best_tm = max(treemap_rows, key=lambda r: float(r["value"]))
        top_tm_badge = f"Top: {best_tm['produk']} · {best_tm['material']}"
        if len(top_tm_badge) > 34:
            top_tm_badge = top_tm_badge[:32] + "…"
    else:
        top_tm_badge = "Top: -"

    teknik_donut_html = _build_share_donut_html(
        teknik_orders,
        unit_label="pesanan",
        center_sub="SETUP TEKNIK",
        palette=TEKNIK_PALETTE,
    )
    teknik_ins_html = _render_insight_box(insights["teknik"])
    tek_valid = [x for x in teknik_orders if float(x["value"]) > 0]
    if tek_valid:
        t_tot_o = sum(float(x["value"]) for x in tek_valid)
        top_tek_badge = f"Top: {tek_valid[0]['label']} · {float(tek_valid[0]['value']) / t_tot_o * 100.0:.0f}%"
        if len(top_tek_badge) > 26:
            top_tek_badge = top_tek_badge[:24] + "…"
    else:
        top_tek_badge = "Top: -"

    update_bar_html = _build_last_update_html(last_updated, latest_order_date)

    return f"""
<style>
  @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');

  .d1-root, .d1-root * {{
    box-sizing: border-box;
    font-family: 'Plus Jakarta Sans', 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
  }}

  .d1-root {{
    background: #F6F8FC;
    color: #0F172A;
    padding: 4px 2px 12px 2px;
    border-radius: 18px;
    width: 100%;
  }}

  .d1-card {{
    background: #FFFFFF;
    border: 1px solid #E8EEF6;
    border-radius: 16px;
    box-shadow: 0 2px 10px rgba(15, 23, 42, 0.028);
    transition: box-shadow 0.2s ease;
  }}
  .d1-card:hover {{
    box-shadow: 0 6px 18px rgba(15, 23, 42, 0.05);
  }}

  /* Strip Informasi Last Update Data */
  .d1-update-bar {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: flex-end;
    gap: 6px 10px;
    font-size: 11.5px;
    color: #64748B;
    margin: 0 2px 10px 2px;
  }}
  .d1-upd-ico {{
    display: inline-flex;
    color: #312E81;
  }}
  .d1-upd-item {{
    display: inline-flex;
    align-items: center;
    gap: 5px;
  }}
  .d1-upd-item b {{
    color: #0F172A;
    font-weight: 700;
  }}
  .d1-upd-dot {{
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: #10B981;
    box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.18);
  }}
  .d1-upd-sep {{
    color: #CBD5E1;
  }}

  /* 4 Kartu KPI */
  .d1-kpi-grid {{
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 14px;
    margin-bottom: 16px;
  }}
  @media (max-width: 960px) {{
    .d1-kpi-grid {{
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }}
  }}
  @media (max-width: 480px) {{
    .d1-kpi-grid {{
      grid-template-columns: 1fr;
    }}
  }}

  .d1-kpi-card {{
    padding: 16px 18px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    min-height: 122px;
  }}
  .d1-kpi-top {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 10px;
  }}
  .d1-kpi-title {{
    font-size: 12.5px;
    font-weight: 500;
    color: #64748B;
  }}
  .d1-kpi-icon {{
    width: 32px;
    height: 32px;
    border-radius: 10px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }}
  .d1-kpi-val {{
    font-size: 23px;
    font-weight: 800;
    color: #0F172A;
    letter-spacing: -0.025em;
    line-height: 1.2;
    margin-bottom: 10px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .d1-kpi-unit {{
    font-size: 13.5px;
    font-weight: 600;
    color: #94A3B8;
    margin-left: 2px;
  }}
  .d1-kpi-foot {{
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 11.5px;
    flex-wrap: nowrap;
  }}
  .d1-delta {{
    font-weight: 700;
    white-space: nowrap;
  }}
  .d1-delta-up {{ color: #10B981; }}
  .d1-delta-down {{ color: #EF4444; }}
  .d1-delta-indigo {{ color: #3730A3; }}
  .d1-delta-neutral {{ color: #94A3B8; }}
  .d1-kpi-desc {{
    color: #94A3B8;
    font-weight: 500;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}

  /* Baris 1: Tren Bulanan & Pesanan Tahunan */
  .d1-row1-grid {{
    display: grid;
    grid-template-columns: minmax(0, 1.75fr) minmax(0, 1fr);
    gap: 16px;
    margin-bottom: 16px;
    align-items: stretch;
  }}
  @media (max-width: 960px) {{
    .d1-row1-grid {{
      grid-template-columns: 1fr;
    }}
  }}

  /* Baris 2: 3 Kartu Komposisi */
  .d1-row2-grid {{
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1.38fr) minmax(0, 1fr);
    gap: 16px;
    margin-bottom: 12px;
    align-items: stretch;
  }}
  @media (max-width: 1100px) {{
    .d1-row2-grid {{
      grid-template-columns: 1fr;
    }}
  }}

  .d1-panel {{
    padding: 18px 20px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
  }}
  .d1-panel-head {{
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
  }}
  .d1-h-title {{
    font-size: 15.5px;
    font-weight: 800;
    color: #0F172A;
    margin: 0 0 3px 0;
    letter-spacing: -0.015em;
  }}
  .d1-h-sub {{
    font-size: 12px;
    font-weight: 500;
    color: #94A3B8;
    margin: 0;
  }}
  .d1-divider {{
    height: 1px;
    background: #F1F5F9;
    margin: 12px 0;
    width: 100%;
  }}

  .d1-summary-bar {{
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 4px;
    flex-wrap: wrap;
  }}
  .d1-summary-bar-between {{
    justify-content: space-between;
    align-items: center;
    gap: 8px;
  }}
  .d1-summary-left {{
    display: inline-flex;
    align-items: center;
    gap: 7px;
    flex-wrap: wrap;
    min-width: 0;
  }}
  .d1-summary-right {{
    display: inline-flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
    flex-shrink: 0;
  }}
  .d1-cyan-dot {{
    width: 9px;
    height: 9px;
    border-radius: 50%;
    background: #38BDF8;
    display: inline-block;
    flex-shrink: 0;
  }}
  .d1-sum-lbl {{
    font-size: 12px;
    font-weight: 500;
    color: #64748B;
  }}
  .d1-sum-val {{
    font-size: 13px;
    font-weight: 800;
    color: #0F172A;
  }}
  .d1-badge-soft {{
    background: #EFF6FF;
    border: 1px solid #DBEAFE;
    color: #1E3A8A;
    font-size: 11px;
    font-weight: 700;
    padding: 4px 10px;
    border-radius: 8px;
    white-space: nowrap;
  }}
  .d1-avg-pill,
  .d1-ongoing-pill,
  .d1-ord-meta-pill {{
    display: inline-flex;
    align-items: center;
    gap: 5px;
    height: 23px;
    padding: 0 9px;
    font-size: 10.5px;
    font-weight: 700;
    line-height: 1;
    border-radius: 999px;
    white-space: nowrap;
  }}
  .d1-avg-pill {{
    background: #FFFBEB;
    border: 1px solid #FCD34D;
    color: #92400E;
  }}
  .d1-avg-dash {{
    width: 12px;
    height: 0;
    border-top: 1.8px dashed #D97706;
    display: inline-block;
    flex-shrink: 0;
  }}
  .d1-ongoing-pill {{
    background: #FFFBEB;
    border: 1px solid #FDE68A;
    color: #B45309;
  }}
  .d1-ord-meta-pill {{
    background: #EFF6FF;
    border: 1px solid #DBEAFE;
    color: #1E3A8A;
  }}

  /* Segmented Radio Toggle Pojok Kartu: Bulanan | Tahunan */
  @keyframes d1OrdFadeIn {{
    from {{ opacity: 0; transform: translateY(2px); }}
    to {{ opacity: 1; transform: translateY(0); }}
  }}
  .d1-ord-panel {{
    position: relative;
    justify-content: flex-start;
  }}
  .d1-ord-radio {{
    position: absolute;
    opacity: 0;
    pointer-events: none;
    width: 0;
    height: 0;
  }}
  .d1-panel-head-orders {{
    flex-wrap: nowrap;
    align-items: flex-start;
  }}
  @media (max-width: 420px) {{
    .d1-panel-head-orders {{
      flex-wrap: wrap;
    }}
  }}
  .d1-ord-head-mo,
  .d1-ord-head-yr {{
    display: none;
    min-width: 0;
    flex: 1;
  }}
  .d1-ord-view {{
    display: none;
    flex-direction: column;
    justify-content: space-between;
    flex: 1;
    animation: d1OrdFadeIn 0.2s ease;
  }}
  .d1-seg-wrap {{
    background: #F1F5F9;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
    padding: 2.5px;
    display: inline-flex;
    align-items: center;
    gap: 2px;
    flex-shrink: 0;
    box-shadow: inset 0 1px 2px rgba(15, 23, 42, 0.03);
  }}
  .d1-seg-btn {{
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 4.5px 9.5px;
    font-size: 11px;
    font-weight: 600;
    line-height: 1.2;
    color: #64748B;
    border-radius: 7.5px;
    cursor: pointer;
    user-select: none;
    white-space: nowrap;
    transition: background 0.16s ease, color 0.16s ease, box-shadow 0.16s ease;
  }}
  .d1-seg-btn:hover {{
    color: #1E293B;
    background: rgba(255, 255, 255, 0.6);
  }}
  .d1-seg-dot {{
    width: 5.5px;
    height: 5.5px;
    border-radius: 50%;
    background: #CBD5E1;
    flex-shrink: 0;
    transition: background 0.16s ease, box-shadow 0.16s ease;
  }}
  .d1-ord-mode-mo:checked ~ .d1-panel-head .d1-ord-head-mo,
  .d1-ord-mode-yr:checked ~ .d1-panel-head .d1-ord-head-yr {{
    display: block;
  }}
  .d1-ord-mode-mo:checked ~ .d1-ord-view-mo,
  .d1-ord-mode-yr:checked ~ .d1-ord-view-yr {{
    display: flex;
  }}
  .d1-ord-mode-mo:checked ~ .d1-panel-head .d1-seg-btn-mo,
  .d1-ord-mode-yr:checked ~ .d1-panel-head .d1-seg-btn-yr {{
    background: #FFFFFF;
    color: #312E81;
    font-weight: 700;
    box-shadow: 0 1px 3px rgba(49, 46, 129, 0.12), 0 0 0 1px rgba(199, 210, 254, 0.75);
  }}
  .d1-ord-mode-mo:checked ~ .d1-panel-head .d1-seg-btn-mo .d1-seg-dot,
  .d1-ord-mode-yr:checked ~ .d1-panel-head .d1-seg-btn-yr .d1-seg-dot {{
    background: #4F46E5;
    box-shadow: 0 0 0 2px #E0E7FF;
  }}

  /* SVG Interactivity */
  .d1-svg {{
    width: 100%;
    max-height: 250px;
    height: auto;
    display: block;
    overflow: visible;
  }}
  .d1-pt-group {{
    cursor: pointer;
  }}
  .d1-pt-dot-hoveronly {{
    opacity: 0;
    transition: opacity 0.14s ease;
  }}
  .d1-pt-hover-ring {{
    transition: fill-opacity 0.14s ease;
  }}
  .d1-pt-group:hover .d1-pt-dot-hoveronly {{
    opacity: 1;
  }}
  .d1-pt-group:hover .d1-pt-hover-ring {{
    fill-opacity: 0.15;
  }}
  .d1-pt-group:hover .d1-hover-guide {{
    opacity: 0.7;
  }}
  .d1-pt-callout {{
    opacity: 0;
    pointer-events: none;
    transition: opacity 0.15s ease;
  }}
  .d1-pt-group:hover .d1-pt-callout {{
    opacity: 1 !important;
  }}
  .d1-yr-bar-hover {{
    opacity: 0;
    transition: opacity 0.15s ease;
  }}
  .d1-pt-group:hover .d1-yr-bar-hover {{
    opacity: 0.14;
  }}
  .d1-mo-slot-hover {{
    fill-opacity: 0;
    transition: fill-opacity 0.14s ease;
  }}
  .d1-pt-group:hover .d1-mo-slot-hover {{
    fill-opacity: 0.05;
  }}

  /* Donut Bersih & Tenang Tanpa Progress Bar (Ramah Admin/Owner UMKM) */
  .d1-donut-cluster {{
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 12px;
    width: 100%;
    margin: auto 0;
  }}
  .d1-donut-wrap {{
    position: relative;
    width: 174px;
    height: 174px;
    margin: 0 auto;
    display: flex;
    align-items: center;
    justify-content: center;
  }}
  .d1-donut-svg {{
    width: 100%;
    height: 100%;
    display: block;
    overflow: visible;
  }}
  .d1-donut-seg {{
    transform-box: view-box;
    transform-origin: 50% 50%;
    transition: transform 0.2s cubic-bezier(0.22, 1, 0.36, 1), opacity 0.18s ease;
    cursor: pointer;
  }}
  .d1-donut-center {{
    position: absolute;
    inset: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    pointer-events: none;
  }}
  .d1-donut-center-default {{
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    transition: opacity 0.16s ease;
  }}
  .d1-donut-center-item {{
    position: absolute;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    text-align: center;
    max-width: 88px;
    opacity: 0;
    transition: opacity 0.16s ease;
  }}
  .d1-donut-hover-pct {{
    font-size: 18px;
    font-weight: 800;
    line-height: 1.05;
  }}
  .d1-donut-hover-name {{
    font-size: 9.8px;
    font-weight: 700;
    color: #0F172A;
    margin-top: 2px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    max-width: 86px;
  }}
  .d1-donut-hover-val {{
    font-size: 9px;
    font-weight: 600;
    color: #64748B;
    margin-top: 1px;
    white-space: nowrap;
  }}
  .d1-donut-num {{
    font-size: 22px;
    font-weight: 800;
    color: #0F172A;
    line-height: 1.05;
    letter-spacing: -0.02em;
  }}
  .d1-donut-lbl {{
    font-size: 8.8px;
    font-weight: 700;
    color: #94A3B8;
    letter-spacing: 0.08em;
    margin-top: 2px;
  }}
  .d1-donut-top-pill {{
    margin-top: 4px;
    font-size: 9.2px;
    font-weight: 800;
    color: #312E81;
    background: #EEF2FF;
    border: 1px solid #C7D2FE;
    padding: 1px 7px;
    border-radius: 999px;
  }}

  .d1-share-list {{
    width: 100%;
    max-width: 380px;
    margin: 0 auto;
    display: flex;
    flex-direction: column;
    gap: 5px;
  }}
  .d1-share-row {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 6px 11px;
    border-radius: 9px;
    background: #F8FAFC;
    border: 1px solid #EEF2F7;
    font-size: 11.5px;
    cursor: pointer;
    transition: opacity 0.16s ease, background 0.16s ease, border-color 0.16s ease, box-shadow 0.16s ease;
  }}
  .d1-share-row-top {{
    background: #F5F7FF;
    border-color: #DBE4FF;
  }}
  .d1-share-left {{
    display: inline-flex;
    align-items: center;
    gap: 7px;
    min-width: 0;
  }}
  .d1-dot {{
    width: 10px;
    height: 10px;
    border-radius: 3px;
    flex-shrink: 0;
    box-shadow: inset 0 0 0 1px rgba(15, 23, 42, 0.12);
  }}

  /* Cross-highlight lembut irisan donut <-> baris legend */
  .d1-donut-cluster:has([data-seg]:hover) .d1-donut-seg {{
    opacity: 0.44;
  }}
  .d1-donut-cluster:has([data-seg]:hover) .d1-share-row {{
    opacity: 0.58;
  }}
  .d1-donut-cluster:has([data-seg]:hover) .d1-donut-center-default {{
    opacity: 0;
  }}
  .d1-donut-cluster:has([data-seg="0"]:hover) .d1-donut-seg[data-seg="0"],
  .d1-donut-cluster:has([data-seg="1"]:hover) .d1-donut-seg[data-seg="1"],
  .d1-donut-cluster:has([data-seg="2"]:hover) .d1-donut-seg[data-seg="2"],
  .d1-donut-cluster:has([data-seg="3"]:hover) .d1-donut-seg[data-seg="3"],
  .d1-donut-cluster:has([data-seg="4"]:hover) .d1-donut-seg[data-seg="4"],
  .d1-donut-cluster:has([data-seg="5"]:hover) .d1-donut-seg[data-seg="5"],
  .d1-donut-cluster:has([data-seg="6"]:hover) .d1-donut-seg[data-seg="6"],
  .d1-donut-cluster:has([data-seg="7"]:hover) .d1-donut-seg[data-seg="7"] {{
    opacity: 1;
    transform: scale(1.032);
  }}
  .d1-donut-cluster:has([data-seg="0"]:hover) .d1-share-row[data-seg="0"],
  .d1-donut-cluster:has([data-seg="1"]:hover) .d1-share-row[data-seg="1"],
  .d1-donut-cluster:has([data-seg="2"]:hover) .d1-share-row[data-seg="2"],
  .d1-donut-cluster:has([data-seg="3"]:hover) .d1-share-row[data-seg="3"],
  .d1-donut-cluster:has([data-seg="4"]:hover) .d1-share-row[data-seg="4"],
  .d1-donut-cluster:has([data-seg="5"]:hover) .d1-share-row[data-seg="5"],
  .d1-donut-cluster:has([data-seg="6"]:hover) .d1-share-row[data-seg="6"],
  .d1-donut-cluster:has([data-seg="7"]:hover) .d1-share-row[data-seg="7"] {{
    opacity: 1;
    background: #FFFFFF;
    border-color: #A5B4FC;
    box-shadow: 0 2px 8px rgba(49, 46, 129, 0.07);
  }}
  .d1-donut-cluster:has([data-seg="0"]:hover) .d1-donut-center-item[data-seg="0"],
  .d1-donut-cluster:has([data-seg="1"]:hover) .d1-donut-center-item[data-seg="1"],
  .d1-donut-cluster:has([data-seg="2"]:hover) .d1-donut-center-item[data-seg="2"],
  .d1-donut-cluster:has([data-seg="3"]:hover) .d1-donut-center-item[data-seg="3"],
  .d1-donut-cluster:has([data-seg="4"]:hover) .d1-donut-center-item[data-seg="4"],
  .d1-donut-cluster:has([data-seg="5"]:hover) .d1-donut-center-item[data-seg="5"],
  .d1-donut-cluster:has([data-seg="6"]:hover) .d1-donut-center-item[data-seg="6"],
  .d1-donut-cluster:has([data-seg="7"]:hover) .d1-donut-center-item[data-seg="7"] {{
    opacity: 1;
  }}
  .d1-share-name {{
    color: #334155;
    font-weight: 600;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .d1-mini-rank {{
    background: #E0E7FF;
    color: #312E81;
    font-size: 9px;
    font-weight: 800;
    padding: 1px 6px;
    border-radius: 999px;
    flex-shrink: 0;
  }}
  .d1-share-right {{
    display: inline-flex;
    align-items: baseline;
    gap: 8px;
    flex-shrink: 0;
    font-variant-numeric: tabular-nums;
  }}
  .d1-share-val {{
    color: #0F172A;
    font-weight: 800;
    font-size: 11.5px;
  }}
  .d1-share-unit {{
    color: #94A3B8;
    font-weight: 500;
    font-size: 10px;
  }}
  .d1-share-pct {{
    color: #64748B;
    font-size: 10.8px;
    font-weight: 700;
    min-width: 36px;
    text-align: right;
  }}

  /* Interactive Plotly-Style Animated Hierarchical Treemap */
  @keyframes d1TmZoomTxtIn {{
    from {{ opacity: 0; transform: translateY(3px); }}
    to {{ opacity: 1; transform: translateY(0); }}
  }}
  .d1-tm-wrap {{
    display: flex;
    flex-direction: column;
    gap: 8px;
    width: 100%;
    flex: 1;
    position: relative;
  }}
  .d1-tm-radio {{
    position: absolute;
    opacity: 0;
    pointer-events: none;
    width: 0;
    height: 0;
  }}
  .d1-tm-pathbar {{
    background: #F5F8FF;
    border: 1px solid #E0E7FF;
    border-radius: 9px;
    padding: 5px 10px;
    min-height: 30px;
    display: flex;
    align-items: center;
  }}
  .d1-tm-path {{
    display: none;
    width: 100%;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    flex-wrap: wrap;
  }}
  .d1-tm-crumbs {{
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 11.2px;
    min-width: 0;
    flex-wrap: wrap;
  }}
  .d1-tm-crumb-link {{
    color: #312E81;
    font-weight: 700;
    cursor: pointer;
    text-decoration: none;
    padding: 1px 5px;
    border-radius: 5px;
    transition: background 0.14s ease;
  }}
  .d1-tm-crumb-link:hover {{
    background: #E0E7FF;
    color: #1E1B4B;
  }}
  .d1-tm-crumb-sep {{
    color: #94A3B8;
    font-weight: 700;
  }}
  .d1-tm-crumb-cur {{
    display: inline-flex;
    align-items: center;
    gap: 5px;
    color: #0F172A;
    font-weight: 800;
  }}
  .d1-tm-crumb-meta {{
    color: #64748B;
    font-size: 10.6px;
    font-weight: 600;
  }}
  .d1-tm-hint {{
    color: #64748B;
    font-size: 10.2px;
    font-weight: 500;
    white-space: nowrap;
  }}
  .d1-tm-back-btn {{
    background: #EEF2FF;
    color: #312E81;
    border: 1px solid #C7D2FE;
    font-size: 10.2px;
    font-weight: 700;
    padding: 2px 9px;
    border-radius: 6px;
    cursor: pointer;
    white-space: nowrap;
    transition: background 0.15s ease, border-color 0.15s ease;
  }}
  .d1-tm-back-btn:hover {{
    background: #E0E7FF;
    border-color: #818CF8;
  }}

  .d1-tm-canvas {{
    position: relative;
    width: 100%;
    height: 276px;
    border-radius: 12px;
    background: #F8FAFC;
    border: 1px solid #E8EEF6;
    padding: 2px;
    overflow: visible;
  }}
  .d1-tm-canvas:hover {{
    z-index: 35;
  }}
  .d1-tm-stage {{
    position: relative;
    width: 100%;
    height: 100%;
  }}
  .d1-tm-group {{
    position: absolute;
    padding: 2.5px;
    z-index: 2;
    opacity: 1;
    transform: scale(1);
    transition:
      left 0.45s cubic-bezier(0.22, 1, 0.36, 1),
      top 0.45s cubic-bezier(0.22, 1, 0.36, 1),
      width 0.45s cubic-bezier(0.22, 1, 0.36, 1),
      height 0.45s cubic-bezier(0.22, 1, 0.36, 1),
      opacity 0.28s ease,
      transform 0.36s cubic-bezier(0.22, 1, 0.36, 1);
    will-change: left, top, width, height, opacity;
  }}
  .d1-tm-group:hover {{
    z-index: 30;
  }}
  .d1-tm-group-frame {{
    width: 100%;
    height: 100%;
    border-radius: 10px;
    padding: 3px;
    display: flex;
    flex-direction: column;
    box-shadow: 0 1px 4px rgba(15, 23, 42, 0.05), inset 0 1px 0 rgba(255, 255, 255, 0.18);
  }}
  .d1-tm-group-hdr {{
    position: relative;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    padding: 2px 7px 3px 7px;
    color: #FFFFFF;
    flex-shrink: 0;
    border-radius: 6px 6px 0 0;
    transition: background 0.16s ease, max-height 0.35s ease, padding 0.35s ease, opacity 0.25s ease;
  }}
  .d1-tm-group-hdr-compact {{
    max-height: 0;
    padding-top: 0;
    padding-bottom: 0;
    opacity: 0;
    overflow: hidden;
  }}
  .d1-tm-group-hdr:hover {{
    background: rgba(255, 255, 255, 0.11);
  }}
  .d1-tm-gh-name {{
    font-size: 10.5px;
    font-weight: 800;
    letter-spacing: -0.01em;
    text-shadow: 0 1px 2px rgba(15, 23, 42, 0.20);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .d1-tm-gh-pct {{
    font-size: 9.6px;
    font-weight: 700;
    color: rgba(255, 255, 255, 0.94);
    background: rgba(255, 255, 255, 0.16);
    padding: 1px 6px;
    border-radius: 999px;
    flex-shrink: 0;
  }}
  .d1-tm-gh-zm {{
    display: none;
  }}
  .d1-tm-subcanvas {{
    position: relative;
    flex: 1;
    width: 100%;
    min-height: 0;
  }}
  .d1-tm-tile {{
    position: absolute;
    padding: 1.5px;
    display: block;
    z-index: 1;
    transition:
      left 0.45s cubic-bezier(0.22, 1, 0.36, 1),
      top 0.45s cubic-bezier(0.22, 1, 0.36, 1),
      width 0.45s cubic-bezier(0.22, 1, 0.36, 1),
      height 0.45s cubic-bezier(0.22, 1, 0.36, 1);
  }}
  .d1-tm-tile:hover {{
    z-index: 45;
  }}
  .d1-tm-hit-in,
  .d1-tm-hit-out {{
    position: absolute;
    inset: 0;
    z-index: 4;
    cursor: pointer;
    margin: 0;
  }}
  .d1-tm-hit-out {{
    display: none;
  }}
  .d1-tm-inner {{
    width: 100%;
    height: 100%;
    border-radius: 6px;
    padding: 6px 8px;
    color: #FFFFFF;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    overflow: hidden;
    box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.16);
    transition: filter 0.18s ease, box-shadow 0.18s ease, transform 0.18s ease;
  }}
  .d1-tm-tile:hover .d1-tm-inner {{
    filter: brightness(1.07);
    box-shadow: inset 0 0 0 1.5px rgba(255, 255, 255, 0.92), 0 3px 10px rgba(15, 23, 42, 0.15);
  }}
  .d1-tm-ov-txt,
  .d1-tm-zm-txt {{
    width: 100%;
    height: 100%;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    overflow: hidden;
  }}
  .d1-tm-zm-txt {{
    display: none;
    animation: d1TmZoomTxtIn 0.3s ease 0.12s both;
  }}
  .d1-tm-prod {{
    font-size: 10.8px;
    font-weight: 800;
    line-height: 1.22;
    color: #FFFFFF;
    text-shadow: 0 1px 2px rgba(15, 23, 42, 0.22);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .d1-tm-mat {{
    font-size: 10.5px;
    font-weight: 700;
    color: rgba(255, 255, 255, 0.96);
    text-shadow: 0 1px 2px rgba(15, 23, 42, 0.18);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    margin-bottom: auto;
    padding-top: 2px;
  }}
  .d1-tm-val {{
    font-size: 10px;
    font-weight: 700;
    color: rgba(255, 255, 255, 0.95);
    text-shadow: 0 1px 2px rgba(15, 23, 42, 0.20);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}

  /* Floating Plotly-Style Hover Tooltip pada Treemap */
  .d1-tm-tip {{
    position: absolute;
    min-width: 192px;
    max-width: 246px;
    background: #1E293B;
    color: #F8FAFC;
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 10px;
    padding: 8px 10px;
    box-shadow: 0 10px 24px rgba(15, 23, 42, 0.26);
    display: flex;
    flex-direction: column;
    gap: 3px;
    opacity: 0;
    visibility: hidden;
    pointer-events: none;
    z-index: 80;
    transition: opacity 0.16s ease, visibility 0.16s ease;
  }}
  .d1-tm-tile:hover > .d1-tm-tip,
  .d1-tm-group-hdr:hover > .d1-tm-tip {{
    opacity: 1;
    visibility: visible;
  }}
  .d1-tm-tip-up {{
    bottom: calc(100% + 6px);
  }}
  .d1-tm-tip-dn {{
    top: calc(100% + 6px);
  }}
  .d1-tm-tip-l {{
    left: 0;
  }}
  .d1-tm-tip-r {{
    right: 0;
  }}
  .d1-tm-tip-c {{
    left: 50%;
    transform: translateX(-50%);
  }}
  .d1-tm-tip-head {{
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 11px;
    font-weight: 800;
    color: #FFFFFF;
    border-bottom: 1px solid rgba(148, 163, 184, 0.22);
    padding-bottom: 4px;
    margin-bottom: 1px;
  }}
  .d1-tm-tip-row {{
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 10px;
    font-size: 10.3px;
    color: #CBD5E1;
  }}
  .d1-tm-tip-row b {{
    color: #FFFFFF;
    font-weight: 700;
    white-space: nowrap;
  }}
  .d1-tm-tip-cta {{
    margin-top: 3px;
    padding-top: 3px;
    border-top: 1px dashed rgba(148, 163, 184, 0.24);
    font-size: 9.6px;
    font-weight: 700;
    color: #38BDF8;
  }}
  .d1-tm-cta-out {{
    display: none;
  }}

  .d1-tm-legend {{
    display: flex;
    flex-wrap: wrap;
    gap: 5px 6px;
    align-items: center;
    padding-top: 1px;
  }}
  .d1-tm-all-swatch {{
    width: 10px;
    height: 10px;
    border-radius: 3px;
    flex-shrink: 0;
    background: linear-gradient(135deg, #312E81 0%, #0EA5E9 100%);
    box-shadow: inset 0 0 0 1px rgba(15, 23, 42, 0.12);
  }}
  .d1-tm-leg-pill {{
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 10.8px;
    font-weight: 600;
    color: #475569;
    background: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 8px;
    padding: 3px 9px;
    cursor: pointer;
    user-select: none;
    transition: background 0.15s ease, border-color 0.15s ease, color 0.15s ease, box-shadow 0.15s ease;
  }}
  .d1-tm-leg-pill:hover {{
    background: #F5F7FF;
    border-color: #A5B4FC;
    color: #312E81;
  }}
  .d1-tm-leg-pill b {{
    color: #0F172A;
    font-weight: 800;
  }}

  /* Kotak Insight Bisnis */
  .d1-insight {{
    margin-top: 10px;
    padding: 9px 11px;
    border-radius: 11px;
    display: flex;
    align-items: flex-start;
    gap: 8px;
    font-size: 11.5px;
    line-height: 1.45;
    width: 100%;
  }}
  .d1-insight-info {{
    background: #F5F8FF;
    border: 1px solid #E0E7FF;
    color: #334155;
  }}
  .d1-insight-ok {{
    background: #F0FDF7;
    border: 1px solid #BBF7D0;
    color: #334155;
  }}
  .d1-insight-warn {{
    background: #FFFBEB;
    border: 1px solid #FDE68A;
    color: #334155;
  }}
  .d1-insight-neutral {{
    background: #F8FAFC;
    border: 1px solid #E2E8F0;
    color: #64748B;
  }}
  .d1-insight-badge {{
    display: inline-flex;
    align-items: center;
    gap: 4px;
    font-size: 10px;
    font-weight: 800;
    padding: 2px 7px;
    border-radius: 6px;
    white-space: nowrap;
    flex-shrink: 0;
    margin-top: 1px;
  }}
  .d1-insight-info .d1-insight-badge {{ background: #E0E7FF; color: #312E81; }}
  .d1-insight-ok .d1-insight-badge {{ background: #D1FAE5; color: #065F46; }}
  .d1-insight-warn .d1-insight-badge {{ background: #FEF3C7; color: #92400E; }}
  .d1-insight-neutral .d1-insight-badge {{ background: #E2E8F0; color: #475569; }}
  .d1-insight-text b {{
    color: #0F172A;
    font-weight: 700;
  }}

  .d1-footnote {{
    font-size: 11.5px;
    color: #94A3B8;
    padding: 4px 6px 0 6px;
    line-height: 1.45;
  }}
  .d1-empty {{
    color: #94A3B8;
    font-size: 12.5px;
    padding: 24px 8px;
    text-align: center;
  }}
</style>

<div class="d1-root" id="d1-dashboard-root">
  {update_bar_html}
  <div class="d1-kpi-grid">
    <div class="d1-card d1-kpi-card">
      <div class="d1-kpi-top">
        <span class="d1-kpi-title">Total Pesanan</span>
        <span class="d1-kpi-icon" style="background:#EEF4FF;">{ico_orders}</span>
      </div>
      <div class="d1-kpi-val">{html.escape(fmt_angka(n_ord))}</div>
      {_kpi_delta_html(chg["total_pesanan"], "vs periode lalu", prev_tip)}
    </div>

    <div class="d1-card d1-kpi-card">
      <div class="d1-kpi-top">
        <span class="d1-kpi-title">Total Revenue</span>
        <span class="d1-kpi-icon" style="background:#E6F6FE;">{ico_rev}</span>
      </div>
      <div class="d1-kpi-val" title="{html.escape(fmt_rupiah_inline(tot_rev))}">{html.escape(fmt_rupiah_kpi(tot_rev))}</div>
      {_kpi_delta_html(chg["total_revenue"], "vs periode lalu", prev_tip)}
    </div>

    <div class="d1-card d1-kpi-card">
      <div class="d1-kpi-top">
        <span class="d1-kpi-title">Total Quantity</span>
        <span class="d1-kpi-icon" style="background:#E6FAF2;">{ico_qty}</span>
      </div>
      <div class="d1-kpi-val">{html.escape(fmt_angka(n_qty))} <span class="d1-kpi-unit">pcs</span></div>
      {_kpi_delta_html(chg["total_quantity"], pcs_per_order, f"Rata-rata kuantitas per pesanan ({prev_tip})", accent_indigo=True)}
    </div>

    <div class="d1-card d1-kpi-card">
      <div class="d1-kpi-top">
        <span class="d1-kpi-title">Rata-rata Nilai Pesanan</span>
        <span class="d1-kpi-icon" style="background:#F5EEFF;">{ico_avg}</span>
      </div>
      <div class="d1-kpi-val" title="{html.escape(fmt_rupiah_inline(cur['avg_order_value']))}">{html.escape(fmt_rupiah_kpi(cur["avg_order_value"]))}</div>
      {_kpi_delta_html(chg["avg_order_value"], rp_per_pcs, f"Rata-rata harga per pcs ({prev_tip})", accent_indigo=True)}
    </div>
  </div>

  <div class="d1-row1-grid">
    <div class="d1-card d1-panel">
      <div>
        <div class="d1-panel-head">
          <div>
            <h3 class="d1-h-title">Tren Penjualan (Revenue per Bulan)</h3>
            <p class="d1-h-sub">{html.escape(trend_sub)}</p>
          </div>
          <span class="d1-badge-soft">{active_months} bulan aktif</span>
        </div>
        <div class="d1-divider"></div>
        <div class="d1-summary-bar">
          <span class="d1-cyan-dot"></span>
          <span class="d1-sum-lbl">Total Revenue</span>
          <span class="d1-sum-val">{html.escape(fmt_rupiah_inline(tot_rev))}</span>
          <span class="d1-sum-lbl">· Rata-rata {html.escape(fmt_rupiah_inline(avg_month_rev))}/bln</span>
        </div>
        {trend_svg}
      </div>
      {trend_ins_html}
    </div>

    <div class="d1-card d1-panel d1-ord-panel">
      <input type="radio" name="d1_ord_mode_{ord_uid}" id="{mo_radio_id}" class="d1-ord-radio d1-ord-mode-mo"{mo_checked} />
      <input type="radio" name="d1_ord_mode_{ord_uid}" id="{yr_radio_id}" class="d1-ord-radio d1-ord-mode-yr"{yr_checked} />
      <div class="d1-panel-head d1-panel-head-orders">
        <div class="d1-ord-head-mo">
          <h3 class="d1-h-title">Total Pesanan per Bulan</h3>
          <p class="d1-h-sub">{html.escape(mo_sub)}</p>
        </div>
        <div class="d1-ord-head-yr">
          <h3 class="d1-h-title">Total Pesanan per Tahun</h3>
          <p class="d1-h-sub">{html.escape(yr_sub)}</p>
        </div>
        <div class="d1-seg-wrap" role="radiogroup" aria-label="Mode periode grafik pesanan">
          <label for="{mo_radio_id}" class="d1-seg-btn d1-seg-btn-mo" title="Tampilkan total pesanan per bulan">
            <span class="d1-seg-dot"></span>Bulanan
          </label>
          <label for="{yr_radio_id}" class="d1-seg-btn d1-seg-btn-yr" title="Tampilkan total pesanan per tahun">
            <span class="d1-seg-dot"></span>Tahunan
          </label>
        </div>
      </div>
      <div class="d1-divider"></div>
      <div class="d1-ord-view d1-ord-view-mo">
        <div>
          <div class="d1-summary-bar d1-summary-bar-between">
            <span class="d1-summary-left">
              <span class="d1-cyan-dot" style="background:#2563EB;"></span>
              <span class="d1-sum-lbl">Akumulasi Pesanan</span>
              <span class="d1-sum-val">{html.escape(fmt_angka(n_ord))} pesanan</span>
            </span>
            <span class="d1-summary-right">
              {mo_avg_badge}
              {mo_meta_badge}
            </span>
          </div>
          {monthly_orders_svg}
        </div>
        {monthly_orders_ins_html}
      </div>
      <div class="d1-ord-view d1-ord-view-yr">
        <div>
          <div class="d1-summary-bar d1-summary-bar-between">
            <span class="d1-summary-left">
              <span class="d1-cyan-dot" style="background:#312E81;"></span>
              <span class="d1-sum-lbl">Akumulasi Pesanan</span>
              <span class="d1-sum-val">{html.escape(fmt_angka(n_ord))} pesanan</span>
            </span>
            <span class="d1-summary-right">
              {yr_avg_badge}
              {ongoing_badge}
            </span>
          </div>
          {yearly_svg}
        </div>
        {yearly_ins_html}
      </div>
    </div>
  </div>

  <div class="d1-row2-grid">
    <div class="d1-card d1-panel">
      <div>
        <div class="d1-panel-head">
          <div>
            <h3 class="d1-h-title">Produk Terlaris (Quantity)</h3>
            <p class="d1-h-sub">Porsi volume produksi fisik berdasarkan pcs</p>
          </div>
          <span class="d1-badge-soft">{html.escape(top_prod_badge)}</span>
        </div>
        <div class="d1-divider"></div>
        {prod_donut_html}
      </div>
      {prod_ins_html}
    </div>

    <div class="d1-card d1-panel">
      <div>
        <div class="d1-panel-head">
          <div>
            <h3 class="d1-h-title">Revenue: Produk → Material</h3>
            <p class="d1-h-sub">Kontribusi omzet per jenis produk &amp; bahan baku</p>
          </div>
          <span class="d1-badge-soft">{html.escape(top_tm_badge)}</span>
        </div>
        <div class="d1-divider"></div>
        {treemap_html}
      </div>
      {tm_ins_html}
    </div>

    <div class="d1-card d1-panel">
      <div>
        <div class="d1-panel-head">
          <div>
            <h3 class="d1-h-title">Jenis Teknik</h3>
            <p class="d1-h-sub">Frekuensi pekerjaan per teknik (1 pesanan bisa &gt;1 teknik)</p>
          </div>
          <span class="d1-badge-soft">{html.escape(top_tek_badge)}</span>
        </div>
        <div class="d1-divider"></div>
        {teknik_donut_html}
      </div>
      {teknik_ins_html}
    </div>
  </div>

  <div class="d1-footnote">
    Catatan: Revenue = nilai pesanan (bukan laba bersih maupun kas yang sudah diterima). Pesanan berstatus <b>cancelled</b> tidak dihitung secara default kecuali dipilih pada filter. Pada grafik <b>Jenis Teknik</b>, 1 pesanan yang memuat beberapa metode pengerjaan dihitung di masing-masing teknik (setup kerja).
  </div>
</div>
"""
