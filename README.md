# Laundry Management System

## Backend

Backend API menggunakan FastAPI, SQLAlchemy 2.x, PyMySQL, dan MySQL 8.
Database `laundry_management` harus sudah tersedia; backend tidak membuat
database atau mengubah skemanya.

### Persiapan

1. Pastikan Python 3.10 atau lebih baru dan MySQL 8 tersedia.
2. Jika `.env` belum ada, salin `.env.example` menjadi `.env`; jangan menimpa
   konfigurasi lokal yang sudah ada.
3. Isi `DATABASE_URL` dengan URL MySQL lokal yang benar. Jangan commit `.env`.
   Jika memakai Docker Compose untuk MySQL, isi juga variabel `MYSQL_*` dengan
   konfigurasi yang sesuai.
4. Atur `JWT_SECRET_KEY` di `.env` dengan secret acak minimal 32 byte. Buat
   nilainya secara lokal, misalnya dengan `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
   `JWT_ALGORITHM` saat ini harus `HS256`; `JWT_ACCESS_TOKEN_EXPIRE_MINUTES`
   mengatur masa berlaku access token.
5. Instal dependency backend:

   ```powershell
   python -m pip install -r backend/requirements.txt
   ```

### Menjalankan API

Jalankan dari root repository:

```powershell
python -m uvicorn app.main:app --app-dir backend --reload
```

Server berjalan di `http://127.0.0.1:8000`. Endpoint pemeriksaan:

- `GET /health` — memeriksa bahwa aplikasi berjalan.
- `GET /health/database` — menjalankan `SELECT 1` untuk memeriksa koneksi DB.
- `POST /api/v1/auth/login` — login Admin dan memperoleh JWT.
- `GET /api/v1/auth/me` — melihat data Admin terautentikasi.
- `GET /api/v1/customers` — daftar pelanggan dengan `page`, `page_size`, dan
  `search` (nama atau nomor telepon). Operasi Customer lainnya tersedia di
  `/api/v1/customers/{customer_id}`.
- `GET /api/v1/services` — daftar layanan dengan pagination, `search`, dan
  filter `is_active`. Operasi Service lainnya tersedia di
  `/api/v1/services/{service_id}`; DELETE menonaktifkan layanan.
- `GET /api/v1/orders` — daftar pesanan dengan pagination, pencarian kode/nama
  pelanggan, filter `status`, `date_from`, dan `date_to`.
- `GET /api/v1/orders/{order_id}` — detail pesanan beserta pelanggan, layanan
  dan snapshot harga; informasi redemption promosi lama ditampilkan jika ada.
- `POST /api/v1/orders` — membuat pesanan dengan minimal satu detail.
- `PATCH /api/v1/orders/{order_id}/status` — mengubah status pesanan.

Semua endpoint Customer, Service, dan Order memerlukan Bearer token Admin.
Untuk membuat pesanan, `order_code` harus unik. `admin_id` diambil dari Admin
yang terautentikasi; klien hanya mengirim customer dan detail layanan. Harga,
subtotal, diskon, total, dan status awal dihitung/ditetapkan backend.

Contoh body `POST /api/v1/orders`:

```json
{
  "order_code": "ORD-EXAMPLE-001",
  "customer_id": 1,
  "details": [
    {
      "service_id": 1,
      "quantity": "2.00",
      "description": null
    }
  ],
  "estimated_completion": null,
  "notes": null
}
```

Response `201 Created` memiliki bentuk ringkas berikut:

```json
{
  "id": 1,
  "order_code": "ORD-EXAMPLE-001",
  "customer": {"id": 1, "name": "Nama Pelanggan", "phone": "08..."},
  "subtotal": "24000.00",
  "discount_amount": "0.00",
  "total_amount": "24000.00",
  "status": "Menunggu",
  "details": [
    {
      "service_id": 1,
      "quantity": "2.00",
      "unit_price": "12000.00",
      "subtotal": "24000.00",
      "service": {"service_name": "Cuci", "unit": "kg"}
    }
  ],
  "promo_redemption": null
}
```

Setiap detail memuat harga snapshot dari database dan subtotal. Pembuatan
pesanan tidak membuat pembayaran atau menerapkan promosi. Informasi redemption
yang sudah tercatat hanya ditampilkan pada detail pesanan. Subtotal detail
dibulatkan ke dua angka desimal dengan metode half-up.

