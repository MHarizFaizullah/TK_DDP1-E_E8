# Backend kelas dan nilai Academic Hub

Bagian ini adalah pekerjaan backend/integrasi pemilik fitur nilai. Penyimpanan
file dan halaman frontend tetap menjadi pekerjaan anggota tim lain.

## Jalankan dan coba perlahan

Di CMD:

```bat
cd /d C:\Users\HP\TK_DDP1-E_E8\backend
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --reload --no-access-log
```

Buka http://127.0.0.1:8000, klik Login → Continue with UI SSO. Setelah login, buka
http://127.0.0.1:8000/account.html (tautan Profil di dashboard), lalu aktifkan admin melalui alur
yang sudah ada jika belum ada admin. Kode admin lama tidak diganti fitur ini.
Jika kode bootstrap sudah kedaluwarsa dan belum ada admin, lihat SSO_GUIDE.md
untuk membuat kode baru menggunakan manage_auth.py.

Selanjutnya buka http://127.0.0.1:8000/docs di browser yang sama. Login SSO
tetap diperlukan. Semua percobaan di `/docs` mengubah database sungguhan:
gunakan kelas percobaan untuk belajar, bukan data nilai resmi.

1. Jalankan `GET /api/auth/me` melalui **Try it out → Execute**.
2. Salin nilai `csrf_token` dari respons. Klik **Authorize**, masukkan token
   pada bagian **CSRF**, lalu klik **Authorize**. Cookie sesi dikirim browser.
3. Jalankan `GET /api/academic/programs`, lalu `GET /api/academic/courses`
   dengan `program_id=CS` untuk melihat contoh katalog IK.
4. Buat semester menggunakan `POST /api/academic/semesters`:

   ```json
   {"start_year": 2026, "term": "ganjil"}
   ```

5. Catat `data.id` respons. Buat kelas dengan `POST /api/academic/classes`:

   ```json
   {"course_code":"CSGE601020","semester_id":1,"program_id":"CS","label":"E"}
   ```

   Ganti `semester_id` dengan ID responsmu. Catat ID kelas yang dikembalikan.

6. Tambahkan mahasiswa lewat `PUT /api/academic/classes/{class_id}/students/{npm}`.
   NPM pada URL dan payload harus sama. Gunakan NPM asli akun percobaan yang
   akan login sebagai mahasiswa; jangan mengubah NPM pada akun SSO.

   ```json
   {"npm":"1234567890","name":"Mahasiswa Percobaan"}
   ```

7. Minta calon asdos login SSO sekali. Sebagai admin, cari akunnya melalui
   `GET /api/academic/users?q=...`, lalu tetapkan melalui
   `PUT /api/academic/classes/{class_id}/asdos/{username}`. Endpoint ini tidak
   membutuhkan payload. Hanya admin yang boleh menetapkan/mencabut penugasan.
8. Login sebagai asdos (browser/profil terpisah memudahkan percobaan), ambil
   CSRF milik akun itu, lalu buat kuis melalui
   `POST /api/academic/classes/{class_id}/quizzes`:

   ```json
   {"title":"Kuis 1","max_score":"20"}
   ```

9. Masukkan nilai melalui `PUT /api/academic/quizzes/{quiz_id}/grades/{npm}`:

   ```json
   {"score":"17.5","expected_version":0}
   ```

10. Publikasikan melalui `PUT /api/academic/quizzes/{quiz_id}/publication`:

    ```json
    {"published":true,"expected_version":1}
    ```

11. Mahasiswa login dan membuka `GET /api/academic/me/grades` untuk melihat
    nilainya sendiri. Kuis yang belum dipublikasikan tidak muncul.

Admin juga boleh membuat kuis, mengisi nilai, dan mempublikasikan. Tidak ada
akun yang boleh mengubah nilai dengan NPM miliknya sendiri. Untuk koreksi
nilai sendiri, minta pengelola lain.

## Aturan yang telah diimplementasikan

- Kuis dikerjakan di luar aplikasi. Aplikasi hanya mencatat hasilnya.
- Semester menyimpan tahun awal dan periode `ganjil`, `genap`, atau `pendek`.
  `2026` berarti tahun akademik 2026/2027, bukan semester rekomendasi kurikulum.
