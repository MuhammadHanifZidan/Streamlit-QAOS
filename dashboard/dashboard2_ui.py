"""Layer Visualisasi, Insight Operasional, & Utilitas Integrasi Iframe — Dashboard 2 (Executive OMS View).

Pembagian Peran di File Ini (Data Scientist vs Gen AI UI Redesign):
    1. Kontribusi & Keputusan Data Scientist:
       - Merancang tampilan ringkasan eksekutif & operasional harian untuk admin UMKM di Web OMS:
         * 5 KPI Kartu Ringkas: menggabungkan performa finansial (Total Penjualan, Total Pesanan,
           Rata-rata Pesanan/AOV) dengan KPI antrean operasional (`Dalam Produksi` serta `Siap Kirim & DP`).
         * Dual-Mode Time Chart: menggabungkan Spline Area Chart *Tren Penjualan 6 Bulan Terakhir*
           (evaluasi momentum menengah) dengan Bar Chart *Aktivitas Harian 7 Hari Terakhir* (monitoring
           pesanan masuk harian) dalam satu panel hemat ruang.
         * Donut Chart Status Pesanan: memetakan distribusi beban pesanan aktif vs tingkat penyelesaian (%).
         * Horizontal Progress Bar Produk Terpopuler: dipilih horizontal bar (bukan pie chart kedua)
           untuk mengurutkan ranking kontribusi produk dari tertinggi ke terendah secara jelas.
       - Menyusun `compute_dashboard2_insights()`: logika rekomendasi operasional otomatis berbasis data
         (mis. peringatan follow-up pembayaran DP bila ada pesanan tertahan di status `draft`).
    2. Redesign Template Streamlit & Integrasi Iframe (HTML / CSS / SVG / JS dibantu Gen AI):
       - Kode styling CSS, komponen HTML/SVG, serta script auto-resize `<iframe>` (`wrap_for_streamlit_html`)
         dibuat dengan bantuan Generative AI untuk me-redesign template standar Streamlit sehingga
         menyatu mulus dengan antarmuka Web OMS utama tanpa tampilan belang atau double-scrollbar.
"""
from __future__ import annotations

import base64
import hashlib
import html
import math
import pandas as pd

BULAN_SINGKAT = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
BULAN_PENUH = [
    "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember",
]

# Warna status konsisten dengan desain referensi
STATUS_META: dict[str, tuple[str, str]] = {
    "production": ("Produksi", "#312E81"),
    "draft": ("Menunggu DP", "#F59E0B"),
    "confirmed": ("Siap Dikirim", "#38BDF8"),
    "finished": ("Selesai", "#10B981"),
    "cancelled": ("Dibatalkan", "#F43F5E"),
}

# Urutan slice donut searah jarum jam mulai jam 12 (persis seperti foto referensi)
DONUT_SLICE_ORDER = ["finished", "production", "confirmed", "draft", "cancelled"]
# Urutan grid legend 2x2 di bawah donut (kiri-ke-kanan, atas-ke-bawah)
LEGEND_GRID_ORDER = ["production", "draft", "confirmed", "finished"]

# Gradien progress bar Produk Terpopuler sesuai urutan baris di foto referensi
PRODUCT_BAR_GRADIENTS = [
    "linear-gradient(90deg, #38BDF8 0%, #2B59C3 50%, #312E81 100%)",
    "linear-gradient(90deg, #38BDF8 0%, #0EA5E9 55%, #0284C7 100%)",
    "linear-gradient(90deg, #A5B4FC 0%, #818CF8 100%)",
    "linear-gradient(90deg, #5EEAD4 0%, #2DD4BF 60%, #14B8A6 100%)",
    "linear-gradient(90deg, #7DD3FC 0%, #38BDF8 100%)",
]


# ---------- Helper Pemformatan Angka & Mata Uang Lokal Indonesia ----------
def _idn_num(v: float, nd: int = 1) -> str:
    """Format angka desimal ke konvensi Indonesia (titik pemisah ribuan, koma pemisah desimal)."""
    return f"{v:,.{nd}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def fmt_angka(n: int | float) -> str:
    """Format bilangan bulat dengan titik ribuan (mis. 1250 -> '1.250')."""
    return f"{int(round(n)):,}".replace(",", ".")


def fmt_rupiah_kpi(x: float) -> str:
    """Singkat nominal Rupiah besar (jt / M) agar ringkas & tidak terpotong di dalam kartu KPI."""
    ax = abs(x)
    sign = "-" if x < 0 else ""
    if ax >= 1e9:
        s = _idn_num(ax / 1e9, 2).rstrip("0").rstrip(",")
        return f"{sign}Rp{s} M"
    if ax >= 1e7:
        return f"{sign}Rp{_idn_num(ax / 1e6, 1)} jt"
    if ax >= 1e6:
        s = _idn_num(ax / 1e6, 2)
        if s.endswith("0"):
            s = s[:-1]
        return f"{sign}Rp{s} jt"
    return f"{sign}Rp{_idn_num(ax, 0)}"


def fmt_rupiah_inline(x: float) -> str:
    """Format ringkas dengan spasi setelah Rp untuk teks chart & tooltip: Rp 186,4 jt."""
    ax = abs(x)
    sign = "-" if x < 0 else ""
    if ax >= 1e9:
        s = _idn_num(ax / 1e9, 2).rstrip("0").rstrip(",")
        return f"{sign}Rp {s} M"
    if ax >= 1e6:
        return f"{sign}Rp {_idn_num(ax / 1e6, 1)} jt"
    return f"{sign}Rp {_idn_num(ax, 0)}"


def fmt_pct(x: float | None, with_plus: bool = False) -> str | None:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    prefix = "+" if (with_plus and x > 0) else ""
    return f"{prefix}{x:.1f}%".replace(".", ",")


def fmt_product_pct(x: float) -> str:
    if abs(x - round(x)) < 0.15:
        return f"{int(round(x))}%"
    return f"{x:.1f}%".replace(".", ",")


def _period_short_month(period: str) -> str:
    _, m = period.split("-")
    return BULAN_SINGKAT[int(m) - 1]


def _period_full_month_year(period: str) -> str:
    y, m = period.split("-")
    return f"{BULAN_PENUH[int(m) - 1]} {y}"


def _period_range_subtitle(periods: list[str]) -> str:
    if not periods:
        return "-"
    y1, m1 = periods[0].split("-")
    y2, m2 = periods[-1].split("-")
    b1, b2 = BULAN_PENUH[int(m1) - 1], BULAN_PENUH[int(m2) - 1]
    if periods[0] == periods[-1]:
        return f"{b1} {y1}"
    if y1 == y2:
        return f"{b1} — {b2} {y2}"
    return f"{b1} {y1} — {b2} {y2}"