Status yang diterima `PATCH /api/v1/orders/{order_id}/status`:
`Menunggu`, `Diproses`, `Siap Diambil`, `Selesai`, atau `Dibatalkan`.
Body: `{"status": "Diproses"}`; response berisi pesanan beserta detailnya.

### Payment API

Semua endpoint Payment juga memerlukan Bearer token Admin:

- `GET /api/v1/payments` — pagination; filter opsional `order_id`,
  `payment_status`, `date_from`, dan `date_to` (`payment_date`).
- `GET /api/v1/payments/{payment_id}` — pembayaran beserta ringkasan pesanan.
- `GET /api/v1/orders/{order_id}/payments` — riwayat, total pembayaran
  `BERHASIL`, dan sisa tagihan.
- `POST /api/v1/orders/{order_id}/payments` — mencatat pembayaran.
- `PATCH /api/v1/payments/{payment_id}/status` — mengubah status pembayaran.

Contoh body POST:

```json
{
  "amount": "25000.00",
  "payment_method": "TRANSFER",
  "notes": "Pembayaran DP"
}
```

`amount` wajib lebih dari nol dan tidak boleh melebihi sisa tagihan.
`payment_status` tidak dikirim saat POST: status awal mengikuti default database
`BERHASIL`, dan tanggal mengikuti `CURRENT_TIMESTAMP`. Metode pembayaran
disimpan sebagai string maksimum 30 karakter; database tidak memiliki enum atau
constraint metode. Nilai yang didokumentasikan database meliputi `CASH`,
`TRANSFER`, dan `QRIS`; default-nya `CASH`.
Tabel `payments` tidak memiliki kolom Admin pencatat; autentikasi Admin tetap
wajib, tetapi identitas pencatat tidak dapat disimpan tanpa perubahan skema.

Contoh bentuk response POST:

```json
{
  "id": 1,
  "order_id": 1,
  "amount": "25000.00",
  "payment_method": "TRANSFER",
  "payment_status": "BERHASIL",
  "payment_date": "2026-12-04T10:00:00",
  "notes": "Pembayaran DP",
  "created_at": "2026-12-04T10:00:00",
  "order": {
    "id": 1,
    "order_code": "ORD-EXAMPLE-001",
    "status": "Menunggu",
    "total_amount": "50000.00"
  }
}
```

Contoh response `GET /api/v1/orders/{order_id}/payments`:

```json
{
  "order": {
    "id": 1,
    "order_code": "ORD-EXAMPLE-001",
    "status": "Menunggu",
    "total_amount": "50000.00"
  },
  "payments": [],
  "total_paid": "0.00",
  "remaining_balance": "50000.00"
}
```

Status yang dibatasi database: `BERHASIL`, `MENUNGGU`, `GAGAL`, dan
`DIBATALKAN`. Total pembayaran dan sisa tagihan hanya menghitung `BERHASIL`.
Status tujuan harus termasuk nilai tersebut dan perubahan yang membuat total
pembayaran berhasil melampaui total pesanan ditolak. Database tidak menetapkan
transition matrix status. Pesanan `Selesai` atau `Dibatalkan` tidak menerima
pembayaran baru. Data pembayaran tidak dihapus.

Body PATCH status: `{"payment_status": "GAGAL"}`.

### Promotion Management API

Semua endpoint Promotion memerlukan Bearer token Admin. Admin pembuat diambil
dari token, bukan dari request.

- `GET /api/v1/promotions` — pagination; pencarian `search` pada nama/kode,
  filter `is_active`, dan filter periode `date_from`/`date_to` (promosi yang
  periodenya beririsan dengan rentang tersebut).
- `GET /api/v1/promotions/{promotion_id}` — detail beserta layanan terkait.
- `POST /api/v1/promotions` — membuat promosi dan relasi layanan dalam satu
  transaksi.
- `PATCH /api/v1/promotions/{promotion_id}` — mengubah field yang dikirim;
  `service_ids` yang dikirim mengganti seluruh daftar layanan, `[]` menghapus
  pembatasan layanan, sedangkan field yang tidak dikirim tetap.
- `DELETE /api/v1/promotions/{promotion_id}` — menghapus promosi yang belum
  digunakan; mengembalikan `409` jika sudah memiliki redemption.
- `POST /api/v1/promotions/validate` — memvalidasi promosi terhadap order dan
  memberi preview tanpa mengubah order atau membuat redemption.
- `GET /api/v1/promotions/{promotion_id}/redemptions` — riwayat redemption
  berpaginasi dengan informasi order.

Contoh body POST promosi:

