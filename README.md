# Dashboard Analitik Penjualan & Operasional UMKM

Aplikasi dashboard interaktif berbasis **Streamlit** untuk memvisualisasikan performa penjualan, distribusi produk & bahan, serta status antrean produksi berdasarkan data transaksi pesanan dari REST API (`GET /api/orders`).

Proyek ini memisahkan logika pengolahan data & perhitungan metrik (`core/`) dari komponen tampilan (`dashboard/`), serta mendukung mode tampilan penuh maupun mode *embed* (`<iframe>`) tanpa *sidebar/header* bawaan Streamlit.

---

## Ringkasan Fitur Dashboard

Dashboard terdiri dari **2 tampilan analitik** yang dilengkapi filter terpadu (Periode Tanggal, Status Pesanan, Jenis Produk, dan Teknik Pengerjaan):

### 1. Dashboard 1 — Saran dari Advisor (`?view=1`)
- **4 Kartu KPI + Perbandingan Periode Sebelumnya:** Total Pesanan Unik, Total Revenue, Total Quantity (`pcs`), dan Rata-rata Nilai Pesanan (*Average Order Value*).
- **Tren Penjualan Bulanan:** Grafik garis (*spline area*) omzet per bulan disertai garis rata-rata dan penanda puncak penjualan.
- **Total Pesanan per Tahun:** Grafik batang jumlah pesanan unik tahunan (*Year-over-Year*).
- **Produk Terlaris (Quantity):** *Donut chart* porsi jumlah produksi (`pcs`) per kategori produk.
- **Revenue Produk → Material:** *Treemap* kontribusi omzet berdasarkan kombinasi jenis produk dan bahan baku.
- **Jenis Teknik:** *Donut chart* distribusi jumlah pesanan berdasarkan metode pengerjaan (Sablon/Bordir).

### 2. Dashboard 2 — Mengikuti mockup UI/UX (`?view=2`)
- **5 Kartu KPI Finansial & Antrean Aktif:** Total Penjualan, Total Pesanan, Rata-rata Pesanan, Pesanan **Dalam Produksi**, serta Pesanan **Siap Kirim & Menunggu DP**.
- **Tren Penjualan (6 Bulan) & Aktivitas Harian (7 Hari):** Grafik dengan tombol *switch* instan antara tren menengah dan frekuensi pesanan harian 7 hari terakhir.
- **Status Pesanan:** *Donut chart* proporsi status pesanan aktif vs persentase pesanan selesai.
- **Produk Terpopuler:** *Horizontal progress bar* persentase kontribusi pesanan per kategori produk.
- **Insight Otomatis:** Ringkasan teks otomatis di bawah setiap grafik yang dihitung langsung dari angka data terpilih.

---

## Tech Stack, Library, & Tools

| Kategori | Teknologi / Library | Kegunaan dalam Proyek |
| :--- | :--- | :--- |
| **Bahasa Pemrograman** | Python (`>= 3.10`) | Bahasa utama pengolahan data dan logika aplikasi |
| **Dashboard Framework** | `streamlit` (`>= 1.50`) | Kerangka web dashboard, *session state*, filter interaktif, & *caching* data |
| **Pengolahan Data** | `pandas` (`>= 2.0`) | Pembersihan nilai kosong, konversi tipe data, filter, & agregasi metrik KPI/grafik |
| **HTTP Client** | `requests` (`>= 2.31`) | Mengambil data pesanan berformat JSON dari endpoint REST API (`GET /api/orders`) |
| **Visualisasi & UI** | `SVG` + `HTML/CSS` | Komponen kartu UI dan grafik vektor kustom agar tampilan ringan & responsif |
| **Testing** | `pytest` (`>= 8.0`) | Unit test otomatis untuk memvalidasi akurasi fungsi perhitungan dan normalisasi API |
| **Tools Pendukung** | `venv`, `.env`, `Git` | Isolasi environment Python, konfigurasi variabel koneksi API, dan kontrol versi |

---

## Struktur Proyek

```text
.
├── .streamlit/
│   └── config.toml               # Konfigurasi tema warna & tampilan minimal toolbar Streamlit
├── core/
│   ├── data_source.py            # Pengambilan data JSON dari REST API & normalisasi ke DataFrame Pandas
│   ├── calculations.py           # Pembersihan data (clean) & fungsi perhitungan KPI serta agregasi grafik
│   └── mock.py                   # Generator data dummy opsional untuk pengujian saat API belum menyala
├── dashboard/
│   ├── app.py                    # Aplikasi utama Streamlit (caching, filter, & mode tampilan iframe)
│   ├── dashboard1_ui.py          # Perhitungan teks insight & komponen visualisasi Dashboard 1
│   └── dashboard2_ui.py          # Perhitungan teks insight, komponen visualisasi Dashboard 2, & helper iframe
├── tests/
│   ├── test_calculations.py      # Unit test fungsi perhitungan KPI & agregasi
│   ├── test_api_data_source.py   # Unit test normalisasi payload API & konversi tanggal
│   ├── test_dashboard1_ui.py     # Unit test komponen & insight Dashboard 1
│   └── test_dashboard2_ui.py     # Unit test komponen, insight, & parameter URL Dashboard 2
├── .env.example                  # Contoh file konfigurasi environment
├── requirements.txt              # Daftar library Python yang dibutuhkan
└── README.md                     # Dokumentasi proyek
```

---

## Cara Instalasi & Menjalankan Streamlit

> **Penting:** Jalankan seluruh perintah di bawah ini dari **folder root proyek ini** (folder yang berisi `core/`, `dashboard/`, dan `requirements.txt`).