def _lerp_hex(c1: str, c2: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    r1, g1, b1 = int(c1[1:3], 16), int(c1[3:5], 16), int(c1[5:7], 16)
    r2, g2, b2 = int(c2[1:3], 16), int(c2[3:5], 16), int(c2[5:7], 16)
    r = int(round(r1 + (r2 - r1) * t))
    g = int(round(g1 + (g2 - g1) * t))
    b = int(round(b1 + (b2 - b1) * t))
    return f"#{r:02x}{g:02x}{b:02x}"


def _point_stroke_color(t: float) -> str:
    """Interpolasi warna titik sesuai gradien garis (#38BDF8 -> #2563EB -> #312E81)."""
    if t <= 0.55:
        return _lerp_hex("#38BDF8", "#2563EB", t / 0.55)
    return _lerp_hex("#2563EB", "#312E81", (t - 0.55) / 0.45)


def _nice_step_4(max_val: float) -> float:
    """Pilih interval bulat untuk 4 garis grid Y di atas 0 (mis. max=58.2 -> step=15 -> 0..60)."""
    if max_val <= 0:
        return 5.0
    raw = (max_val * 1.06) / 4.0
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


def _monotone_bezier_path(pts: list[tuple[float, float]]) -> str:
    """Helper geometri SVG (dibantu Gen AI): membentuk kurva garis halus antar-bulan tanpa
    overshoot di bawah angka 0."""
    n = len(pts)
    if n == 0:
        return ""
    if n == 1:
        x, y = pts[0]
        return f"M {x:.2f},{y:.2f}"
    if n == 2:
        return f"M {pts[0][0]:.2f},{pts[0][1]:.2f} L {pts[1][0]:.2f},{pts[1][1]:.2f}"

    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    deltas = []
    for k in range(n - 1):
        dx = xs[k + 1] - xs[k]
        deltas.append((ys[k + 1] - ys[k]) / dx if dx != 0 else 0.0)

    ms = [0.0] * n
    ms[0] = deltas[0]
    ms[-1] = deltas[-1]
    for k in range(1, n - 1):
        if deltas[k - 1] * deltas[k] > 0:
            ms[k] = 0.5 * (deltas[k - 1] + deltas[k])
        else:
            ms[k] = 0.0

    for k in range(n - 1):
        d = deltas[k]
        if d == 0:
            ms[k] = 0.0
            ms[k + 1] = 0.0
        else:
            alpha = ms[k] / d
            beta = ms[k + 1] / d
            h = math.hypot(alpha, beta)
            if h > 3.0:
                tau = 3.0 / h
                ms[k] = tau * alpha * d
                ms[k + 1] = tau * beta * d

    cmds = [f"M {xs[0]:.2f},{ys[0]:.2f}"]
    for k in range(n - 1):
        dx = xs[k + 1] - xs[k]
        cp1x = xs[k] + dx / 3.0
        cp1y = ys[k] + ms[k] * dx / 3.0
        cp2x = xs[k + 1] - dx / 3.0
        cp2y = ys[k + 1] - ms[k + 1] * dx / 3.0
        cmds.append(f"C {cp1x:.2f},{cp1y:.2f} {cp2x:.2f},{cp2y:.2f} {xs[k + 1]:.2f},{ys[k + 1]:.2f}")
    return " ".join(cmds)


# ---------- Logika Data Storytelling & Rekomendasi Operasional Otomatis (Karya Data Scientist) ----------
def compute_dashboard2_insights(
    rt: dict,
    a7: list[dict],
    ss: list[dict],
    pp: list[dict],
    pipe: dict,
) -> dict[str, dict[str, str]]:
    """Hasilkan rekomendasi operasional otomatis yang relevan bagi admin harian UMKM.

    Keputusan Data Scientist:
    - Setiap klaim/saran dikontrol ketat oleh kondisi numerik data aktual:
      1. Tren 6 Bulan: Mengevaluasi pertumbuhan bulan terakhir (MoM) terhadap rata-rata & bulan puncak.
      2. Aktivitas 7 Hari: Mendeteksi hari tersibuk dan menghitung jumlah hari tanpa order (`zero_days`).
      3. Status Antrean (Prioritas Cashflow & Produksi): Jika `n_draft > 0`, sistem otomatis mengangkat
         peringatan kuning ('Tindak Lanjut DP') karena pesanan menunggu DP adalah hambatan kas & jadwal.
      4. Produk Terpopuler (Analisis Pareto): Menghitung gabungan porsi 2 kategori produk teratas untuk
         memandu prioritas pengadaan stok bahan baku rutin.
    """
    # 1. Wawasan Tren Penjualan
    pts = rt.get("points", [])
    vals = [float(p["value"]) for p in pts]
    total_rev = sum(vals)
    if not pts or total_rev <= 0:
        trend_insight = {
            "tone": "neutral",
            "tag": "Info Tren",
            "html": "Belum ada nilai transaksi pada rentang periode ini. Coba perluas filter <b>Periode</b>.",
        }
    elif len(pts) == 1:
        m_full = html.escape(_period_full_month_year(pts[0]["period"]))
        v_str = html.escape(fmt_rupiah_inline(vals[0]))
        trend_insight = {
            "tone": "info",
            "tag": "Ringkasan Bulan",
            "html": (
                f"Penjualan tercatat <b>{v_str}</b> pada <b>{m_full}</b>. "
                f"Pilih rentang lebih dari 1 bulan untuk melihat arah pertumbuhan bulanan."
            ),
        }
    else:
        avg_val = total_rev / len(vals)
        peak_idx = max(range(len(vals)), key=lambda i: vals[i])
        peak_m = html.escape(_period_full_month_year(pts[peak_idx]["period"]))
        peak_rp = html.escape(fmt_rupiah_inline(vals[peak_idx]))
        avg_rp = html.escape(fmt_rupiah_inline(avg_val))
        last_val, prev_val = vals[-1], vals[-2]
        last_m = html.escape(_period_short_month(pts[-1]["period"]))
        last_rp = html.escape(fmt_rupiah_inline(last_val))

        if prev_val > 0:
            mom = (last_val - prev_val) / prev_val * 100.0
            mom_txt = fmt_pct(mom, with_plus=True)
            if mom >= 5.0:
                tone = "ok"
                tag = "Tren Meningkat"
                tail = (
                    f"Bulan terakhir (<b>{last_m}</b>: {last_rp}) naik <b>{mom_txt}</b> vs bulan sebelumnya "
                    f"— momentum bagus untuk stok bahan laris."
                )
            elif mom <= -5.0:
                tone = "warn"
                tag = "Perlu Perhatian"
                tail = (
                    f"Bulan terakhir (<b>{last_m}</b>: {last_rp}) turun <b>{mom_txt}</b> vs bulan sebelumnya "
                    f"— dorong repeat order pelanggan instansi/tetap."
                )
            else:
                tone = "info"
                tag = "Tren Stabil"
                tail = f"Bulan terakhir (<b>{last_m}</b>) stabil di <b>{last_rp}</b> ({mom_txt} vs bulan lalu)."
        else:
            tone = "info"
            tag = "Sorotan Tren"
            tail = f"Bulan terakhir (<b>{last_m}</b>) mencatat penjualan <b>{last_rp}</b>."

        trend_insight = {
            "tone": tone,
            "tag": tag,
            "html": f"Puncak penjualan di <b>{peak_m}</b> (<b>{peak_rp}</b>; rata-rata {avg_rp}/bln). {tail}",
        }

    # 2. Wawasan Aktivitas 7 Hari
    if not a7 or sum(int(x["orders"]) for x in a7) == 0:
        act_insight = {
            "tone": "neutral",
            "tag": "Aktivitas Harian",
            "html": "Tidak ada pesanan baru pada 7 hari terakhir di rentang tanggal terpilih.",
        }
    else:
        orders_7 = [int(x["orders"]) for x in a7]
        tot_7 = sum(orders_7)
        avg_7 = tot_7 / len(orders_7)
        best_i = max(range(len(a7)), key=lambda i: (int(a7[i]["orders"]), float(a7[i]["revenue"])))
        best_dt = html.escape(pd.to_datetime(a7[best_i]["date"]).strftime("%d %b %Y"))
        best_ord = int(a7[best_i]["orders"])
        best_rev = html.escape(fmt_rupiah_inline(float(a7[best_i]["revenue"])))
        zero_days = sum(1 for c in orders_7 if c == 0)
        avg_7_str = f"{avg_7:.1f}".replace(".", ",")
        zero_note = (
            "Pesanan masuk konsisten setiap hari."
            if zero_days == 0
            else f"Terdapat <b>{zero_days} hari</b> tanpa pesanan masuk."
        )
        act_insight = {
            "tone": "ok" if zero_days <= 2 else "info",
            "tag": "Pola Harian",
            "html": (
                f"Hari tersibuk pada <b>{best_dt}</b> (<b>{best_ord} pesanan</b> · {best_rev}) "
                f"dengan rata-rata <b>{avg_7_str} pesanan/hari</b>. {zero_note}"
            ),
        }

    # 3. Wawasan Status Pesanan (Operasional)
    by_st = {row["status"]: int(row["value"]) for row in ss}
    total_ord = sum(by_st.values())
    n_done = by_st.get("finished", 0)
    n_prod = int(pipe.get("dalam_produksi", 0))
    n_conf = int(pipe.get("confirmed", 0))
    n_draft = int(pipe.get("draft", 0))
    done_pct = (n_done / total_ord * 100.0) if total_ord > 0 else 0.0
    done_pct_str = f"{done_pct:.0f}%"

    if total_ord == 0:
        status_insight = {
            "tone": "neutral",
            "tag": "Status Antrean",
            "html": "Belum ada pesanan pada filter terpilih.",
        }
    elif n_draft > 0:
        extra = f" &amp; <b>{fmt_angka(n_prod)}</b> sedang diproduksi" if n_prod > 0 else ""
        status_insight = {
            "tone": "warn",
            "tag": "Tindak Lanjut DP",
            "html": (
                f"Ada <b>{fmt_angka(n_draft)} pesanan</b> menunggu DP{extra}. "
                f"Segera follow-up pembayaran agar antrean produksi lancar."
            ),
        }
    elif n_prod > 0 or n_conf > 0:
        aktif_tot = n_prod + n_conf
        status_insight = {
            "tone": "info",
            "tag": "Kawal Produksi",
            "html": (
                f"<b>{done_pct_str}</b> pesanan telah selesai. Fokus kawal <b>{fmt_angka(aktif_tot)} pesanan aktif</b> "
                f"({fmt_angka(n_prod)} produksi, {fmt_angka(n_conf)} siap kirim)."
            ),
        }
    else:
        status_insight = {
            "tone": "ok",
            "tag": "Antrean Bersih",
            "html": f"Seluruh <b>{fmt_angka(total_ord)} pesanan</b> (<b>100%</b>) telah selesai tanpa antrean tertunda.",
        }

    # 4. Wawasan Produk Terpopuler (Pareto / Stok Bahan)
    if not pp:
        prod_insight = {
            "tone": "neutral",
            "tag": "Wawasan Produk",
            "html": "Belum ada kontribusi produk yang tercatat pada filter ini.",
        }
    elif len(pp) == 1:
        p0 = pp[0]
        prod_insight = {
            "tone": "info",
            "tag": "Fokus Produk",
            "html": (
                f"<b>{html.escape(str(p0['label']))}</b> menyumbang <b>100%</b> pesanan "
                f"(<b>{fmt_angka(p0['value'])} pesanan</b>) pada filter aktif."
            ),
        }
    else:
        p0, p1 = pp[0], pp[1]
        top2_pct = float(p0["pct"]) + float(p1["pct"])
        l0 = html.escape(str(p0["label"]))
        l1 = html.escape(str(p1["label"]))
        prod_insight = {
            "tone": "info",
            "tag": "Dominasi Produk",
            "html": (
                f"<b>{l0}</b> ({fmt_product_pct(float(p0['pct']))}) dan <b>{l1}</b> "
                f"({fmt_product_pct(float(p1['pct']))}) menyumbang <b>{fmt_product_pct(top2_pct)}</b> total pesanan "
                f"— prioritaskan stok bahan kedua kategori ini."
            ),
        }

    return {
        "trend": trend_insight,
        "activity": act_insight,
        "status": status_insight,
        "product": prod_insight,
    }


# ---------- Komponen Rendering HTML / CSS / SVG (Redesign UI Streamlit dibantu Gen AI) ----------
def _render_insight_box(info: dict[str, str]) -> str:
    """Render komponen kotak wawasan bisnis ke dalam HTML bertema warna status (ok/info/warn)."""
    tone = info.get("tone", "info")
    tag = html.escape(info.get("tag", "Wawasan"))
    body_html = info.get("html", "")
    ico = (
        '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4'
        'M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83"/>'
        '</svg>'
    )
    return (
        f'<div class="d2-insight d2-insight-{tone}">'
        f'  <span class="d2-insight-badge">{ico}<span>{tag}</span></span>'
        f'  <span class="d2-insight-text">{body_html}</span>'
        f'</div>'
    )


def _build_trend_svg(points: list[dict]) -> str:
    """Visualisasi Tren Penjualan 6 Bulan Terakhir (rendering SVG spline area dibantu Gen AI).
    Alasan pemilihan chart oleh DS: memperlihatkan tren revenue jangka menengah beserta garis rata-rata."""
    vw, vh = 640, 255
    pad_l, pad_r, pad_t, pad_b = 46, 26, 38, 34
    plot_l, plot_r = pad_l, vw - pad_r
    plot_t, plot_b = pad_t, vh - pad_b
    plot_w = plot_r - plot_l
    plot_h = plot_b - plot_t

    if not points:
        return (
            f'<svg viewBox="0 0 {vw} {vh}" class="d2-svg" role="img">'
            f'<text x="{vw/2}" y="{vh/2}" text-anchor="middle" fill="#94A3B8" font-size="13">'
            'Belum ada data tren penjualan</text></svg>'
        )

    raw_vals = [float(p["value"]) for p in points]
    jutas = [v / 1e6 for v in raw_vals]
    max_juta = max(jutas)
    step = _nice_step_4(max_juta)
    y_max = step * 4.0

    def y_of(val: float) -> float:
        return plot_b - (max(0.0, val) / y_max) * plot_h

    n = len(points)
    if n == 1:
        xs = [plot_l + plot_w * 0.5]
    else:
        xs = [plot_l + (i / (n - 1)) * plot_w for i in range(n)]
    ys = [y_of(v) for v in jutas]
    coords = list(zip(xs, ys))

    # Gridlines & label sumbu Y
    grid_parts = []
    for tick_idx in range(5):
        t_val = step * tick_idx
        gy = y_of(t_val)
        lbl = html.escape(_fmt_y_juta(t_val))
        grid_parts.append(
            f'<line x1="8" y1="{gy:.2f}" x2="{plot_r:.2f}" y2="{gy:.2f}" '
            f'stroke="#EFF3F9" stroke-width="1" />'
            f'<text x="8" y="{gy - 5:.2f}" fill="#A3B1C6" font-size="10.5" '
            f'font-weight="500">{lbl}</text>'
        )
    axis_b = plot_b + 8
    grid_parts.append(
        f'<line x1="8" y1="{axis_b:.2f}" x2="{plot_r:.2f}" y2="{axis_b:.2f}" '
        f'stroke="#EEF2F7" stroke-width="1" />'
    )

    # Garis referensi Rata-rata (penegasan visual agar admin tahu bulan di atas/bawah rata-rata)
    avg_svg = ""
    if n >= 2 and sum(jutas) > 0:
        avg_juta = sum(jutas) / n
        avg_y = y_of(avg_juta)
        avg_lbl = html.escape(f"Rata-rata: {fmt_rupiah_inline(sum(raw_vals) / n)}")
        tag_w = len(avg_lbl) * 5.8 + 14
        tag_x = plot_l + 6
        tag_y = max(plot_t - 6, avg_y - 19)
        avg_svg = (
            f'<line x1="{plot_l:.2f}" y1="{avg_y:.2f}" x2="{plot_r:.2f}" y2="{avg_y:.2f}" '
            f'stroke="#6366F1" stroke-width="1.3" stroke-dasharray="5 4" stroke-opacity="0.55" />'
            f'<rect x="{tag_x:.2f}" y="{tag_y:.2f}" width="{tag_w:.2f}" height="16" rx="4" '
            f'fill="#EEF2FF" stroke="#C7D2FE" stroke-width="0.8" opacity="0.95" />'
            f'<text x="{tag_x + tag_w / 2:.2f}" y="{tag_y + 11.2:.2f}" text-anchor="middle" '
            f'fill="#3730A3" font-size="9.8" font-weight="700">{avg_lbl}</text>'
        )

    if n >= 2:
        line_d = _monotone_bezier_path(coords)
        area_d = f"{line_d} L {xs[-1]:.2f},{plot_b:.2f} L {xs[0]:.2f},{plot_b:.2f} Z"
        curve_svg = (
            f'<path d="{area_d}" fill="url(#d2AreaGrad)" />'
            f'<path d="{line_d}" fill="none" stroke="url(#d2LineGrad)" '
            f'stroke-width="3.1" stroke-linecap="round" stroke-linejoin="round" />'
        )
    else:
        cx, cy = coords[0]
        curve_svg = (
            f'<line x1="{plot_l:.2f}" y1="{cy:.2f}" x2="{plot_r:.2f}" y2="{cy:.2f}" '
            f'stroke="#38BDF8" stroke-width="2" stroke-dasharray="5 5" opacity="0.55" />'
        )

    peak_idx = max(range(n), key=lambda i: raw_vals[i]) if max_juta > 0 else -1

    # Label sumbu X + titik + badge puncak + dark callout pill interaktif
    x_labels = []
    markers = []
    for i, p in enumerate(points):
        cx, cy = coords[i]
        m_short = html.escape(_period_short_month(p["period"]))
        is_last = i == n - 1
        is_peak = (i == peak_idx) and (n >= 2)
        t_pos = 1.0 if n == 1 else i / (n - 1)
        stroke_col = "#312E81" if is_last else ("#059669" if is_peak else _point_stroke_color(t_pos))

        lbl_fill = "#312E81" if is_last else ("#0F172A" if is_peak else "#94A3B8")
        lbl_weight = "700" if (is_last or is_peak) else "500"
        x_labels.append(
            f'<text x="{cx:.2f}" y="{vh - 8:.2f}" text-anchor="middle" '
            f'fill="{lbl_fill}" font-size="11.5" font-weight="{lbl_weight}">{m_short}</text>'
        )

        # Tambah info MoM pada hover pill agar wawasan langsung terbaca
        mom_suffix = ""
        if i > 0 and raw_vals[i - 1] > 0:
            mom_val = (raw_vals[i] - raw_vals[i - 1]) / raw_vals[i - 1] * 100.0
            mom_str = fmt_pct(mom_val, with_plus=True)
            mom_suffix = f" ({mom_str})" if not is_last else ""

        prefix_star = "★ " if (is_peak and is_last) else ""
        val_txt = html.escape(fmt_rupiah_inline(raw_vals[i]) + mom_suffix)
        pill_text_len = len(prefix_star) + len(m_short) + 2 + len(val_txt)
        pill_w = max(112, pill_text_len * 6.5 + 20)
        pill_h = 27
        pill_x = min(max(cx - pill_w / 2, 10), vw - pill_w - 10)
        pill_y = cy - pill_h - 13
        if pill_y < 3:
            pill_y = min(cy + 14, plot_b - pill_h - 4)

        # Badge statis penegasan untuk titik Puncak jika Puncak != bulan terakhir
        peak_static_tag = ""
        if is_peak and not is_last:
            pk_txt = f"★ Puncak: {html.escape(fmt_rupiah_inline(raw_vals[i]))}"
            pk_w = len(pk_txt) * 5.8 + 16
            pk_x = min(max(cx - pk_w / 2, 10), vw - pk_w - 10)
            pk_y = max(3, cy - 32)
            peak_static_tag = (
                f'<g class="d2-peak-static">'
                f'<rect x="{pk_x:.2f}" y="{pk_y:.2f}" width="{pk_w:.2f}" height="20" rx="6" '
                f'fill="#ECFDF5" stroke="#6EE7B7" stroke-width="1" />'
                f'<text x="{pk_x + pk_w / 2:.2f}" y="{pk_y + 13.5:.2f}" text-anchor="middle" '
                f'fill="#047857" font-size="10" font-weight="700">{pk_txt}</text>'
                f'</g>'
            )

        r_dot = "6.2" if is_last else ("5.5" if is_peak else "4.6")
        sw_dot = "3.2" if (is_last or is_peak) else "2.6"
        callout_cls = "d2-pt-callout d2-pt-callout-default" if is_last else "d2-pt-callout"
        halo = ""
        if is_last:
            halo = f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="12" fill="#312E81" fill-opacity="0.09" />'
        elif is_peak:
            halo = f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="11" fill="#10B981" fill-opacity="0.13" />'

        markers.append(
            f'<g class="d2-pt-group">'
            f'{halo}'
            f'{peak_static_tag}'
            f'<circle class="d2-pt-ring" cx="{cx:.2f}" cy="{cy:.2f}" r="11" '
            f'fill="{stroke_col}" fill-opacity="0" />'
            f'<circle class="d2-pt-dot" cx="{cx:.2f}" cy="{cy:.2f}" r="{r_dot}" '
            f'fill="#FFFFFF" stroke="{stroke_col}" stroke-width="{sw_dot}" />'
            f'<g class="{callout_cls}" filter="url(#d2PillShadow)">'
            f'<rect x="{pill_x:.2f}" y="{pill_y:.2f}" width="{pill_w:.2f}" height="{pill_h}" '
            f'rx="8" fill="#1E293B" />'
            f'<text x="{pill_x + pill_w / 2:.2f}" y="{pill_y + 17.5:.2f}" text-anchor="middle" '
            f'font-size="11.2">'
            f'<tspan fill="#38BDF8" font-weight="600">{prefix_star}{m_short}:</tspan> '
            f'<tspan fill="#FFFFFF" font-weight="700">{val_txt}</tspan>'
            f'</text>'
            f'</g>'
            f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="20" fill="transparent" class="d2-pt-hit" />'
            f'</g>'
        )

    return f"""
    <svg viewBox="0 0 {vw} {vh}" class="d2-svg d2-trend-svg" role="img" aria-label="Grafik Tren Penjualan">
      <defs>
        <linearGradient id="d2LineGrad" x1="0%" y1="0%" x2="100%" y2="0%">
          <stop offset="0%" stop-color="#38BDF8" />
          <stop offset="52%" stop-color="#2563EB" />
          <stop offset="100%" stop-color="#312E81" />
        </linearGradient>
        <linearGradient id="d2AreaGrad" x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stop-color="#38BDF8" stop-opacity="0.24" />
          <stop offset="78%" stop-color="#38BDF8" stop-opacity="0.05" />
          <stop offset="100%" stop-color="#FFFFFF" stop-opacity="0.0" />
        </linearGradient>
        <filter id="d2PillShadow" x="-15%" y="-20%" width="130%" height="150%">
          <feDropShadow dx="0" dy="3" stdDeviation="4" flood-color="#0F172A" flood-opacity="0.20" />
        </filter>
      </defs>
      {''.join(grid_parts)}
      {avg_svg}
      {curve_svg}
      {''.join(x_labels)}
      {''.join(markers)}
    </svg>
    """


def _build_activity_svg(days_data: list[dict]) -> str:
    """Visualisasi Aktivitas Pesanan 7 Hari Terakhir (rendering SVG bar chart dibantu Gen AI).
    Alasan pemilihan chart oleh DS: frekuensi harian adalah kejadian diskrit per tanggal sehingga
    lebih tepat divisualisasikan dengan batang vertikal dibanding garis kontinu."""
    vw, vh = 640, 255
    pad_l, pad_r, pad_t, pad_b = 42, 24, 34, 34
    plot_l, plot_r = pad_l, vw - pad_r
    plot_t, plot_b = pad_t, vh - pad_b
    plot_w = plot_r - plot_l
    plot_h = plot_b - plot_t

    if not days_data:
        return (
            f'<svg viewBox="0 0 {vw} {vh}" class="d2-svg" role="img">'
            f'<text x="{vw/2}" y="{vh/2}" text-anchor="middle" fill="#94A3B8" font-size="13">'
            'Belum ada aktivitas 7 hari terakhir</text></svg>'
        )

    orders = [int(item["orders"]) for item in days_data]
    max_ord = max(orders) if orders else 0
    step = max(1, math.ceil((max_ord * 1.18) / 4)) if max_ord > 0 else 1
    y_max = step * 4

    def y_of(v: float) -> float:
        return plot_b - (max(0.0, v) / y_max) * plot_h

    grid_parts = []
    for idx in range(5):
        tv = step * idx
        gy = y_of(tv)
        grid_parts.append(
            f'<line x1="8" y1="{gy:.2f}" x2="{plot_r:.2f}" y2="{gy:.2f}" '
            f'stroke="#EFF3F9" stroke-width="1" />'
            f'<text x="8" y="{gy - 5:.2f}" fill="#A3B1C6" font-size="10.5" '
            f'font-weight="500">{tv}</text>'
        )

    avg_svg = ""
    if sum(orders) > 0:
        avg_ord = sum(orders) / len(orders)
        avg_y = y_of(avg_ord)
        avg_txt = f"Rata-rata: {avg_ord:.1f}/hr".replace(".", ",")
        tw = len(avg_txt) * 5.8 + 12
        ty = max(plot_t - 6, avg_y - 18)
        avg_svg = (
            f'<line x1="{plot_l:.2f}" y1="{avg_y:.2f}" x2="{plot_r:.2f}" y2="{avg_y:.2f}" '
            f'stroke="#6366F1" stroke-width="1.2" stroke-dasharray="5 4" stroke-opacity="0.55" />'
            f'<rect x="{plot_l + 6:.2f}" y="{ty:.2f}" width="{tw:.2f}" height="16" rx="4" '
            f'fill="#EEF2FF" stroke="#C7D2FE" stroke-width="0.8" />'
            f'<text x="{plot_l + 6 + tw / 2:.2f}" y="{ty + 11.2:.2f}" text-anchor="middle" '
            f'fill="#3730A3" font-size="9.8" font-weight="700">{html.escape(avg_txt)}</text>'
        )

    n = len(days_data)
    slot_w = plot_w / max(n, 1)
    bar_w = min(42.0, slot_w * 0.52)
    peak_i = max(range(n), key=lambda i: (orders[i], float(days_data[i]["revenue"]))) if max_ord > 0 else -1

    bars_svg = []
    for i, item in enumerate(days_data):
        cnt = int(item["orders"])
        rev_txt = html.escape(fmt_rupiah_inline(float(item["revenue"])))
        dt_lbl = pd.to_datetime(item["date"]).strftime("%d %b")
        is_peak = i == peak_i
        is_last = i == n - 1
        cx = plot_l + slot_w * (i + 0.5)
        bx = cx - bar_w / 2
        by = y_of(cnt)
        bh = max(3.0 if cnt == 0 else 6.0, plot_b - by)
        by_adj = plot_b - bh
        if cnt == 0:
            fill = "#E2E8F0"
        elif is_peak:
            fill = "url(#d2BarActiveGrad)"
        else:
            fill = "url(#d2BarGrad)"

        lbl_fill = "#312E81" if (is_peak or is_last) else "#94A3B8"
        lbl_weight = "700" if (is_peak or is_last) else "500"

        star = "★ " if is_peak else ""
        pill_txt = f"{cnt} pesanan · {rev_txt}"
        pill_w = max(130, len(star + dt_lbl + pill_txt) * 6.3 + 22)
        pill_h = 27
        pill_x = min(max(cx - pill_w / 2, 10), vw - pill_w - 10)
        pill_y = max(3, by_adj - pill_h - 9)

        callout_cls = "d2-pt-callout d2-pt-callout-default" if is_peak else "d2-pt-callout"
        val_label = (
            f'<text x="{cx:.2f}" y="{max(14.0, by_adj - 5):.2f}" text-anchor="middle" '
            f'fill="{"#312E81" if is_peak else "#64748B"}" font-size="10.5" font-weight="700">{cnt}</text>'
            if cnt > 0 and not is_peak else ""
        )

        bars_svg.append(
            f'<g class="d2-pt-group">'
            f'<rect x="{bx:.2f}" y="{by_adj:.2f}" width="{bar_w:.2f}" height="{bh:.2f}" '
            f'rx="7" fill="{fill}" class="d2-act-bar" />'
            f'{val_label}'
            f'<text x="{cx:.2f}" y="{vh - 8:.2f}" text-anchor="middle" '
            f'fill="{lbl_fill}" font-size="11.2" font-weight="{lbl_weight}">{html.escape(dt_lbl)}</text>'
            f'<g class="{callout_cls}" filter="url(#d2ActShadow)">'
            f'<rect x="{pill_x:.2f}" y="{pill_y:.2f}" width="{pill_w:.2f}" height="{pill_h}" '
            f'rx="8" fill="#1E293B" />'
            f'<text x="{pill_x + pill_w / 2:.2f}" y="{pill_y + 17.5:.2f}" text-anchor="middle" font-size="11">'
            f'<tspan fill="#38BDF8" font-weight="600">{star}{html.escape(dt_lbl)}:</tspan> '
            f'<tspan fill="#FFFFFF" font-weight="700">{html.escape(pill_txt)}</tspan>'
            f'</text>'
            f'</g>'
            f'<rect x="{cx - slot_w / 2:.2f}" y="{plot_t:.2f}" width="{slot_w:.2f}" '
            f'height="{plot_h:.2f}" fill="transparent" class="d2-pt-hit" />'
            f'</g>'
        )

    return f"""
    <svg viewBox="0 0 {vw} {vh}" class="d2-svg d2-trend-svg" role="img" aria-label="Grafik Aktivitas 7 Hari">
      <defs>
        <linearGradient id="d2BarGrad" x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stop-color="#38BDF8" />
          <stop offset="100%" stop-color="#2563EB" />
        </linearGradient>
        <linearGradient id="d2BarActiveGrad" x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stop-color="#4F46E5" />
          <stop offset="100%" stop-color="#312E81" />
        </linearGradient>
        <filter id="d2ActShadow" x="-15%" y="-20%" width="130%" height="150%">
          <feDropShadow dx="0" dy="3" stdDeviation="4" flood-color="#0F172A" flood-opacity="0.20" />
        </filter>
      </defs>
      {''.join(grid_parts)}
      {avg_svg}
      {''.join(bars_svg)}
    </svg>
    """


def _build_donut_and_legend(status_rows: list[dict]) -> tuple[str, str]:
    """Visualisasi Donut Chart Distribusi Status Pesanan (rendering SVG/HTML dibantu Gen AI).
    Alasan pemilihan chart oleh DS: memperlihatkan proporsi antrean aktif vs tingkat penyelesaian (%)
    secara instan di bagian tengah lingkaran disertai rincian angka & persentase di grid legend."""
    by_status = {row["status"]: row for row in status_rows}
    total = sum(int(row["value"]) for row in status_rows)
    finished_cnt = int(by_status["finished"]["value"]) if "finished" in by_status else 0
    done_pct = (finished_cnt / total * 100.0) if total > 0 else 0.0

    r = 68.0
    circ = 2.0 * math.pi * r

    ordered_keys = [k for k in DONUT_SLICE_ORDER if k in by_status] + [
        row["status"] for row in status_rows if row["status"] not in DONUT_SLICE_ORDER
    ]

    circles = [
        f'<circle cx="100" cy="100" r="{r}" fill="none" stroke="#F1F5F9" stroke-width="24" />'
    ]
    if total > 0:
        accum = 0.0
        for key in ordered_keys:
            val = int(by_status[key]["value"])
            if val <= 0:
                continue
            label_default = by_status[key].get("label", key)
            disp_label, color = STATUS_META.get(key, (label_default, "#64748B"))
            pct = val / total * 100.0
            seg_len = (val / total) * circ
            tip = html.escape(f"{disp_label}: {fmt_angka(val)} pesanan ({pct:.1f}%)".replace(".", ","))
            circles.append(
                f'<circle class="d2-donut-seg" cx="100" cy="100" r="{r}" fill="none" '
                f'stroke="{color}" stroke-width="24" '
                f'stroke-dasharray="{seg_len:.3f} {max(0.0, circ - seg_len):.3f}" '
                f'stroke-dashoffset="{-accum:.3f}" transform="rotate(-90 100 100)">'
                f'<title>{tip}</title>'
                f'</circle>'
            )
            accum += seg_len

    done_pill = (
        f'<div class="d2-donut-rate">{done_pct:.0f}% Selesai</div>'
        if total > 0 else ""
    )

    donut_svg = f"""
    <div class="d2-donut-wrap">
      <svg viewBox="0 0 200 200" class="d2-donut-svg" role="img" aria-label="Donut Status Pesanan">
        {''.join(circles)}
      </svg>
      <div class="d2-donut-center">
        <div class="d2-donut-num">{html.escape(fmt_angka(total))}</div>
        <div class="d2-donut-lbl">TOTAL</div>
        {done_pill}
      </div>
    </div>
    """

    legend_keys = list(LEGEND_GRID_ORDER)
    for row in status_rows:
        sk = row["status"]
        if sk not in legend_keys and int(row["value"]) > 0:
            legend_keys.append(sk)

    # Cari status dominan untuk diberi penegasan halus pada kartu legend
    dominant_key = max(legend_keys, key=lambda k: int(by_status[k]["value"]) if k in by_status else 0) if total > 0 else ""

    legend_items = []
    for sk in legend_keys:
        val = int(by_status[sk]["value"]) if sk in by_status else 0
        pct = (val / total * 100.0) if total > 0 else 0.0
        fallback_lbl = by_status[sk]["label"] if sk in by_status else sk.title()
        disp_lbl, color = STATUS_META.get(sk, (fallback_lbl, "#64748B"))
        val_str = f"{val:02d}" if 0 < val < 10 else fmt_angka(val)
        pct_str = f"{pct:.0f}%"
        dom_cls = " d2-leg-item-dom" if (sk == dominant_key and val > 0) else ""
        legend_items.append(
            f'<div class="d2-leg-item{dom_cls}">'
            f'  <span class="d2-leg-left">'
            f'    <span class="d2-dot" style="background:{color};"></span>'
            f'    <span class="d2-leg-name">{html.escape(disp_lbl)}</span>'
            f'  </span>'
            f'  <span class="d2-leg-right">'
            f'    <span class="d2-leg-val">{html.escape(val_str)}</span>'
            f'    <span class="d2-leg-pct">{html.escape(pct_str)}</span>'
            f'  </span>'
            f'</div>'
        )

    legend_html = f'<div class="d2-legend-grid">{"".join(legend_items)}</div>'
    return donut_svg, legend_html


def _kpi_delta_html(pct_val: float | None, desc: str, tooltip: str = "", force_indigo: bool = False) -> str:
    esc_desc = html.escape(desc)
    tip_attr = f' title="{html.escape(tooltip)}"' if tooltip else ""
    if force_indigo:
        p_txt = fmt_pct(abs(pct_val or 0.0), with_plus=False) or "0,0%"
        return (
            f'<div class="d2-kpi-foot"{tip_attr}>'
            f'<span class="d2-delta d2-delta-indigo">↗ {p_txt}</span>'
            f'<span class="d2-kpi-desc d2-kpi-desc-wrap">{esc_desc}</span>'
            f'</div>'
        )
    if pct_val is None:
        return (
            f'<div class="d2-kpi-foot"{tip_attr}>'
            f'<span class="d2-delta d2-delta-neutral">—</span>'
            f'<span class="d2-kpi-desc">{esc_desc}</span>'
            f'</div>'
        )
    is_up = pct_val >= 0
    cls = "d2-delta-up" if is_up else "d2-delta-down"
    arrow = "↗" if is_up else "↘"
    p_txt = fmt_pct(abs(pct_val), with_plus=False)
    return (
        f'<div class="d2-kpi-foot"{tip_attr}>'
        f'<span class="d2-delta {cls}">{arrow} {p_txt}</span>'
        f'<span class="d2-kpi-desc">{esc_desc}</span>'
        f'</div>'
    )


def get_dashboard2_filter_css() -> str:
    """Stylesheet CSS global (dibuat dengan bantuan Gen AI) untuk merombak tampilan widget filter
    dan tab bawaan Streamlit agar selaras dengan tipografi & palet warna Web OMS utama."""
    return """<style>
    @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');

    .stApp h1 {
        font-family: 'Plus Jakarta Sans', 'Inter', sans-serif !important;
        font-weight: 800 !important;
        color: #0F172A !important;
        letter-spacing: -0.02em !important;
    }
    .stTabs [data-baseweb="tab-list"] {
        gap: 6px !important;
        background: #EEF2F8 !important;
        padding: 4px !important;
        border-radius: 12px !important;
        width: fit-content !important;
        border: 1px solid #E2E8F0 !important;
        margin-bottom: 8px !important;
    }
    .stTabs [data-baseweb="tab-highlight"],
    .stTabs [data-baseweb="tab-border"] {
        display: none !important;
    }
    .stTabs [data-baseweb="tab"] {
        font-family: 'Plus Jakarta Sans', 'Inter', sans-serif !important;
        font-size: 13px !important;
        font-weight: 600 !important;
        color: #64748B !important;
        border-radius: 9px !important;
        padding: 7px 18px !important;
        height: auto !important;
        background: transparent !important;
    }
    .stTabs [data-baseweb="tab"][aria-selected="true"] {
        background: #FFFFFF !important;
        color: #312E81 !important;
        font-weight: 800 !important;
        box-shadow: 0 1px 4px rgba(15, 23, 42, 0.08) !important;
    }

    .st-key-d1_filter_card,
    .st-key-d2_filter_card {
        background: #FFFFFF !important;
        border: 1px solid #E8EEF6 !important;
        border-radius: 16px !important;
        padding: 14px 18px 16px 18px !important;
        box-shadow: 0 2px 10px rgba(15, 23, 42, 0.028) !important;
        margin-bottom: 8px !important;
        font-family: 'Plus Jakarta Sans', 'Inter', -apple-system, BlinkMacSystemFont, sans-serif !important;
    }
    .st-key-d1_filter_card label,
    .st-key-d1_filter_card [data-testid="stWidgetLabel"] p,
    .st-key-d2_filter_card label,
    .st-key-d2_filter_card [data-testid="stWidgetLabel"] p {
        font-family: 'Plus Jakarta Sans', 'Inter', sans-serif !important;
        font-size: 11.5px !important;
        font-weight: 700 !important;
        color: #64748B !important;
        letter-spacing: 0.01em !important;
    }
    /* Date input & Popover triggers mengikuti tema kartu Dashboard 2 */
    .st-key-d1_filter_card [data-baseweb="input"],
    .st-key-d1_filter_card [data-baseweb="base-input"],
    .st-key-d2_filter_card [data-baseweb="input"],
    .st-key-d2_filter_card [data-baseweb="base-input"] {
        background-color: #F8FAFC !important;
        border: 1px solid #E2E8F0 !important;
        border-radius: 10px !important;
        min-height: 38px !important;
    }
    .st-key-d1_filter_card [data-baseweb="input"] input,
    .st-key-d2_filter_card [data-baseweb="input"] input {
        font-family: 'Plus Jakarta Sans', 'Inter', sans-serif !important;
        font-size: 12.5px !important;
        font-weight: 600 !important;
        color: #0F172A !important;
    }
    .st-key-d1_filter_card [data-testid="stPopover"] > div > button,
    .st-key-d1_filter_card [data-testid="stPopoverButton"],
    .st-key-d1_filter_card button[kind="secondary"],
    .st-key-d2_filter_card [data-testid="stPopover"] > div > button,
    .st-key-d2_filter_card [data-testid="stPopoverButton"],
    .st-key-d2_filter_card button[kind="secondary"] {
        background-color: #F8FAFC !important;
        border: 1px solid #E2E8F0 !important;
        border-radius: 10px !important;
        color: #0F172A !important;
        font-family: 'Plus Jakarta Sans', 'Inter', sans-serif !important;
        font-size: 12.5px !important;
        font-weight: 600 !important;
        min-height: 38px !important;
        padding: 0 12px !important;
        transition: all 0.16s ease !important;
    }
    .st-key-d1_filter_card [data-testid="stPopover"] > div > button:hover,
    .st-key-d1_filter_card button[kind="secondary"]:hover,
    .st-key-d2_filter_card [data-testid="stPopover"] > div > button:hover,
    .st-key-d2_filter_card button[kind="secondary"]:hover {
        background-color: #EFF6FF !important;
        border-color: #BFDBFE !important;
        color: #1E3A8A !important;
    }
    .st-key-d1_filter_card button[kind="primary"],
    .st-key-d2_filter_card button[kind="primary"] {
        background: #312E81 !important;
        border: 1px solid #312E81 !important;
        border-radius: 10px !important;
        color: #FFFFFF !important;
        font-family: 'Plus Jakarta Sans', 'Inter', sans-serif !important;
        font-size: 12.5px !important;
        font-weight: 700 !important;
        min-height: 38px !important;
    }
    .st-key-d1_filter_card button[kind="primary"]:hover,
    .st-key-d2_filter_card button[kind="primary"]:hover {
        background: #3730A3 !important;
        border-color: #3730A3 !important;
    }
    .d2-flt-hdr {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
        flex-wrap: wrap;
        padding-bottom: 10px;
        margin-bottom: 6px;
        border-bottom: 1px solid #F1F5F9;
        font-family: 'Plus Jakarta Sans', 'Inter', sans-serif;
    }
    .d2-flt-hdr-left {
        display: inline-flex;
        align-items: center;
        gap: 9px;
    }
    .d2-flt-ico {
        width: 28px;
        height: 28px;
        border-radius: 8px;
        background: #EEF2FF;
        color: #312E81;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        flex-shrink: 0;
    }
    .d2-flt-title {
        font-size: 13.5px;
        font-weight: 800;
        color: #0F172A;
        letter-spacing: -0.01em;
    }
    .d2-flt-badges {
        display: inline-flex;
        align-items: center;
        gap: 7px;
        flex-wrap: wrap;
    }
    .d2-flt-pill {
        background: #F1F5F9;
        color: #475569;
        border: 1px solid #E2E8F0;
        border-radius: 999px;
        padding: 3px 10px;
        font-size: 11.5px;
        font-weight: 600;
    }
    .d2-flt-pill-active {
        background: #EEF2FF;
        color: #312E81;
        border-color: #C7D2FE;
        font-weight: 700;
    }
    .d2-flt-pill-mock {
        background: #FFFBEB;
        color: #B45309;
        border-color: #FDE68A;
        font-weight: 700;
    }
    .st-key-d1_filter_card [data-testid="stColumn"] [data-testid="stVerticalBlock"],
    .st-key-d2_filter_card [data-testid="stColumn"] [data-testid="stVerticalBlock"] {
        gap: 0.25rem !important;
    }
    .d2-action-lbl {
        font-family: 'Plus Jakarta Sans', 'Inter', sans-serif;
        font-size: 11.5px;
        font-weight: 700;
        color: #64748B;
        margin-bottom: 0;
        line-height: 1.35;
    }
    </style>"""


def build_filter_header_html(
    total_orders: int,
    total_qty: int,
    active_filter_count: int,
    use_mock: bool = False,
) -> str:
    """Header kartu filter (HTML kustom dibantu Gen AI) yang menampilkan ringkasan cakupan data
    aktif serta badge peringatan kuning transparan apabila sedang memakai data contoh (`use_mock=True`)."""
    raw_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="15" height="15" viewBox="0 0 24 24" '
        'fill="none" stroke="#312E81" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">'
        '<polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3"/></svg>'
    )
    svg_b64 = base64.b64encode(raw_svg.encode("utf-8")).decode("ascii")
    ico_svg = f'<img src="data:image/svg+xml;base64,{svg_b64}" width="15" height="15" alt="" style="display:block;" />'
    mock_badge = '<span class="d2-flt-pill d2-flt-pill-mock">Mode Data Contoh (Mock)</span>' if use_mock else ""
    active_badge = (
        f'<span class="d2-flt-pill d2-flt-pill-active">{active_filter_count} filter aktif</span>'
        if active_filter_count > 0
        else '<span class="d2-flt-pill">Semua data aktif</span>'
    )
    scope_txt = f"Menampilkan {fmt_angka(total_orders)} pesanan · {fmt_angka(total_qty)} pcs"
    return (
        f'<div class="d2-flt-hdr">'
        f'  <div class="d2-flt-hdr-left">'
        f'    <span class="d2-flt-ico">{ico_svg}</span>'
        f'    <span class="d2-flt-title">Filter Analisis Pesanan</span>'
        f'  </div>'
        f'  <div class="d2-flt-badges">'
        f'    {mock_badge}'
        f'    {active_badge}'
        f'    <span class="d2-flt-pill">{html.escape(scope_txt)}</span>'
        f'  </div>'
        f'</div>'
    )