```json
{
  "promo_name": "Diskon Akhir Pekan",
  "promo_code": "WEEKEND20",
  "description": "Potongan untuk layanan tertentu",
  "discount_type": "PERCENTAGE",
  "discount_value": "20.00",
  "minimum_transaction": "50000.00",
  "maximum_discount": "15000.00",
  "start_date": "2026-12-01T00:00:00",
  "end_date": "2026-12-31T23:59:59",
  "usage_limit": 100,
  "is_active": true,
  "service_ids": [1, 2]
}
```

Contoh response `201 Created`:

```json
{
  "id": 1,
  "admin_id": 1,
  "promo_name": "Diskon Akhir Pekan",
  "promo_code": "WEEKEND20",
  "description": "Potongan untuk layanan tertentu",
  "discount_type": "PERCENTAGE",
  "discount_value": "20.00",
  "minimum_transaction": "50000.00",
  "maximum_discount": "15000.00",
  "start_date": "2026-12-01T00:00:00",
  "end_date": "2026-12-31T23:59:59",
  "usage_limit": 100,
  "is_active": true,
  "created_at": "2026-12-04T10:00:00",
  "services": [
    {
      "id": 1,
      "service_name": "Cuci",
      "price": "12000.00",
      "unit": "kg",
      "is_active": true
    }
  ]
}
```

Contoh PATCH parsial untuk menonaktifkan promosi:

```json
{"is_active": false}
```

Tipe diskon mengikuti database: `PERCENTAGE` (maksimum 100) atau `FIXED`;
`discount_value` dan `minimum_transaction` harus positif/nonnegatif sesuai
constraint, `maximum_discount` dan `usage_limit` opsional tetapi jika diisi
harus lebih dari nol. `end_date` wajib setelah `start_date`. Kode promosi unik.
Daftar layanan kosong berarti promosi tidak dibatasi layanan. Semua layanan
yang dikirim harus ditemukan dan aktif.

Contoh body validasi:

```json
{
  "promotion_id": 1,
  "order_id": 1
}
```

Contoh response validasi:

```json
{
  "valid": true,
  "reason": null,
  "promotion_id": 1,
  "order_id": 1,
  "discount_preview": {
    "discount_type": "PERCENTAGE",
    "discount_value": "20.00",
    "eligible_subtotal": "75000.00",
    "maximum_discount": "15000.00",
    "discount_amount": "15000.00"
  }
}
```

Validasi memakai `order_date` dengan batas awal/akhir inklusif, membandingkan
`minimum_transaction` terhadap `orders.subtotal`, menghitung seluruh redemption
untuk `usage_limit`, dan menolak order yang sudah memiliki redemption (constraint
database membatasi satu promosi per order). Jika promosi dibatasi layanan,
minimal satu layanan order harus cocok dan preview dihitung dari subtotal baris
layanan yang cocok; tanpa pembatasan, basisnya `orders.subtotal`. Persentase
dihitung dengan pembulatan half-up dua desimal, `FIXED` dibatasi subtotal
eligible, lalu `maximum_discount` menjadi batas atas. Ini hanya preview:
order, total, pembayaran, dan redemption tidak berubah.

Validasi tidak melakukan reservasi atau membuat redemption. Karena itu dua
validasi bersamaan masih dapat sama-sama menyatakan promosi terbatas tersedia;
batas penggunaan baru benar-benar dikonsumsi ketika proses redemption kelak
diimplementasikan. Riwayat yang sudah ada tidak diubah oleh PATCH promosi.

### Expense Management API

Semua endpoint Expense Category dan Expense memerlukan Bearer token Admin.

Expense Category:

- `GET /api/v1/expense-categories` — pagination (`page`, `page_size`) dan
  pencarian nama (`search`).
- `GET /api/v1/expense-categories/{category_id}` — detail kategori.
- `POST /api/v1/expense-categories` — membuat kategori.
- `PATCH /api/v1/expense-categories/{category_id}` — mengubah field yang
  dikirim.
- `DELETE /api/v1/expense-categories/{category_id}` — menghapus kategori yang
  belum digunakan; mengembalikan `409` jika masih ada expense.

Contoh body kategori:

```json
{
  "category_name": "Operasional",
  "description": "Biaya rutin laundry"
}
```

Expense:

- `GET /api/v1/expenses` — pagination; filter opsional `search` (deskripsi),
  `category_id`, `date_from`, `date_to`, `amount_min`, dan `amount_max`.
  Filter tanggal menggunakan datetime sesuai kolom database.
