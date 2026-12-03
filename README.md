# Dashboard Penjualan UMKM Bordir

Dashboard Streamlit untuk memantau penjualan UMKM jasa bordir/sablon pakaian dan aksesoris.
Data diambil dari backend Express.js (atau data contoh/mock selama backend belum siap).

Metrik utama adalah **Revenue** (`line_total`, nilai pesanan). Bukan laba dan bukan uang yang sudah diterima, karena data HPP tidak tersedia.

## Isi dashboard

- **KPI:** Total Pesanan, Total Revenue, Total Quantity, Rata-rata Nilai Pesanan
- **Tren Penjualan:** line chart revenue per bulan
- **Revenue per Tahun:** bar chart
- **Produk Terlaris:** pie chart (berdasarkan quantity)
- **Treemap:** produk ke material (berdasarkan revenue)
- **Jenis Teknik:** pie chart (berdasarkan jumlah pesanan)
- **Filter (sidebar):** periode, status pesanan, jenis produk, teknik

## Struktur project

```
.
├── core/
│   ├── mock.py           # generator data contoh (bentuknya sama dengan data backend)
│   ├── data_source.py    # satu-satunya pintu data: mock atau HTTP ke Express
│   └── calculations.py   # fungsi hitung murni (DataFrame masuk, hasil keluar)
├── dashboard/
│   └── app.py            # aplikasi Streamlit
├── tests/
│   └── test_calculations.py
├── requirements.txt
└── .env.example
```

`core/` tidak tahu soal Streamlit. Nanti FastAPI (untuk React) bisa memakai fungsi yang sama, jadi hitungannya cukup ditulis sekali.

## Cara menjalankan

Semua perintah dijalankan dari **folder root project** (folder yang berisi `core/` dan `dashboard/`).

### 1. Siapkan Python

Butuh Python 3.10 atau lebih baru. Cek dengan `python --version`.

### 2. Buat virtual environment dan install dependency

macOS / Linux:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Windows (PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Kalau PowerShell menolak menjalankan script aktivasi, jalankan sekali:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

Di CMD, aktivasinya `.venv\Scripts\activate.bat`.

### 3. Atur konfigurasi

```bash
copy .env.example .env       
```

Isi default (`USE_MOCK=true`) sudah cukup untuk mencoba dashboard dengan data contoh.

> Kode tidak membaca file `.env` otomatis. Variabel diambil dari environment, jadi set lewat terminal (lihat bagian "Pindah ke data asli") atau pasang `python-dotenv` kalau mau memakai file `.env`. Tanpa variabel apa pun, aplikasi berjalan dengan mock.

### 4. Jalankan tes (opsional, disarankan)

```bash
python -m pytest tests/ -v
```

Harusnya 10 tes lolos.

### 5. Jalankan dashboard

```bash
streamlit run dashboard/app.py
```

Browser akan terbuka di `http://localhost:8501`. Kalau tidak terbuka otomatis, buka alamat itu manual.

Di sidebar akan muncul peringatan "Mode data contoh (mock)", tandanya dashboard memakai data dummy.

## Pindah ke data asli (setelah backend siap)

Set environment variable lalu jalankan ulang Streamlit.

macOS / Linux:

```bash
export USE_MOCK=false
export EXPRESS_URL=http://localhost:3000
export EXPRESS_TOKEN=isi_token_jika_ada
streamlit run dashboard/app.py
```

Windows (PowerShell):

```powershell
$env:USE_MOCK="false"
$env:EXPRESS_URL="http://localhost:3000"
$env:EXPRESS_TOKEN="isi_token_jika_ada"
streamlit run dashboard/app.py
```

### Kontrak endpoint yang dibutuhkan dari backend

`GET {EXPRESS_URL}/reports/order-items` mengembalikan array JSON, satu objek per baris `order_items`:

| Field | Sumber | Catatan |
|---|---|---|
| order_id | orders.id | |
| order_code | orders.order_code | |
| order_date | orders.order_date | format `YYYY-MM-DD` |
| status | orders.status | |
| produk | products.name | boleh null |
| teknik | product_print_configs.name | boleh null |
| material | order_items.material | boleh null |
| is_grosir_applied | order_items.is_grosir_applied | boolean |
| quantity | order_items.total_qty | angka |
| line_total | order_items.line_total | angka |

Join: `order_items` JOIN `orders`, lalu LEFT JOIN `products` dan `product_print_configs`.
Parameter `start` dan `end` (opsional) memfilter `orders.order_date`.

Kalau bentuk data dari backend nanti berbeda, cukup ubah mapping di `core/data_source.py`. Kode chart tidak perlu disentuh.

## Hal yang perlu disesuaikan

- **Nilai status pesanan:** `DEFAULT_EXCLUDED_STATUS` di `core/calculations.py` saat ini `("cancelled",)`. Ganti sesuai nilai asli di database, kalau tidak pesanan batal ikut terhitung ke revenue.
- **Data contoh:** bagian "Asumsi" di atas `core/mock.py` (daftar produk, teknik, status) bisa diubah supaya mirip data asli.
- **Cache:** data di-cache 5 menit. Tombol "Refresh data" di sidebar untuk mengambil ulang.

## Troubleshooting

| Masalah | Penyebab / solusi |
|---|---|
| `ModuleNotFoundError: No module named 'core'` | Jalankan dari folder root, bukan dari dalam `dashboard/` |
| `TypeError` terkait `width` atau `use_container_width` | Versi Streamlit terlalu lama. `pip install -U streamlit` |
| Gagal mengambil data dari backend | Cek `EXPRESS_URL`, backend sudah jalan, token benar, dan endpoint bisa diakses dari mesin ini |
| Grafik kosong | Filter terlalu ketat, atau semua pesanan berstatus yang dikecualikan |
| Angka revenue terlihat aneh (string) | Postgres `numeric` kadang dikirim sebagai string. Sudah dikonversi di `data_source.py`, tapi pastikan field bukan teks non-angka |