def build_dashboard2_html(
    cmp: dict,
    pipe: dict,
    rt: dict,
    a7: list[dict],
    ss: list[dict],
    pp: list[dict],
) -> str:
    """Rakit keseluruhan HTML, CSS, grafik SVG, dan horizontal ranking bar Dashboard 2.
    Catatan: Styling HTML/CSS termasuk tab switcher murni CSS (`<input type='radio'>`) dibuat dengan
    bantuan Gen AI agar pergantian grafik Tren vs Aktivitas 7 Hari berlangsung instan tanpa reload Streamlit."""
    cur = cmp["current"]
    chg = cmp["change_pct"]
    prev_tip = f"Pembanding: {cmp['previous_start']:%d/%m/%Y} – {cmp['previous_end']:%d/%m/%Y}"
    insights = compute_dashboard2_insights(rt=rt, a7=a7, ss=ss, pp=pp, pipe=pipe)

    # ---- SVG Ikon 5 Kartu KPI ----
    ico_sales = (
        '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#0EA5E9" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        '<rect x="2" y="6" width="20" height="12" rx="2.5"/>'
        '<circle cx="12" cy="12" r="2.5"/>'
        '<path d="M6 12h.01M18 12h.01"/>'
        '</svg>'
    )
    ico_orders = (
        '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#3B82F6" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M6 7h12l1 13H5L6 7z"/>'
        '<path d="M9 7V5a3 3 0 0 1 6 0v2"/>'
        '</svg>'
    )
    ico_avg = (
        '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#9333EA" '
        'stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">'
        '<polyline points="22 7 13.5 15.5 8.5 10.5 2 17"/>'
        '<polyline points="16 7 22 7 22 13"/>'
        '</svg>'
    )
    ico_prod = (
        '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#3730A3" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M6 7h12l1 13H5L6 7z"/>'
        '<path d="M9 7V5a3 3 0 0 1 6 0v2"/>'
        '<path d="M9.5 13h5"/>'
        '</svg>'
    )
    ico_ship = (
        '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#10B981" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        '<rect x="1" y="4" width="14" height="12" rx="1.5"/>'
        '<path d="M15 8h4l3 3v5h-7V8z"/>'
        '<circle cx="5.5" cy="18" r="2"/>'
        '<circle cx="18.5" cy="18" r="2"/>'
        '</svg>'
    )

    n_confirmed = int(pipe["confirmed"])
    n_draft = int(pipe["draft"])
    dp_str = f"{n_draft:02d}" if n_draft < 100 else fmt_angka(n_draft)
    kpi5_val_html = (
        f'{html.escape(fmt_angka(n_confirmed))} '
        f'<span class="d2-kpi-subval">/ {html.escape(dp_str)} DP</span>'
    )
    kpi5_foot_html = (
        f'<div class="d2-kpi-foot" title="Pesanan dikonfirmasi (siap) &amp; draft (menunggu DP)">'
        f'<span class="d2-delta d2-delta-up">↗ {html.escape(fmt_angka(n_confirmed))} siap</span>'
        f'<span class="d2-kpi-desc">• {html.escape(fmt_angka(n_draft))} perlu DP</span>'
        f'</div>'
    )

    # ---- Bagian Tren Penjualan & Aktivitas 7 Hari ----
    t_points = rt.get("points", [])
    trend_sub = f"Nilai penjualan dalam juta rupiah ({_period_range_subtitle([p['period'] for p in t_points])})"
    trend_total_txt = fmt_rupiah_inline(float(rt.get("total", 0.0)))
    trend_chg = rt.get("change_pct")
    if trend_chg is not None:
        is_t_up = trend_chg >= 0
        t_badge_cls = "d2-pill-up" if is_t_up else "d2-pill-down"
        t_arrow = "↗" if is_t_up else "↘"
        t_pct_str = fmt_pct(trend_chg, with_plus=True)
        trend_badge_html = f'<span class="d2-growth-pill {t_badge_cls}">{t_arrow} {t_pct_str}</span>'
    else:
        trend_badge_html = ""

    if a7:
        d_first = pd.to_datetime(a7[0]["date"]).strftime("%d %b")
        d_last = pd.to_datetime(a7[-1]["date"]).strftime("%d %b %Y")
        act_sub = f"Jumlah pesanan harian ({d_first} — {d_last})"
        act_orders_total = sum(int(x["orders"]) for x in a7)
        act_rev_total = sum(float(x["revenue"]) for x in a7)
    else:
        act_sub = "Jumlah pesanan dalam 7 hari terakhir"
        act_orders_total = 0
        act_rev_total = 0.0

    trend_svg = _build_trend_svg(t_points)
    activity_svg = _build_activity_svg(a7)
    trend_insight_html = _render_insight_box(insights["trend"])
    act_insight_html = _render_insight_box(insights["activity"])

    # ---- Bagian Status Pesanan (Donut + Legend 2x2 rapat + Insight Operasional) ----
    donut_svg, legend_html = _build_donut_and_legend(ss)
    status_insight_html = _render_insight_box(insights["status"])

    # ---- Bagian Produk Terpopuler ----
    if pp:
        top_prod = pp[0]
        top_badge_txt = f"Kategori Terlaris: {top_prod['label']} ({fmt_product_pct(top_prod['pct'])})"
        prod_rows_html = []
        for idx, row in enumerate(pp):
            lbl = html.escape(str(row["label"]))
            pct_val = float(row["pct"])
            pct_str = html.escape(fmt_product_pct(pct_val))
            cnt_str = html.escape(fmt_angka(row["value"]))
            grad = PRODUCT_BAR_GRADIENTS[idx % len(PRODUCT_BAR_GRADIENTS)]
            pct_cls = "d2-prod-pct d2-prod-pct-top" if idx == 0 else "d2-prod-pct"
            rank_badge = '<span class="d2-rank-pill">#1 Terlaris</span>' if idx == 0 else ""
            width_pct = max(2.2, min(100.0, pct_val))
            tip_left = min(max(width_pct, 16.0), 84.0)
            prod_rows_html.append(
                f'<div class="d2-prod-row">'
                f'  <div class="d2-prod-head">'
                f'    <span class="d2-prod-name-wrap">'
                f'      <span class="d2-prod-name">{lbl}</span>'
                f'      {rank_badge}'
                f'    </span>'
                f'    <span class="d2-prod-meta">'
                f'      <span class="d2-prod-cnt">{cnt_str} pesanan</span>'
                f'      <span class="{pct_cls}">{pct_str}</span>'
                f'    </span>'
                f'  </div>'
                f'  <div class="d2-prod-track">'
                f'    <div class="d2-prod-fill" style="width:{width_pct:.2f}%;background:{grad};"></div>'
                f'  </div>'
                f'  <div class="d2-prod-tip" style="left:{tip_left:.2f}%;">'
                f'    {lbl} : {pct_str} ({cnt_str} pesanan)'
                f'  </div>'
                f'</div>'
            )
        products_body = "".join(prod_rows_html)
    else:
        top_badge_txt = "Kategori Terlaris: -"
        products_body = '<div class="d2-empty">Belum ada data produk untuk filter terpilih.</div>'

    prod_insight_html = _render_insight_box(insights["product"])

    return f"""
<style>
  @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');

  .d2-root, .d2-root * {{
    box-sizing: border-box;
    font-family: 'Plus Jakarta Sans', 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
  }}

  .d2-root {{
    background: #F6F8FC;
    color: #0F172A;
    padding: 4px 2px 12px 2px;
    border-radius: 18px;
    width: 100%;
  }}

  .d2-card {{
    background: #FFFFFF;
    border: 1px solid #E8EEF6;
    border-radius: 16px;
    box-shadow: 0 2px 10px rgba(15, 23, 42, 0.028);
    transition: box-shadow 0.2s ease, transform 0.2s ease;
  }}
  .d2-card:hover {{
    box-shadow: 0 6px 18px rgba(15, 23, 42, 0.05);
  }}

  .d2-kpi-grid {{
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr));
    gap: 14px;
    margin-bottom: 16px;
  }}
  @media (max-width: 1080px) {{
    .d2-kpi-grid {{
      grid-template-columns: repeat(3, minmax(0, 1fr));
    }}
  }}
  @media (max-width: 680px) {{
    .d2-kpi-grid {{
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }}
  }}
  @media (max-width: 440px) {{
    .d2-kpi-grid {{
      grid-template-columns: 1fr;
    }}
  }}

  .d2-kpi-card {{
    padding: 16px 18px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    min-height: 122px;
  }}

  .d2-kpi-top {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 10px;
  }}
  .d2-kpi-title {{
    font-size: 12.5px;
    font-weight: 500;
    color: #64748B;
    line-height: 1.3;
  }}
  .d2-kpi-icon {{
    width: 32px;
    height: 32px;
    border-radius: 10px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }}

  .d2-kpi-val {{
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
  .d2-kpi-subval {{
    font-size: 13px;
    font-weight: 500;
    color: #94A3B8;
    letter-spacing: 0;
    margin-left: 2px;
  }}

  .d2-kpi-foot {{
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 11.5px;
    line-height: 1.25;
    flex-wrap: nowrap;
  }}
  .d2-delta {{
    font-weight: 700;
    white-space: nowrap;
  }}
  .d2-delta-up {{ color: #10B981; }}
  .d2-delta-down {{ color: #EF4444; }}
  .d2-delta-indigo {{ color: #3730A3; }}
  .d2-delta-neutral {{ color: #94A3B8; }}

  .d2-kpi-desc {{
    color: #94A3B8;
    font-weight: 500;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .d2-kpi-desc-wrap {{
    white-space: normal;
    font-size: 11px;
    line-height: 1.15;
  }}

  .d2-mid-grid {{
    display: grid;
    grid-template-columns: minmax(0, 2.05fr) minmax(0, 1fr);
    gap: 16px;
    margin-bottom: 16px;
    align-items: stretch;
  }}
  @media (max-width: 920px) {{
    .d2-mid-grid {{
      grid-template-columns: 1fr;
    }}
  }}

  .d2-panel {{
    padding: 18px 22px;
    display: flex;
    flex-direction: column;
  }}

  .d2-tab-radio {{
    position: absolute;
    opacity: 0;
    pointer-events: none;
  }}

  .d2-panel-head {{
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
  }}
  .d2-h-title {{
    font-size: 16px;
    font-weight: 800;
    color: #0F172A;
    margin: 0 0 3px 0;
    letter-spacing: -0.015em;
  }}
  .d2-h-sub {{
    font-size: 12px;
    font-weight: 500;
    color: #94A3B8;
    margin: 0;
  }}

  .d2-seg-wrap {{
    background: #F1F5F9;
    border: 1px solid #E6ECF5;
    border-radius: 10px;
    padding: 3px;
    display: inline-flex;
    align-items: center;
    gap: 2px;
  }}
  .d2-seg-btn {{
    padding: 6px 13px;
    font-size: 11.5px;
    font-weight: 600;
    color: #64748B;
    border-radius: 7px;
    cursor: pointer;
    user-select: none;
    transition: all 0.16s ease;
    white-space: nowrap;
  }}
  .d2-seg-btn:hover {{
    color: #1E293B;
  }}

  #d2-mode-trend:checked ~ .d2-panel-head .d2-seg-wrap label[for="d2-mode-trend"],
  #d2-mode-act:checked ~ .d2-panel-head .d2-seg-wrap label[for="d2-mode-act"] {{
    background: #FFFFFF;
    color: #312E81;
    font-weight: 700;
    box-shadow: 0 1px 3px rgba(15, 23, 42, 0.08);
  }}

  .d2-view-trend {{
    display: flex;
    flex-direction: column;
    flex: 1;
    justify-content: space-between;
  }}
  .d2-view-act, .d2-head-act {{ display: none; }}
  #d2-mode-act:checked ~ .d2-panel-head .d2-head-trend {{ display: none; }}
  #d2-mode-act:checked ~ .d2-panel-head .d2-head-act {{ display: block; }}
  #d2-mode-act:checked ~ .d2-view-trend {{ display: none; }}
  #d2-mode-act:checked ~ .d2-view-act {{
    display: flex;
    flex-direction: column;
    flex: 1;
    justify-content: space-between;
  }}

  .d2-divider {{
    height: 1px;
    background: #F1F5F9;
    margin: 13px 0 12px 0;
    width: 100%;
  }}

  .d2-summary-bar {{
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 4px;
    flex-wrap: wrap;
  }}
  .d2-cyan-dot {{
    width: 9px;
    height: 9px;
    border-radius: 50%;
    background: #38BDF8;
    display: inline-block;
    flex-shrink: 0;
  }}
  .d2-sum-lbl {{
    font-size: 12.5px;
    font-weight: 500;
    color: #64748B;
  }}
  .d2-sum-val {{
    font-size: 13.5px;
    font-weight: 800;
    color: #0F172A;
    margin-left: 2px;
  }}
  .d2-growth-pill {{
    display: inline-flex;
    align-items: center;
    padding: 2px 8px;
    border-radius: 6px;
    font-size: 11.5px;
    font-weight: 700;
  }}
  .d2-pill-up {{
    background: #ECFDF5;
    color: #10B981;
  }}
  .d2-pill-down {{
    background: #FEF2F2;
    color: #EF4444;
  }}
  .d2-pill-info {{
    background: #EFF6FF;
    color: #1E40AF;
  }}

  .d2-svg {{
    width: 100%;
    max-height: 252px;
    height: auto;
    display: block;
    overflow: visible;
  }}
  .d2-pt-group {{
    cursor: pointer;
  }}
  .d2-pt-ring, .d2-pt-dot, .d2-act-bar {{
    transition: all 0.18s ease;
  }}
  .d2-pt-callout {{
    opacity: 0;
    pointer-events: none;
    transition: opacity 0.16s ease;
  }}
  .d2-pt-callout-default {{
    opacity: 1;
  }}
  .d2-trend-svg:has(.d2-pt-group:hover) .d2-pt-callout-default {{
    opacity: 0;
  }}
  .d2-trend-svg:has(.d2-pt-group:hover) .d2-peak-static {{
    opacity: 0.25;
  }}
  .d2-pt-group:hover .d2-pt-callout {{
    opacity: 1 !important;
  }}
  .d2-pt-group:hover .d2-pt-ring {{
    fill-opacity: 0.14;
  }}
  .d2-pt-group:hover .d2-act-bar {{
    opacity: 0.88;
  }}

  .d2-dots-btn {{
    color: #94A3B8;
    font-size: 18px;
    line-height: 1;
    letter-spacing: 1px;
    padding: 2px 4px;
    user-select: none;
  }}

  /* Donut & Legend dibuat rapat tanpa gap menganga */
  .d2-status-body {{
    flex: 1;
    display: flex;
    flex-direction: column;
    justify-content: flex-start;
    align-items: center;
    gap: 10px;
  }}
  .d2-donut-cluster {{
    width: 100%;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 10px;
  }}
  .d2-donut-wrap {{
    position: relative;
    width: 176px;
    height: 176px;
    margin: 0 auto;
    display: flex;
    align-items: center;
    justify-content: center;
  }}
  .d2-donut-svg {{
    width: 100%;
    height: 100%;
    display: block;
  }}
  .d2-donut-seg {{
    transition: stroke-width 0.18s ease, opacity 0.18s ease;
    cursor: pointer;
  }}
  .d2-donut-seg:hover {{
    stroke-width: 27;
    opacity: 0.92;
  }}
  .d2-donut-center {{
    position: absolute;
    inset: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    pointer-events: none;
  }}
  .d2-donut-num {{
    font-size: 26px;
    font-weight: 800;
    color: #0F172A;
    line-height: 1.05;
    letter-spacing: -0.02em;
  }}
  .d2-donut-lbl {{
    font-size: 9.5px;
    font-weight: 700;
    color: #94A3B8;
    letter-spacing: 0.09em;
    margin-top: 2px;
  }}
  .d2-donut-rate {{
    margin-top: 4px;
    font-size: 10px;
    font-weight: 700;
    color: #059669;
    background: #ECFDF5;
    border: 1px solid #A7F3D0;
    padding: 1px 7px;
    border-radius: 999px;
  }}

  .d2-legend-grid {{
    width: 100%;
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 7px 10px;
  }}
  .d2-leg-item {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    font-size: 11.5px;
    background: #F8FAFC;
    border: 1px solid #EEF2F7;
    border-radius: 9px;
    padding: 6px 9px;
  }}
  .d2-leg-item-dom {{
    background: #F4F6FF;
    border-color: #DBE4FF;
  }}
  .d2-leg-left {{
    display: inline-flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }}
  .d2-dot {{
    width: 8px;
    height: 8px;
    border-radius: 50%;
    flex-shrink: 0;
  }}
  .d2-leg-name {{
    color: #475569;
    font-weight: 600;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .d2-leg-right {{
    display: inline-flex;
    align-items: baseline;
    gap: 4px;
    flex-shrink: 0;
  }}
  .d2-leg-val {{
    color: #0F172A;
    font-weight: 800;
    font-variant-numeric: tabular-nums;
  }}
  .d2-leg-pct {{
    color: #94A3B8;
    font-size: 10.5px;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
  }}

  /* Kotak Wawasan / Insight Bisnis (selaras penuh dengan tema Dashboard 2) */
  .d2-insight {{
    margin-top: 10px;
    padding: 9px 12px;
    border-radius: 11px;
    display: flex;
    align-items: flex-start;
    gap: 9px;
    font-size: 11.8px;
    line-height: 1.45;
    width: 100%;
  }}
  .d2-status-body .d2-insight {{
    margin-top: auto;
  }}
  .d2-insight-info {{
    background: #F5F8FF;
    border: 1px solid #E0E7FF;
    color: #334155;
  }}
  .d2-insight-ok {{
    background: #F0FDF7;
    border: 1px solid #BBF7D0;
    color: #334155;
  }}
  .d2-insight-warn {{
    background: #FFFBEB;
    border: 1px solid #FDE68A;
    color: #334155;
  }}
  .d2-insight-neutral {{
    background: #F8FAFC;
    border: 1px solid #E2E8F0;
    color: #64748B;
  }}
  .d2-insight-badge {{
    display: inline-flex;
    align-items: center;
    gap: 4px;
    font-size: 10.5px;
    font-weight: 800;
    padding: 2px 8px;
    border-radius: 6px;
    white-space: nowrap;
    flex-shrink: 0;
    margin-top: 1px;
  }}
  .d2-insight-info .d2-insight-badge {{
    background: #E0E7FF;
    color: #312E81;
  }}
  .d2-insight-ok .d2-insight-badge {{
    background: #D1FAE5;
    color: #065F46;
  }}
  .d2-insight-warn .d2-insight-badge {{
    background: #FEF3C7;
    color: #92400E;
  }}
  .d2-insight-neutral .d2-insight-badge {{
    background: #E2E8F0;
    color: #475569;
  }}
  .d2-insight-text b {{
    color: #0F172A;
    font-weight: 700;
  }}

  .d2-top-cat-badge {{
    background: #EFF6FF;
    border: 1px solid #DBEAFE;
    color: #1E3A8A;
    font-size: 11.5px;
    font-weight: 700;
    padding: 6px 12px;
    border-radius: 8px;
    white-space: nowrap;
  }}

  .d2-prod-list {{
    margin-top: 16px;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }}
  .d2-prod-row {{
    position: relative;
  }}
  .d2-prod-head {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 6px;
    gap: 12px;
  }}
  .d2-prod-name-wrap {{
    display: inline-flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }}
  .d2-prod-name {{
    font-size: 13px;
    font-weight: 700;
    color: #1E293B;
  }}
  .d2-rank-pill {{
    background: #EEF2FF;
    color: #312E81;
    border: 1px solid #C7D2FE;
    font-size: 10px;
    font-weight: 800;
    padding: 1px 7px;
    border-radius: 999px;
    letter-spacing: 0.01em;
  }}
  .d2-prod-meta {{
    display: inline-flex;
    align-items: center;
    gap: 8px;
    flex-shrink: 0;
  }}
  .d2-prod-cnt {{
    font-size: 11.5px;
    font-weight: 600;
    color: #94A3B8;
    font-variant-numeric: tabular-nums;
  }}
  .d2-prod-pct {{
    font-size: 12.5px;
    font-weight: 700;
    color: #475569;
    font-variant-numeric: tabular-nums;
    min-width: 36px;
    text-align: right;
  }}
  .d2-prod-pct-top {{
    color: #312E81;
    font-weight: 800;
  }}
  .d2-prod-track {{
    width: 100%;
    height: 9px;
    background: #EEF2F7;
    border-radius: 999px;
    overflow: hidden;
  }}
  .d2-prod-fill {{
    height: 100%;
    border-radius: 999px;
    transition: width 0.35s ease, filter 0.18s ease;
  }}
  .d2-prod-row:hover .d2-prod-fill {{
    filter: brightness(1.05);
  }}
  .d2-prod-tip {{
    position: absolute;
    top: 22px;
    transform: translateX(-50%);
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    box-shadow: 0 4px 12px rgba(15, 23, 42, 0.08);
    border-radius: 8px;
    padding: 4px 10px;
    font-size: 11px;
    font-weight: 700;
    color: #0F172A;
    white-space: nowrap;
    opacity: 0;
    pointer-events: none;
    transition: opacity 0.16s ease;
    z-index: 5;
  }}
  .d2-prod-row:hover .d2-prod-tip {{
    opacity: 1;
  }}

  .d2-empty {{
    color: #94A3B8;
    font-size: 13px;
    padding: 16px 0;
    text-align: center;
  }}
</style>

<div class="d2-root" id="d2-dashboard-root">
  <div class="d2-kpi-grid">
    <div class="d2-card d2-kpi-card">
      <div class="d2-kpi-top">
        <span class="d2-kpi-title">Total Penjualan</span>
        <span class="d2-kpi-icon" style="background:#E6F6FE;">{ico_sales}</span>
      </div>
      <div class="d2-kpi-val" title="{html.escape(fmt_rupiah_inline(cur['total_revenue']))}">{html.escape(fmt_rupiah_kpi(cur["total_revenue"]))}</div>
      {_kpi_delta_html(chg["total_revenue"], "vs periode lalu", prev_tip)}
    </div>

    <div class="d2-card d2-kpi-card">
      <div class="d2-kpi-top">
        <span class="d2-kpi-title">Total Pesanan</span>
        <span class="d2-kpi-icon" style="background:#EEF4FF;">{ico_orders}</span>
      </div>
      <div class="d2-kpi-val">{html.escape(fmt_angka(cur["total_pesanan"]))}</div>
      {_kpi_delta_html(chg["total_pesanan"], "vs bulan lalu", prev_tip)}
    </div>

    <div class="d2-card d2-kpi-card">
      <div class="d2-kpi-top">
        <span class="d2-kpi-title">Rata-rata Pesanan</span>
        <span class="d2-kpi-icon" style="background:#F5EEFF;">{ico_avg}</span>
      </div>
      <div class="d2-kpi-val" title="{html.escape(fmt_rupiah_inline(cur['avg_order_value']))}">{html.escape(fmt_rupiah_kpi(cur["avg_order_value"]))}</div>
      {_kpi_delta_html(chg["avg_order_value"], "nilai / pesanan", prev_tip)}
    </div>

    <div class="d2-card d2-kpi-card">
      <div class="d2-kpi-top">
        <span class="d2-kpi-title">Dalam Produksi</span>
        <span class="d2-kpi-icon" style="background:#ECEFFA;">{ico_prod}</span>
      </div>
      <div class="d2-kpi-val">{html.escape(fmt_angka(pipe["dalam_produksi"]))}</div>
      {_kpi_delta_html(pipe["pct_produksi_dari_aktif"], "sedang dikerjakan", "Porsi pesanan produksi terhadap total pesanan aktif", force_indigo=True)}
    </div>

    <div class="d2-card d2-kpi-card">
      <div class="d2-kpi-top">
        <span class="d2-kpi-title">Siap Kirim &amp; DP</span>
        <span class="d2-kpi-icon" style="background:#E6FAF2;">{ico_ship}</span>
      </div>
      <div class="d2-kpi-val">{kpi5_val_html}</div>
      {kpi5_foot_html}
    </div>
  </div>

  <div class="d2-mid-grid">
    <div class="d2-card d2-panel">
      <input type="radio" name="d2_chart_mode" id="d2-mode-trend" class="d2-tab-radio" checked />
      <input type="radio" name="d2_chart_mode" id="d2-mode-act" class="d2-tab-radio" />

      <div class="d2-panel-head">
        <div class="d2-head-trend">
          <h3 class="d2-h-title">Tren Penjualan</h3>
          <p class="d2-h-sub">{html.escape(trend_sub)}</p>
        </div>
        <div class="d2-head-act">
          <h3 class="d2-h-title">Aktivitas (7 Hari)</h3>
          <p class="d2-h-sub">{html.escape(act_sub)}</p>
        </div>

        <div class="d2-seg-wrap">
          <label for="d2-mode-trend" class="d2-seg-btn">Tren Penjualan</label>
          <label for="d2-mode-act" class="d2-seg-btn">Aktivitas (7 Hari)</label>
        </div>
      </div>

      <div class="d2-divider"></div>

      <div class="d2-view-trend">
        <div>
          <div class="d2-summary-bar">
            <span class="d2-cyan-dot"></span>
            <span class="d2-sum-lbl">Total Nilai Transaksi</span>
            <span class="d2-sum-val">{html.escape(trend_total_txt)}</span>
            {trend_badge_html}
          </div>
          {trend_svg}
        </div>
        {trend_insight_html}
      </div>

      <div class="d2-view-act">
        <div>
          <div class="d2-summary-bar">
            <span class="d2-cyan-dot"></span>
            <span class="d2-sum-lbl">Total Pesanan 7 Hari</span>
            <span class="d2-sum-val">{html.escape(fmt_angka(act_orders_total))} pesanan</span>
            <span class="d2-growth-pill d2-pill-info">{html.escape(fmt_rupiah_inline(act_rev_total))}</span>
          </div>
          {activity_svg}
        </div>
        {act_insight_html}
      </div>
    </div>

    <div class="d2-card d2-panel">
      <div class="d2-panel-head">
        <div>
          <h3 class="d2-h-title">Status Pesanan</h3>
          <p class="d2-h-sub">Distribusi pesanan aktif &amp; selesai</p>
        </div>
        <span class="d2-dots-btn" aria-hidden="true">•••</span>
      </div>

      <div class="d2-divider"></div>

      <div class="d2-status-body">
        <div class="d2-donut-cluster">
          {donut_svg}
          {legend_html}
        </div>
        {status_insight_html}
      </div>
    </div>
  </div>

  <div class="d2-card d2-panel">
    <div class="d2-panel-head">
      <div>
        <h3 class="d2-h-title">Produk Terpopuler</h3>
        <p class="d2-h-sub">Pangsa frekuensi pesanan per kategori produk (1 pesanan bisa &gt;1 produk)</p>
      </div>
      <span class="d2-top-cat-badge">{html.escape(top_badge_txt)}</span>
    </div>

    <div class="d2-prod-list">
      {products_body}
    </div>
    {prod_insight_html}
  </div>
</div>
"""