- Kelas terikat kode mata kuliah, program, semester dan label kelas.
- Asdos mendapat penugasan per ID kelas. Penugasan tidak otomatis berlaku
  pada kelas, program atau semester lain. Pencabutan berlaku pada sesi aktif.
- Seorang asdos tetap bisa menjadi mahasiswa pada kelas lain.
- Admin memasukkan daftar mahasiswa. Asdos hanya membaca daftar kelasnya.
- NPM dari respons SSO menghubungkan mahasiswa ke daftar kelas. Nama dan
  input browser tidak digunakan untuk membuktikan identitas. Jika NPM tidak
  tersedia atau dipakai beberapa akun SSO, akses nilai mahasiswa ditolak.
- Nilai maksimal ditentukan saat membuat kuis, lebih dari 0 dan maksimal
  1.000.000; maksimal dua angka desimal. Nilai harus antara 0 dan maksimum.
- `null` berarti belum dinilai; `"0"` berarti nilai nol. Desimal memakai titik
  dalam API. Respons nilai berupa string desimal agar tidak kehilangan presisi.
- Semua nilai pada satu kuis mempunyai satu status publikasi. Mahasiswa
  hanya melihat nilai sendiri setelah kuis dipublikasikan.
- Asdos kelas dan admin boleh mengoreksi setelah publikasi. Koreksi langsung
  terlihat mahasiswa dan selalu dicatat: nilai lama/baru, pengguna, waktu UTC,
  versi, serta apakah kuis sudah dipublikasikan saat perubahan berlangsung.
- Status publikasi bisa dinonaktifkan lagi untuk menyembunyikan kuis.
- `expected_version` mencegah saling menimpa perubahan. Nilai yang belum
  pernah disimpan memakai versi 0. Gunakan versi dari respons terbaru untuk
  perubahan berikutnya. Kuis mulai pada versi 1; setiap perubahan publikasi
  menaikkan versi kuis. Konflik mengembalikan HTTP 409, lalu frontend harus
  mengambil data ulang dan meminta pengguna meninjau perubahannya.
- Mengeluarkan mahasiswa dari kelas menonaktifkan keanggotaan. Nilai dan
  riwayat tetap tersimpan; akses kembali tersedia jika admin mendaftarkan ulang.

## Katalog dan sumber