### 1. Cek Instalasi Python
Pastikan **Python 3.10 atau lebih baru** sudah terinstal:

```bash
python --version
```

### 2. Buat & Aktifkan Virtual Environment (`.venv`)
Membuat *virtual environment* agar instalasi Streamlit terisolasi dan tidak bentrok dengan paket Python lain di komputer.

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```
*(Jika PowerShell memblokir aktivasi script, jalankan perintah ini satu kali lalu ulangi perintah aktivasi di atas:)*
```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

**Windows (CMD):**
```cmd
python -m venv .venv
.venv\Scripts\activate.bat
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install Streamlit & Library Pendukung
Setelah `.venv` aktif (muncul tanda `(.venv)` di terminal), jalankan:

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Cek apakah Streamlit sudah berhasil terpasang:
```bash
streamlit --version
```

### 4. Konfigurasi File `.env`
Salin template `.env.example` menjadi file `.env`:

- **Windows (PowerShell / CMD):**
  ```powershell
  copy .env.example .env
  ```
- **macOS / Linux:**
  ```bash
  cp .env.example .env
  ```

Atur isi `.env` sesuai kebutuhan:

**A. Terhubung ke REST API (Konfigurasi Utama):**
```env
DATA_SOURCE=api
EXPRESS_URL=http://localhost:5000
DS_SERVICE_API_KEY=
EXPRESS_TOKEN=
EXPRESS_EMAIL=
EXPRESS_PASSWORD=
USE_MOCK=false
```
*(Pastikan server backend API sudah berjalan di `EXPRESS_URL`. Isi `DS_SERVICE_API_KEY` untuk autentikasi menggunakan header `x-api-key`, atau gunakan `EXPRESS_TOKEN` / `EXPRESS_EMAIL` dan `EXPRESS_PASSWORD` jika menggunakan JWT).*

**B. Mode Uji Coba Tanpa API (Data Dummy / Mock):**
Jika ingin mencoba tampilan Streamlit saat server API sedang tidak menyala, ubah `USE_MOCK` menjadi `true`:
```env
DATA_SOURCE=mock
USE_MOCK=true
```
*(Pada mode ini dashboard akan menampilkan penanda **"Mode Data Contoh (Mock)"**).*

### 5. Jalankan Aplikasi Streamlit
Jalankan perintah berikut dari root folder proyek:

```bash
streamlit run dashboard/app.py
```

Akses dashboard melalui browser:
- **Tampilan Standar (Sidebar + 2 Tab):** `http://localhost:8501`
- **Tampilan Tanpa Header/Sidebar (Mode Embed `<iframe>`):**
  - Dashboard 1: `http://localhost:8501/?view=1`
  - Dashboard 2: `http://localhost:8501/?view=2`
- Tekan **`Ctrl + C`** pada terminal untuk menghentikan Streamlit.

### 6. Menjalankan Unit Test (Opsional)
Untuk memastikan seluruh perhitungan metrik dan pemrosesan data API berjalan normal:

```bash
python -m pytest tests/test_calculations.py tests/test_api_data_source.py tests/test_dashboard1_ui.py tests/test_dashboard2_ui.py -v
```

---

## Pemetaan Data dari API (`GET /api/orders`)

Modul `core/data_source.py` mengambil respons JSON pesanan beserta daftar `items`-nya dari API, lalu meratakannya menjadi `DataFrame` dengan kolom berikut untuk dihitung oleh `core/calculations.py`:

| Kolom DataFrame | Sumber Field JSON API | Keterangan |
| :--- | :--- | :--- |
| `order_id` | `order.dbId` / `order.order_id` | ID unik pesanan (mencegah *double-count* pada pesanan multi-item) |
| `order_code` | `order.id` / `order.order_number` | Nomor kode pesanan (misal `QAOS-202612-001`) |
| `order_date` | `order.rawOrderDate` / `order.date` | Tanggal pesanan (dikonversi ke zona waktu `Asia/Jakarta`) |
| `status` | `order.status` | Dipetakan ke `draft`, `confirmed`, `production`, `finished`, `cancelled` |
| `produk` | `items[].product_name` | Nama kategori produk (diisi `Tidak diketahui` jika `null`) |
| `teknik` | `items[].custom_method` / `custom_print_notes` | Metode sablon/bordir (diisi `Tidak diketahui` jika `null`) |
| `material` | `items[].material` | Jenis bahan baku (diisi `Tidak diketahui` jika `null`) |
| `is_grosir_applied` | `items[].price_tier == "GROSIR"` | Penanda harga grosir (`bool`) |
| `quantity` | `items[].quantity` (`total_qty`) | Kuantitas item (`pcs`) |
| `line_total` | `items[].line_total` | Nilai subtotal item dalam Rupiah (**Revenue**) |

---

## Troubleshooting

| Masalah | Penyebab & Solusi |
| :--- | :--- |
| `ModuleNotFoundError: No module named 'core'` | Perintah dijalankan dari dalam folder `dashboard/`. Kembali ke **folder root proyek**, lalu jalankan `streamlit run dashboard/app.py`. |
| `'streamlit' is not recognized...` | `.venv` belum aktif atau dependensi belum terpasang. Aktifkan `.venv` terlebih dahulu atau jalankan `python -m streamlit run dashboard/app.py`. |
| `Tidak dapat terhubung ke API backend...` | Server API di `EXPRESS_URL` belum dinyalakan. Nyalakan server API terlebih dahulu, atau set `USE_MOCK=true` di `.env` untuk mode uji coba. |
| `TypeError` terkait parameter `width` | Versi Streamlit terlalu lama (`< 1.50`). Jalankan `pip install -U "streamlit>=1.50"`. |