# ---------- Utilitas URL Query & Integrasi Embed Iframe ke Web OMS Utama ----------
def get_iframe_target(params: dict | object) -> int | None:
    """Baca parameter URL (`?view=1` atau `?view=2`) untuk menentukan apakah dashboard diminta
    tampil dalam mode embed `<iframe>` tanpa sidebar/header oleh aplikasi Web OMS."""
    getter = params.get if hasattr(params, "get") else lambda k, d="": d
    view = str(getter("view", "") or getter("dashboard", "") or getter("tab", "")).strip().lower()
    iframe = str(getter("iframe", "") or getter("mode", "")).strip().lower()
    if view in {"1", "dashboard1", "main"}:
        return 1
    if view in {"2", "dashboard2", "alt"} or iframe in {"1", "true", "yes", "iframe"}:
        return 2
    return None


def is_iframe_query(params: dict | object) -> bool:
    """Deteksi mode embed iframe Dashboard 2 (?view=2, ?dashboard=2, ?iframe=1, dll)."""
    return get_iframe_target(params) == 2


def parse_csv_query(params: dict | object, key: str) -> list[str]:
    """Parse parameter query comma-separated (mis. ?status=production,finished)."""
    getter = params.get if hasattr(params, "get") else lambda k, d="": d
    raw_val = str(getter(key, "")).strip()
    if not raw_val:
        return []
    return [item.strip() for item in raw_val.split(",") if item.strip()]