- `GET /api/v1/expenses/{expense_id}` — detail expense dengan informasi
  kategori.
- `POST /api/v1/expenses` — mencatat expense.
- `PATCH /api/v1/expenses/{expense_id}` — mengubah hanya field yang dikirim.
- `DELETE /api/v1/expenses/{expense_id}` — menghapus expense.

Contoh body POST expense:

```json
{
  "category_id": 1,
  "expense_code": "EXP-EXAMPLE-001",
  "description": "Pembelian deterjen",
  "amount": "85000.00",
  "expense_date": "2026-12-04T10:00:00",
  "notes": "Stok mingguan"
}
```

`expense_date` boleh dihilangkan agar database mengisi
`CURRENT_TIMESTAMP`. `amount` harus lebih besar dari nol. `expense_code`
harus unik. `admin_id` dan `telegram_user_id` tidak diterima dari klien:
Admin pencatat diambil dari token, sedangkan constraint database mensyaratkan
tepat satu sumber pencatat. Response expense menyertakan kategori, `admin_id`,
dan `telegram_user_id`.

Contoh bentuk response expense:

```json
{
  "id": 1,
  "category_id": 1,
  "admin_id": 1,
  "telegram_user_id": null,
  "expense_code": "EXP-EXAMPLE-001",
  "description": "Pembelian deterjen",
  "amount": "85000.00",
  "expense_date": "2026-12-04T10:00:00",
  "notes": "Stok mingguan",
  "created_at": "2026-12-04T10:00:00",
  "category": {
    "id": 1,
    "category_name": "Operasional",
    "description": "Biaya rutin laundry"
  }
}
```

Contoh filter/pagination: `GET /api/v1/expenses?page=1&page_size=20&category_id=1&date_from=2026-12-01T00:00:00&date_to=2026-12-31T23:59:59&amount_min=10000&amount_max=100000`.
Kategori yang masih dipakai tidak dapat dihapus. Expense dapat dihapus secara
permanen karena skema aktual tidak memiliki relasi masuk atau kolom soft-delete
yang menghalangi operasi tersebut. API ini belum menghitung profit atau laporan.

### Receipt Management API

Semua endpoint receipt memerlukan Bearer token Admin. Satu order hanya dapat
memiliki satu receipt karena `receipts.order_id` memiliki unique constraint.
Receipt dibuat dari data order, customer, detail, pembayaran, dan redemption
yang tersimpan; request tidak menerima nilai transaksi dari client.

- `POST /api/v1/orders/{order_id}/receipt` — membuat PDF dan menyimpan metadata;
  response `409` jika order sudah memiliki receipt.
- `GET /api/v1/receipts` — pagination (`page`, `page_size`), pencarian nomor
  receipt/kode order (`search`), serta filter `date_from` dan `date_to`.
- `GET /api/v1/receipts/{receipt_id}` — metadata dengan ringkasan order dan
  customer.
- `GET /api/v1/receipts/{receipt_id}/download` — mengunduh PDF setelah
  memvalidasi lokasi file.

Contoh pembuatan tidak memerlukan request body:

```http
POST /api/v1/orders/1/receipt
Authorization: Bearer <admin-access-token>
```

Contoh response `201 Created`:

```json
{
  "id": 1,
  "order_id": 1,
  "receipt_number": "RCP-20261204-0123456789ABCDEF",
  "pdf_path": "RCP-20261204-0123456789ABCDEF.pdf",
  "generated_at": "2026-12-04T10:00:00",
  "order": {
    "id": 1,
    "order_code": "ORD-EXAMPLE-001",
    "order_date": "2026-12-04T09:00:00",
    "subtotal": "50000.00",
    "discount_amount": "0.00",
    "total_amount": "50000.00",
    "status": "Menunggu",
    "customer": {
      "id": 1,
      "name": "Nama Pelanggan",
      "phone": "08..."
    }
  }
}
```

PDF memuat snapshot detail layanan, total order, seluruh riwayat pembayaran,
jumlah pembayaran berstatus `BERHASIL`, sisa tagihan, serta kode/nominal diskon
redemption jika tersedia. Pembayaran gagal tetap ditampilkan dalam riwayat,
tetapi tidak dihitung ke jumlah pembayaran berhasil. Endpoint ini tidak
mengubah order, pembayaran, ataupun redemption. Tidak ada profil usaha pada
konfigurasi saat ini, sehingga PDF memakai judul generik dan tidak mengarang
informasi bisnis.