Snapshot diperiksa 2 Desember 2026 melalui tampilan daftar
[course.csui.dev](https://course.csui.dev/):

| ID program | Program | Wajib | Pilihan | Total entri |
|---|---|---:|---:|---:|
| CS | Ilmu Komputer | 32 | 38 | 70 |
| IS | Sistem Informasi | 32 | 28 | 60 |
| AI | Kecerdasan Artifisial | 31 | 15 | 46 |
| CS_KKI | Ilmu Komputer KKI | 25 | 0 | 25 |

Total 201 hubungan program–mata kuliah, bukan 201 kode unik. Nama versi
program dan SKS disimpan di `academic_curricula`, sehingga versi KKI serta
perbedaan SKS antarkurikulum tidak menimpa data program lain.

Sumber menampilkan kode yang perlu diverifikasi sebelum penggunaan resmi,
misalnya `CSCE6042780`, `CSEA604031`, dan `UIGE600006` untuk MPKT SI; beberapa
SKS pilihan juga berbeda antara IK dan SI. Data dipertahankan sesuai sumber,
bukan ditebak atau dianggap sebagai kurikulum resmi. Admin dapat memperbaiki
melalui API mata kuliah/kurikulum. Nama mata kuliah pada daftar kelas mengikuti
kurikulum programnya. KKI hanya merinci 25 mata kuliah di UI; semester 6–8
universitas mitra tidak dirinci sumber.

[SCELE](https://scele.cs.ui.ac.id/) diperiksa sebagai rujukan informasi tahun
akademik dan semester. Halaman publik yang dibaca tidak menyediakan daftar
mahasiswa/asdos/kelas lengkap yang dapat diimpor. Tidak ada scraping akun,
sinkronisasi SCELE, atau pengambilan nilai dari SCELE pada implementasi ini.
Semester, kelas aktif, penugasan dan daftar mahasiswa harus diatur admin.

Katalog dimuat otomatis saat startup dengan INSERT OR IGNORE: restart tidak
menimpa koreksi admin dan tidak membuat kelas/mahasiswa/nilai contoh.

## Impor mahasiswa

Unduh header contoh melalui `GET /api/academic/roster-template.csv` sebagai admin.
File CSV UTF-8 harus berisi tepat dua kolom, urutannya `npm,name`. Pemisah
koma atau titik koma didukung. XLSX menggunakan sheet aktif dan header yang
sama. Format kolom NPM sebagai **Text**, agar nol di depan tidak hilang.
Excel lama `.xls` tidak didukung. NPM harus 5–20 digit; rumus pada kolom NPM
ditolak dan tidak pernah dievaluasi.

```csv
npm,name
1234567890,Mahasiswa Satu
1234567891,Mahasiswa Dua
```

Kirim byte file mentah sebagai body, bukan multipart atau JSON:

`POST /api/academic/classes/{class_id}/students/import?filename=students.xlsx`

Header: `Content-Type: application/octet-stream` dan `X-CSRF-Token`.
Frontend dapat menggunakan `body: file` pada fetch. Batas 2 MB dan 1000
baris per file. Untuk XLSX, ukuran isi ZIP juga dibatasi. Validasi selesai
sebelum satu transaksi menyimpan seluruh file. Jika satu baris salah atau
NPM duplikat dalam file, tidak ada mahasiswa yang ditambahkan dari file itu.

Impor bersifat upsert: menambahkan mahasiswa baru, memperbarui nama NPM
yang sudah ada, dan mengaktifkan kembali keanggotaannya. Mahasiswa lain
tidak dihapus. Nama mahasiswa adalah data bersama, sehingga perbaikan nama
oleh admin juga berlaku pada kelas lain. Nama impor tidak mengganti nama SSO.

## Integrasi tim dan batas implementasi

Frontend membaca kontrak pada `GRADING_API.md` atau `/openapi.json`. API baru
berawalan `/api/academic`. Tidak ada halaman nilai yang dibuat pada perubahan
ini. Tampilan akun/admin lama tetap ada; penugasan lama pada formulir tersebut
berdasarkan kode mata kuliah dan **tidak memberikan akses nilai kelas baru**.
Gunakan endpoint penugasan per kelas di `/api/academic` untuk fitur nilai.

Teman backend penyimpanan file cukup menggunakan ID kelas/semester dan kode
mata kuliah yang sama. Jangan membuat tabel pengguna atau semester kedua.
Modul file tetap harus menerapkan izin aksesnya sendiri; fitur nilai tidak
menentukan kebijakan akses materi.

Data akademik lokal menggunakan SQLite yang sama dengan SSO agar integrasi
bisa langsung dicoba. Lokasi database mengikuti `AUTH_DATABASE` yang sudah
ada. Tabel baru memakai awalan `academic_`, tanpa mengubah akun, kode admin,
atau sesi yang sudah tersimpan. Sebelum penggunaan bersama di server, tim
perlu menyiapkan database bersama/persisten dan backup (misalnya PostgreSQL).
Migrasi PostgreSQL dan deployment tidak termasuk perubahan ini.

Nama kuis dan maksimum nilai ditentukan saat membuat kuis; endpoint mengubah
atau menghapus kuis belum disediakan. Ada fitur menyembunyikan kuis dengan
menonaktifkan publikasi. Tidak ada pengerjaan kuis online, perhitungan nilai
akhir, impor nilai, maupun pengiriman notifikasi.

Pengujian otomatis memakai respons SSO yang dimock dan database sementara.
Login nyata SSO tetap perlu dicoba pengguna dengan akun UI; kode ini tidak
menambahkan jalur login palsu.

## Pengujian

```bat
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Pengujian meliputi autentikasi/CSRF, batas kelas/semester/program, pencabutan
asdos, privasi nilai, desimal dan versi, audit koreksi, impor CSV/XLSX atomik,
serta konsistensi katalog dan startup berulang.