def summarize_filter_selection(selected: list[str], all_options: list[str],
                               empty_means_all: bool = True,
                               label_map: dict[str, str] | None = None,
                               all_label: str = "Semua") -> str:
    """Ringkas teks pada tombol dropdown filter agar tetap satu baris rapi."""
    fmt = (lambda x: label_map.get(x, x)) if label_map else (lambda x: x)
    if not selected:
        return all_label if empty_means_all else "Tidak ada (0)"
    if len(selected) == len(all_options) and len(all_options) > 0:
        return f"{all_label} ({len(selected)})"
    if len(selected) == 1:
        txt = fmt(selected[0])
        return txt if len(txt) <= 20 else txt[:18] + "…"
    first = fmt(selected[0])
    if len(first) > 13:
        first = first[:12] + "…"
    return f"{first} +{len(selected) - 1}"


def wrap_for_streamlit_html(markup: str) -> str:
    """Pembungkus Base64 + ResizeObserver JS (dibuat dengan bantuan Gen AI untuk integrasi Web OMS):
    1. Me-mount HTML/SVG secara utuh agar elemen interaktif CSS tidak terpotong sanitizer DOMPurify Streamlit.
    2. Mengirim tinggi konten terbaru via `window.parent.postMessage` ke Web OMS induk agar tinggi
       `<iframe>` menyesuaikan otomatis tanpa menghasilkan double-scrollbar."""
    b64 = base64.b64encode(markup.encode("utf-8")).decode("ascii")
    uid = hashlib.md5(b64.encode("ascii")).hexdigest()[:10]
    mount_id = f"d2-mount-{uid}"
    return f"""<div id="{mount_id}" class="d2-mount-point"></div>
<script>
(function () {{
  var mount = document.getElementById("{mount_id}");
  if (!mount) return;
  var bin = window.atob("{b64}");
  var len = bin.length;
  var bytes = new Uint8Array(len);
  var idx = 0;
  while (idx !== len) {{
    bytes[idx] = bin.charCodeAt(idx);
    idx = idx + 1;
  }}
  mount.innerHTML = new TextDecoder("utf-8").decode(bytes);
  var root = mount.firstElementChild || mount;
  if (root && typeof ResizeObserver !== "undefined") {{
    var container = root.closest('[data-testid="stMainBlockContainer"]')
      || root.closest(".block-container")
      || root;
    var postHeight = function () {{
      var rect = container.getBoundingClientRect();
      var rawH = Math.max(rect.height + Math.max(0, rect.top), container.scrollHeight || 0);
      var msg = {{
        type: "dashboard2-resize",
        height: Math.ceil(rawH + 56)
      }};
      if (window.parent && window.parent !== window) {{
        window.parent.postMessage(msg, "*");
      }}
      if (window.top && window.top !== window && window.top !== window.parent) {{
        window.top.postMessage(msg, "*");
      }}
    }};
    new ResizeObserver(postHeight).observe(container);
    postHeight();
    window.setTimeout(postHeight, 200);
    window.setTimeout(postHeight, 700);
  }}
}})();
</script>"""