File disimpan di direktori khusus yang tidak diekspos sebagai static files.
Default-nya `<root-project>/storage/receipts`; atur `RECEIPT_STORAGE_DIR` pada
`.env` untuk lokasi absolut atau path relatif terhadap root repository.
Contoh placeholder ada di `.env.example`. `pdf_path` dalam database hanya
menyimpan nama file; unduhan hanya tersedia melalui endpoint terautentikasi.
Jika PDF hilang atau path metadata tidak aman, endpoint download menolak akses
dengan `404`. File baru dibersihkan jika penyimpanan metadata gagal.

### Telegram AI Bot

Bot berjalan sebagai proses polling terpisah; mengimpor atau menjalankan FastAPI
tidak memulai polling. Alurnya: Telegram Bot API → handler backend → local AI
intent service → validasi/Pydantic backend → service layer yang sudah ada →
MySQL. AI hanya menerima teks permintaan yang sudah disanitasi; AI service tidak
terhubung ke database dan tidak dapat menjalankan SQL.
Respons intent divalidasi dengan skema entitas backend; untuk `create_order`,
`entities.items` harus berupa daftar objek dengan `service_name` atau
`service_id` dan kuantitas numerik.

#### Konfigurasi dan menjalankan lokal

1. Instal dependency masing-masing proses:

   ```powershell
   python -m pip install -r backend/requirements.txt
   python -m pip install -r ai_service/requirements.txt
   ```
2. Jalankan Ollama lokal (`ollama serve`) dan pastikan model yang dipilih sudah
   tersedia secara lokal (`ollama pull <model-tag>`).
3. Atur variabel berikut secara lokal di `.env`—jangan mengirim atau commit
   token Telegram:
   - `TELEGRAM_BOT_TOKEN`: token dari BotFather.
   - `OLLAMA_BASE_URL`: alamat loopback Ollama, default
     `http://127.0.0.1:11434`.
   - `OLLAMA_MODEL`: tag model yang sudah tersedia di Ollama. Tidak ada model
     yang ditetapkan di kode.
   - `OLLAMA_TIMEOUT_SECONDS`: batas waktu permintaan ke Ollama.
   - `AI_SERVICE_URL`: alamat loopback AI service, default
     `http://127.0.0.1:8001`.
   - `AI_SERVICE_TIMEOUT_SECONDS`: batas waktu handler menunggu AI service.
   - `TELEGRAM_CONFIRMATION_TTL_SECONDS`: masa berlaku konfirmasi, default 180
     detik.
   - `TELEGRAM_MAX_MESSAGE_LENGTH`: batas pesan, default 4000 karakter.
   - `TELEGRAM_POLL_TIMEOUT_SECONDS`: long-poll timeout, default 25 detik.
   - `TELEGRAM_UPDATE_STATE_FILE`: cursor polling lokal, default
     `storage/telegram-bot/offset.txt`.

   Contoh nama variabel dan nilai contoh tersedia di [.env.example](./.env.example).
   AI service dan backend menolak URL AI non-loopback; Ollama tidak diarahkan ke
   layanan cloud.
4. Di terminal pertama, jalankan AI service dari folder `ai_service`:

   ```powershell
   python -m uvicorn app.main:app --host 127.0.0.1 --port 8001
   ```
5. Di terminal kedua, jalankan bot dari folder `backend`:

   ```powershell
   python -m app.telegram_bot
   ```

Hanya jalankan satu proses polling untuk satu bot token. Update ID disimpan
sebagai offset lokal dan dideduplikasi selama proses berjalan. Konfirmasi
pending disimpan di memori, terikat pada Telegram user ID, berlaku sesuai TTL,
dan hanya dapat digunakan sekali; restart bot membatalkan konfirmasi pending.

#### Otorisasi, percakapan, dan intent

Bot hanya menerima pesan pribadi dari Telegram user ID yang memiliki baris
`telegram_users` aktif. Username tidak dipakai sebagai identitas dan bot tidak
menyediakan registrasi publik. `chat_logs.telegram_user_id` menyimpan primary
key internal TelegramUser; pesan yang cocok dengan pola credential/token
disanitasi sebelum dikirim ke AI atau dicatat.

