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
│   ├── mock.py           # generator data contoh (bentuknya kurang lebih sama dengan data backend)
│   ├── data_source.py    # satu-satunya pintu data: mock atau HTTP ke Express
│   └── calculations.py   # fungsi hitung murni (DataFrame masuk, hasil keluar)
├── dashboard/
│   └── app.py            # aplikasi Streamlit
├── tests/
│   └── test_calculations.py
├── requirements.txt
└── .env.example
```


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

