# SSO UI dan role Academic Hub

Implementasi memakai Python + FastAPI, CAS 2.0, dan sesi server-side. Tidak memakai Django atau `manage.py`.

## Hasil pemeriksaan fitur SSO

Sumber yang diperiksa pada 2 Desember 2026:

- [README RISTEK](https://github.com/ristekoss/SSO): identitas username, nama, role, NPM untuk mahasiswa, NIP untuk staff.
- [Kode SSO.php](https://github.com/ristekoss/SSO/blob/master/SSO/SSO.php): `role` berasal dari `peran_user`; kode menangani `mahasiswa` dan `staff`.
- [Library Python RISTEK](https://github.com/RistekCSUI/django-sso-ui/blob/master/django_sso_ui/utils.py): memakai CAS versi 2 dan meneruskan atribut hasil validasi.

**Tidak ditemukan role asdos, role admin aplikasi, atau daftar mata kuliah penugasan asdos dalam dokumentasi/kode tersebut.**
Ini bukan bukti bahwa setiap layanan internal UI tidak punya data itu. Respons SSO akun asli dan kebijakan pelepasan atribut belum diverifikasi.
Jangan menganggap `staff` sebagai asdos atau admin. Asdos juga bisa masih berstatus mahasiswa di kampus.

| Role aplikasi | Sumber identitas | Sumber kewenangan |
|---|---|---|
| mahasiswa | SSO UI | `peran_user=mahasiswa` yang sudah diverifikasi CAS |
| asdos | SSO UI | Admin aplikasi menugaskan username SSO ke ID mata kuliah |
| admin | SSO UI | Kode aktivasi pertama, sekali pakai, berlaku 24 jam |
| unassigned | SSO UI | Role SSO kosong/tidak didukung; tidak diberi akses akademik otomatis |

Role aplikasi dibaca ulang dari database pada setiap permintaan; penugasan/cabut akses berlaku pada sesi yang sedang aktif.
Admin mengungguli role asdos, dan asdos mengungguli mahasiswa. Role SSO asli tetap terlihat di profil.
Admin pertama harus login SSO lebih dulu; kode bukan pengganti login UI.

## Menjalankan dari CMD atau PowerShell

```bat
cd /d C:\Users\HP\TK_DDP1-E_E8\backend
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --reload
```

`cd /d` untuk CMD. Di PowerShell gunakan `cd C:\Users\HP\TK_DDP1-E_E8\backend`.
Buka `http://127.0.0.1:8000/`, bukan port frontend terpisah atau Live Server.
FastAPI melayani file frontend terpilih di root repository. Halaman awal, login, script/style umum dan dua gambar logo bersifat publik. Dashboard, halaman akun, materi, arsip kuis dan API tetap memerlukan sesi SSO. Klik Login pada halaman awal, lalu Continue with UI SSO; role ditentukan server. Buka `/account.html` atau tautan Profil pada dashboard untuk aktivasi admin. Folder `frontend/` percobaan lama tidak digunakan.
`/health` tetap publik untuk pemeriksaan proses, tanpa data akun.

Jika `.env` belum tersedia, salin `.env.example` ke `.env` (atau gunakan default localhost).
`APP_ORIGIN` harus sama dengan alamat yang dibuka browser. Untuk produksi, wajib HTTPS dan sesuaikan domain.
Domain/callback mungkin harus diizinkan administrator SSO UI. Untuk lokal gunakan callback:

```text
http://127.0.0.1:8000/auth/callback?state=...
```

Nilai `state` acak dan berbeda setiap percobaan login, terikat cookie sesi, serta berlaku 10 menit.
Service URL yang dikirim ke login dan validasi CAS selalu identik. Jika UI tidak mengizinkan callback localhost,
gunakan domain HTTPS yang disetujui dan ubah `APP_ORIGIN`.

## Mengaktifkan admin pertama

Pemasangan awal membuat kode acak di file lokal `backend/ADMIN_SETUP_CODE.txt`, bila belum ada admin/kode.
File ini tidak dipublikasikan dan masuk `.gitignore`; kode di database disimpan sebagai hash.
Kode berlaku 24 jam sejak dibuat dan hanya bisa dipakai satu akun, sekali saja.

1. Login SSO UI di `http://127.0.0.1:8000/`.
2. Buka `ADMIN_SETUP_CODE.txt` pada komputer server, lalu salin kodenya.
3. Masukkan di formulir **Aktifkan admin pertama**.
4. Setelah berhasil, tampilan **Penugasan asdos** muncul.
5. Hapus file kode lokal setelah berhasil mengaktifkan admin.

Jika kode kedaluwarsa dan belum ada admin, buat kode baru dari terminal server:

```bat
.\.venv\Scripts\python.exe manage_auth.py create-admin-code
```

Perintah ini menampilkan kode baru di terminal dan membatalkan kode lama. Simpan sendiri; jangan commit atau membagikannya di frontend/chat publik.
Setelah admin pertama ada, pembuatan kode baru ditolak. Admin tambahan/recovery belum disediakan.
Lima percobaan kode salah mengunci percobaan akun itu selama 15 menit.

## Menetapkan asdos

Admin mengisi username SSO yang tepat dan ID mata kuliah, misalnya `DDP1-E`.
Username harus identitas SSO yang sudah dikonfirmasi oleh tim. Jangan memilih berdasarkan nama tampilan.
Penugasan boleh dibuat sebelum akun tersebut login; berlaku saat username yang sama benar-benar masuk melalui SSO.
Asdos yang dicabut seluruh penugasannya kembali menjadi mahasiswa jika atribut SSO-nya `mahasiswa`, atau `unassigned` untuk role lain.

ID mata kuliah saat ini berupa string yang disepakati tim; tabel katalog akademik belum tersedia di proyek.
Saat developer backend menambahkan tabel course, hubungkan ID penugasan dengan primary key/fk tabel tersebut.

## Endpoint untuk frontend dan backend tim

| Method | URL | Akses |
|---|---|---|
| GET | `/auth/login` | Memulai login CAS |
| GET | `/auth/callback` | Callback CAS dengan cookie/state yang cocok |
| GET | `/api/auth/me` | Identitas, role aplikasi, role SSO, mata kuliah tugas, token CSRF |
| POST | `/api/auth/admin/claim` | SSO + token CSRF + kode admin pertama |
| POST | `/api/auth/logout` | SSO + token CSRF |
| GET | `/api/admin/asdos` | Admin saja |
| PUT | `/api/admin/asdos/{username}` | Admin, body `{"course_ids":["DDP1-E"]}` |
| DELETE | `/api/admin/asdos/{username}` | Admin, mencabut seluruh penugasan username |
| GET | `/api/courses/{course_id}/manage-access` | Admin atau asdos yang ditugaskan pada course itu |

Semua operasi perubahan menggunakan `X-CSRF-Token` dari `/api/auth/me`, cookie sesi, dan same-origin fetch.
Jangan kirim role dari localStorage untuk menentukan izin server. Endpoint `manage-access` hanya membuktikan pemeriksaan izin,
bukan implementasi upload/materi/nilai. Ketika menambahkan endpoint tersebut, wajib gunakan pemeriksaan yang sama di endpointnya.
Mahasiswa belum mempunyai data kuis/nilai di proyek ini; pembatasan kepemilikan nilai perlu ditambahkan bersama API nilai.

## Sesi dan penyimpanan

- Cookie berisi token acak opaque, HttpOnly dan SameSite=Lax; Secure saat `APP_ORIGIN` HTTPS.
- Token sesi disimpan sebagai hash di SQLite `backend/data/auth.sqlite3`.
- Sesi login berlaku 8 jam. Token diganti setelah login dan aktivasi admin.
- Logout mencabut sesi lokal, kemudian browser diarahkan ke logout pusat UI.
- Password UI dan tiket CAS tidak disimpan dalam database aplikasi.
- Validasi TLS CAS tetap aktif; XML diproses dengan defusedxml.
- Gunakan satu server untuk SQLite ini; produksi banyak instance membutuhkan database bersama.
- Notifikasi CAS Single Logout dari aplikasi UI lain belum ditangani.
- Kode ini belum dideploy dan login akun UI asli belum diverifikasi.

Jalankan uvicorn dengan `--no-access-log` bila perlu menghindari tiket callback tercatat pada URL access log.
Jangan commit database sesi/role, kode admin, `.env`, atau folder virtual environment.

## Tes

```bat
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Tes memakai CAS palsu hanya di dalam pengujian. Tidak ada endpoint login dummy di aplikasi.
Hasil login asli, apakah service diizinkan UI, dan atribut akun sebenarnya harus dikonfirmasi dengan akun UI melalui browser.