Tabel aktual tidak memiliki `admin_id` pada `telegram_users`, sehingga allowlist
aktif tersebut adalah batas otorisasi yang tersedia; tabel juga tidak memiliki
kolom execution-status. Status seperti menunggu konfirmasi, batal, dan hasil
operasi dicatat di `ai_response`. Akun Telegram harus sudah disediakan melalui
proses administrasi tepercaya yang ada; bot tidak membuat atau mengaktifkan
akun.

Intent operasional yang didukung:

- Customer: `create_customer`, `search_customer`, `get_customer`.
- Service: `list_services`, `search_service`.
- Order: `create_order`, `search_order`, `get_order`, `update_order_status`.
- Payment: `create_payment`, `get_payment_history`, `get_order_balance`.
- Expense: `create_expense`, `get_expenses`.
- Promotion: `list_promotions`, `validate_promotion`.
- Receipt: `generate_receipt`, `get_receipt` (PDF dikirim melalui Telegram).
- Laporan: `get_income_summary`, `get_expense_summary`, dan
  `get_profit_summary` dikenali tetapi menjawab belum didukung karena service
  laporan backend belum tersedia.

`create_customer`, `create_order`, `update_order_status`, `create_payment`,
`create_expense`, dan `generate_receipt` selalu membuat preview dan menunggu
jawaban Ya/Tidak—nilai `requires_confirmation` dari AI tidak dapat menonaktifkan
aturan ini. Konfirmasi dari Telegram user lain, tanpa pending action, atau
setelah TTL tidak menjalankan operasi. Sebelum eksekusi, backend mengulang
validasi melalui service terkait; bila preview berubah, bot meminta konfirmasi
baru. Pembuatan order dan expense mencatat sumber melalui `telegram_user_id`
sesuai constraint database. Validasi promosi hanya memberi preview dan tidak
menerapkan diskon atau membuat redemption.

#### Automated tests

Tes menggunakan SQLite sementara serta mock HTTPX untuk Telegram dan Ollama;
tidak membutuhkan koneksi ke Telegram atau Ollama:

```powershell
Set-Location backend
python -m unittest discover -s tests -v

Set-Location ..\ai_service
python -m unittest discover -s tests -v
```

### Uji melalui Swagger

1. Jalankan backend dan buka `http://127.0.0.1:8000/docs`.
2. Jalankan `POST /api/v1/auth/login`, lalu salin access token dari response.
3. Klik **Authorize** dan masukkan token Bearer.
4. Buat order melalui `POST /api/v1/orders` menggunakan contoh body di bagian
   Order API, lalu uji GET daftar/detail dan PATCH status.
5. Untuk Payment, gunakan body POST Payment di atas pada order yang belum
   selesai/dibatalkan dan masih memiliki saldo; coba pembayaran sebagian, lalu
   pelunasan, riwayat, dan perubahan status pembayaran.
6. Untuk Expense, buat kategori dan expense menggunakan contoh body di atas.
   Coba filter/pagination, PATCH satu field, hapus expense, lalu pastikan
   kategori yang masih dipakai menghasilkan `409`.
7. Untuk Promotion, buat promosi dan uji GET/PATCH; gunakan POST validate pada
   order yang sesuai, verifikasi preview dan bahwa total order tetap, lalu coba
   GET redemptions. Penghapusan promosi yang sudah digunakan harus menghasilkan
   `409`.
8. Untuk Receipt, buat receipt pada order yang belum memiliki receipt, periksa
   metadata dan riwayat, lalu jalankan `GET /api/v1/receipts/{receipt_id}/download`
   untuk mengunduh PDF dari Swagger. Percobaan kedua untuk order yang sama
   seharusnya menghasilkan `409`.

Pengujian backend dapat dijalankan dari folder `backend`:

```powershell
python -m unittest discover -s tests -v
```

Dokumentasi OpenAPI tersedia di `http://127.0.0.1:8000/docs`.

### Bootstrap Admin pertama

Jika tabel `admins` masih kosong, jalankan perintah satu kali dari folder
`backend` menggunakan terminal interaktif:

```powershell
python -m app.cli.bootstrap_admin
```

Script meminta nama/email dan membaca password beserta konfirmasinya tanpa
menampilkan karakter password. Password minimal 12 karakter, lalu di-hash
dengan Argon2 sebelum disimpan. Bootstrap ditolak jika email sudah digunakan
atau sudah ada Admin. Tidak ada endpoint registrasi publik.

> Konfigurasi Compose yang ada memasang skrip inisialisasi skema. Jangan
> menjalankan Compose pada volume database baru atau yang belum diverifikasi;
> skrip tersebut berisi perintah `DROP TABLE`.