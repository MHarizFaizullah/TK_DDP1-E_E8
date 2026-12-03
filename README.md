# PaChill — Arsip Akademik

PaChill adalah proyek DDP1 untuk lingkungan Fasilkom Universitas Indonesia. Aplikasi menyediakan halaman materi dan arsip kuis, autentikasi SSO UI, serta API untuk mengelola katalog mata kuliah, semester, kelas, daftar mahasiswa, dan nilai kuis.

Frontend menggunakan HTML, CSS, dan JavaScript. FastAPI melayani halaman dan API dari origin yang sama. SQLite menyimpan sesi, penugasan, dan data akademik.

## Menjalankan secara lokal

Siapkan Python 3.10 atau lebih baru. Jalankan perintah dari root repositori melalui PowerShell.

```powershell
Set-Location backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe -m uvicorn main:app --reload --no-access-log
```

Buka [halaman utama](http://127.0.0.1:8000/), pilih **Login**, lalu **Continue with UI SSO**. Gunakan URL FastAPI untuk membuka frontend agar cookie sesi dan callback SSO memakai origin yang sama. Akses ke dashboard, materi, arsip kuis, dan API akademik memerlukan sesi SSO serta peran yang sesuai.

### Konfigurasi

| Variabel | Default | Fungsi |
| --- | --- | --- |
| `APP_ORIGIN` | `http://127.0.0.1:8000` | Origin yang dibuka di browser. HTTP hanya didukung untuk `127.0.0.1` dan `localhost`. |
| `AUTH_DATABASE` | `backend/data/auth.sqlite3` | Lokasi SQLite untuk autentikasi dan data akademik. Gunakan path absolut saat mengganti lokasi. |

Untuk deployment, gunakan origin HTTPS yang diizinkan oleh SSO UI dan penyimpanan persisten untuk SQLite. Jika SSO UI menolak callback lokal, gunakan origin yang telah diizinkan untuk callback `/auth/callback`. Simpan `.env`, database lokal, dan kode aktivasi di luar Git.

## SSO dan hak akses

SSO UI (CAS 2.0) memverifikasi identitas. Server menentukan peran dan hak akses berdasarkan atribut SSO serta data penugasan di aplikasi.

| Peran | Hak akses utama |
| --- | --- |
| Mahasiswa | Mengakses kelas yang diikuti dan melihat nilai kuis sendiri yang sudah dipublikasikan. NPM dari SSO menghubungkan akun ke daftar kelas. |
| Asisten dosen (asdos) | Membaca daftar mahasiswa, mengelola kuis dan nilai, serta memublikasikan hasil untuk kelas yang ditugaskan. |
| Admin | Mengelola katalog, semester, kelas, daftar mahasiswa, penugasan asdos, serta kuis dan nilai. |
| `unassigned` | Dapat membuka profil setelah login. Akses akademik memerlukan peran atau penugasan yang sesuai. |

### Mengaktifkan admin pertama

1. Dari `backend/`, jalankan `.\.venv\Scripts\python.exe manage_auth.py create-admin-code` dengan konfigurasi database yang sama seperti server.
2. Login melalui SSO UI dan buka [halaman akun](http://127.0.0.1:8000/account.html).
3. Masukkan kode pada formulir **Aktifkan admin pertama**. Kode bersifat rahasia, berlaku 24 jam, dan hanya dapat digunakan sekali. Jika kode kedaluwarsa sebelum aktivasi, jalankan kembali perintah pada langkah pertama.

Untuk pengelolaan nilai, admin menetapkan asdos berdasarkan ID kelas melalui API akademik. Formulir penugasan di halaman akun mengelola akses lama berdasarkan kode mata kuliah. Akses nilai mengikuti penugasan per kelas.

Calon asdos harus pernah login SSO sekali sebelum ditugaskan. Seorang asdos dapat menjadi mahasiswa pada kelas lain; frontend menggunakan `can_manage` dari respons kelas untuk menampilkan kontrol pengelola. Jika NPM SSO tidak tersedia atau dipakai beberapa akun, akses nilai mahasiswa ditolak sampai data diperiksa admin.

Perintah pembuatan kode menampilkan kode di terminal, tidak otomatis menulis `ADMIN_SETUP_CODE.txt`. Kode baru membatalkan kode sebelumnya. Jika admin pertama sudah aktif, perintah tidak membuat kode baru. Setelah aktivasi admin, ambil ulang `csrf_token` karena sesi diperbarui.

## API akademik

Buka [Swagger UI](http://127.0.0.1:8000/docs) atau [skema OpenAPI](http://127.0.0.1:8000/openapi.json) setelah login dengan peran yang memiliki akses akademik. Permintaan perubahan data memerlukan cookie sesi dan header `X-CSRF-Token`. Ambil nilai `csrf_token` dari `GET /api/auth/me`. Pada Swagger UI, masukkan token pada **Authorize → CSRF**.

Path pada tabel berikut menggunakan awalan `/api/academic`.

| Alur | Endpoint utama |
| --- | --- |
| Lihat katalog dan semester | `GET /programs`, `GET /courses`, `GET /semesters` |
| Kelola katalog | `PUT /courses/{code}`, `PUT /programs/{program_id}/courses/{code}` |
| Buat semester dan kelas | `POST /semesters`, `POST /classes` |
| Lihat kelas yang dapat diakses | `GET /classes`, `GET /classes/{class_id}` |
| Kelola penugasan asdos | `GET /users`, `GET /classes/{class_id}/asdos`, `PUT /classes/{class_id}/asdos/{username}`, `DELETE /classes/{class_id}/asdos/{username}` |
| Kelola daftar mahasiswa | `GET /classes/{class_id}/students`, `PUT /classes/{class_id}/students/{npm}`, `DELETE /classes/{class_id}/students/{npm}`, `POST /classes/{class_id}/students/import?filename=students.xlsx` |
| Unduh header impor | `GET /roster-template.csv` |
| Buat kuis, simpan nilai, dan publikasikan | `POST /classes/{class_id}/quizzes`, `PUT /quizzes/{quiz_id}/grades/{npm}`, `PUT /quizzes/{quiz_id}/publication` |
| Lihat nilai dan riwayat | `GET /quizzes/{quiz_id}/grades`, `GET /quizzes/{quiz_id}/grades/{npm}/history`, `GET /me/grades` |

Nilai dikirim sebagai string desimal bertitik, misalnya `"17.5"`. Nilai `null` menandakan kuis belum dinilai. Saat menyimpan nilai atau mengubah status publikasi, kirim `expected_version`. Nilai yang belum pernah disimpan memakai versi `0`, sedangkan kuis baru memakai versi `1`. Jika API mengembalikan HTTP 409 karena konflik versi, muat ulang data sebelum mengirim perubahan. Koreksi nilai dicatat dalam riwayat. Akun yang memiliki NPM tidak dapat mengubah nilai untuk NPM miliknya sendiri.

Maksimum kuis harus lebih dari 0 dan paling besar 1.000.000. Skor berada antara 0 dan maksimum kuis, dengan paling banyak dua angka desimal. `"0"` berbeda dari `null`. Publikasi berlaku untuk seluruh kuis; koreksi setelah publikasi langsung terlihat mahasiswa. Kirim `published=false` untuk menyembunyikan kembali kuis. Mengeluarkan mahasiswa dari kelas menonaktifkan keanggotaan tanpa menghapus nilai dan riwayat.

### Contoh alur API

Gunakan akun dengan izin yang sesuai di Swagger UI. Semua path berikut memakai awalan `/api/academic`. Ganti ID contoh `1` dengan ID respons server. Kode program adalah `CS`, `IS`, `CS_KKI`, dan `AI`; NPM harus string berisi 5–20 digit.

| Langkah | Permintaan | Body JSON |
| --- | --- | --- |
| Admin membuat semester | `POST /semesters` | `{"start_year":2026,"term":"ganjil"}` |
| Admin membuat kelas | `POST /classes` | `{"course_code":"CSGE601020","semester_id":1,"program_id":"CS","label":"E"}` |
| Admin mendaftarkan mahasiswa | `PUT /classes/1/students/1234567890` | `{"npm":"1234567890","name":"Mahasiswa Percobaan"}` |
| Admin menetapkan asdos | `PUT /classes/1/asdos/username.sso` | Tanpa body |
| Asdos kelas/admin membuat kuis | `POST /classes/1/quizzes` | `{"title":"Kuis 1","max_score":"20"}` |
| Asdos kelas/admin menyimpan nilai | `PUT /quizzes/1/grades/1234567890` | `{"score":"17.5","expected_version":0}` |
| Asdos kelas/admin memublikasikan | `PUT /quizzes/1/publication` | `{"published":true,"expected_version":1}` |
| Mahasiswa membaca nilai sendiri | `GET /me/grades` | Tanpa body |

Untuk pemeriksaan nyata, gunakan NPM akun mahasiswa percobaan. Setiap akun memakai cookie dan CSRF sendiri; gunakan profil browser terpisah untuk mencoba admin, asdos, dan mahasiswa.

Respons umumnya berbentuk `{"data":...}`. Tabel nilai dari `GET /quizzes/{quiz_id}/grades` juga mengembalikan `quiz` dan `can_manage`. Error memakai `detail`, yang dapat berupa string atau array validasi: 401 perlu login, 403 izin/CSRF ditolak, 404 data tidak tersedia, 409 duplikat/konflik versi, 413 file terlalu besar, dan 422 isian tidak valid.

Frontend mengirim cookie dengan `credentials: "same-origin"` dan header `X-CSRF-Token` pada perubahan data. Jangan merender nama pengguna, nama impor, atau judul kuis sebagai HTML mentah. Rincian payload lengkap tersedia di OpenAPI.

### Impor daftar mahasiswa

Unduh contoh header dari `GET /api/academic/roster-template.csv`. Gunakan CSV UTF-8 atau sheet aktif XLSX dengan kolom `npm,name`. Simpan NPM sebagai teks agar nol di depan tetap utuh. Kirim isi file sebagai body mentah dengan `Content-Type: application/octet-stream` dan parameter `filename`, misalnya `?filename=students.xlsx`. Batas impor adalah 2 MiB dan 1.000 baris data. Jika validasi gagal, seluruh impor dibatalkan.

CSV juga menerima pemisah titik koma; Excel lama `.xls` tidak didukung. NPM duplikat dalam satu file ditolak. Impor menambah/memperbarui mahasiswa dan mengaktifkan kembali keanggotaan, tanpa menghapus mahasiswa lain. Pembaruan nama mahasiswa berlaku untuk seluruh kelas yang memakai NPM tersebut, tetapi tidak mengganti nama dari SSO. Frontend dapat mengirim objek `File` sebagai `body` pada `fetch`, tanpa `FormData`.

### Integrasi dan cakupan

- Integrasi penyimpanan materi dapat menggunakan `academic_classes.id` beserta relasinya ke semester, kode mata kuliah, dan program studi. Endpoint berkas perlu menerapkan kebijakan aksesnya sendiri.
- Katalog awal berasal dari [katalog mata kuliah Fasilkom UI](https://course.csui.dev/) dan tersimpan di `backend/course_catalog.json`. Semester aktif, kelas, penugasan, dan daftar mahasiswa dikelola melalui API.
- Katalog adalah snapshot rujukan, bukan daftar kelas aktif atau kurikulum resmi yang sudah diverifikasi. Admin perlu memeriksa kode pada `notes` dalam JSON sebelum penggunaan resmi. Nama/SKS versi program mengikuti sumber; restart tidak menimpa koreksi admin.
- Kuis dikerjakan di luar aplikasi. Pembuatan kuis, pengisian nilai, dan publikasi tersedia melalui API. Pengerjaan kuis online dan sinkronisasi SCELE belum tersedia.
- Halaman materi dan arsip kuis masih berupa tampilan awal; unggah/unduh dan halaman input/tampilan nilai belum terintegrasi di frontend. Fitur nilai dapat dicoba melalui Swagger UI. Folder `frontend/` percobaan lama tidak digunakan; frontend aktif berada di root repositori.
- Migrasi PostgreSQL, deployment, dan perhitungan nilai akhir tidak termasuk implementasi saat ini.

## Verifikasi lokal

1. Buka [status layanan](http://127.0.0.1:8000/health) dan pastikan responsnya `{"status":"ok"}`.
2. Buka dashboard sebelum login dan pastikan browser diarahkan ke halaman login. Setelah login menggunakan akun UI, periksa profil melalui `GET /api/auth/me`.
3. Pada database pengembangan, buat kelas percobaan sebagai admin, tetapkan asdos, lalu simpan dan publikasikan nilai kuis. Periksa bahwa akun mahasiswa hanya melihat nilai miliknya setelah publikasi.

### Pengujian otomatis

Dari `backend/`, jalankan:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Tes menggunakan database sementara dan respons CAS yang dimock. Pemeriksaan mencakup halaman publik, login/CSRF, batas akses kelas/semester/program, impor, publikasi, konflik versi, serta riwayat nilai. Login SSO nyata tetap perlu diuji menggunakan akun UI; tidak ada jalur login palsu pada aplikasi.

## Struktur repositori

| Lokasi | Isi |
| --- | --- |
| Root repositori dan `assets/` | Halaman utama, dashboard, materi, arsip kuis, stylesheet, skrip, dan aset visual. |
| `backend/main.py`, `ui_cas.py`, `auth_store.py` | Aplikasi FastAPI, integrasi CAS, sesi, dan peran. |
| `backend/academic_api.py`, `academic_store.py`, `roster_import.py` | API akademik, penyimpanan data, dan impor daftar mahasiswa. |
| `backend/settings.py`, `backend/.env.example` | Pengaturan runtime dan contoh konfigurasi lokal. |
| `backend/tests/` | Pengujian autentikasi dan API akademik. |
