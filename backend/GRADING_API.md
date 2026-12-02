# Kontrak API kelas dan nilai untuk tim

Base URL lokal: `http://127.0.0.1:8000/api/academic`.
Semua endpoint memerlukan cookie sesi SSO. Semua POST/PUT/DELETE memerlukan
header `X-CSRF-Token` dari `GET /api/auth/me`. Browser harus memakai origin
yang sama dengan backend; nilai default adalah `http://127.0.0.1:8000`.

Respons umumnya `{"data": ...}`; error FastAPI `{"detail": ...}`. HTTP 401:
login ulang; 403: izin/CSRF ditolak; 404: data tidak tersedia; 409: duplikat
atau konflik versi; 413: impor terlalu besar; 422: validasi gagal. Detail
validasi Pydantic dapat berupa array, jadi frontend jangan mengasumsikan
`detail` selalu string.

| Method | Path | Hak akses | Fungsi |
|---|---|---|---|
| GET | /programs | Pengguna aplikasi | Empat program studi |
| GET | /courses?program_id=CS | Pengguna aplikasi | Katalog; filter opsional |
| PUT | /courses/{code} | Admin | Tambah/perbaiki nama mata kuliah utama |
| PUT | /programs/{program_id}/courses/{code} | Admin | Tambah/perbaiki hubungan kurikulum |
| GET | /semesters | Pengguna aplikasi | Daftar semester |
| POST | /semesters | Admin | Buat semester |
| GET | /classes | Pengguna aplikasi | Kelas yang boleh diakses; admin semua |
| POST | /classes | Admin | Buat kelas |
| GET | /classes/{id} | Anggota kelas/asdos/admin | Detail kelas dan can_manage |
| GET | /users?q=... | Admin | Cari akun yang pernah login SSO (maksimal 100) |
| GET | /classes/{id}/asdos | Admin | Daftar asdos kelas |
| PUT | /classes/{id}/asdos/{username} | Admin | Tambah penugasan, tanpa body |
| DELETE | /classes/{id}/asdos/{username} | Admin | Cabut penugasan |
| GET | /classes/{id}/students | Asdos kelas/admin | Daftar mahasiswa aktif |
| PUT | /classes/{id}/students/{npm} | Admin | Tambah/perbaiki mahasiswa dan daftar kelas |
| DELETE | /classes/{id}/students/{npm} | Admin | Nonaktifkan keanggotaan |
| GET | /roster-template.csv | Admin | Unduh header CSV |
| POST | /classes/{id}/students/import?filename=... | Admin | Impor CSV/XLSX, byte mentah |
| POST | /classes/{id}/quizzes | Asdos kelas/admin | Buat kuis |
| GET | /classes/{id}/quizzes | Anggota kelas/asdos/admin | Mahasiswa hanya kuis publik |
| GET | /quizzes/{id}/grades | Anggota kelas/asdos/admin | Pengelola: tabel kelas; mahasiswa: diri sendiri |
| PUT | /quizzes/{id}/grades/{npm} | Asdos kelas/admin | Simpan nilai dengan expected_version |
| PUT | /quizzes/{id}/publication | Asdos kelas/admin | Publikasikan/sembunyikan dengan expected_version |
| GET | /quizzes/{id}/grades/{npm}/history | Asdos kelas/admin | Riwayat nilai |
| GET | /me/grades | Mahasiswa berdasarkan NPM SSO | Seluruh nilai sendiri yang dipublikasikan |

Payload persis dan tipe lengkap tersedia di `/openapi.json` dan `/docs`.
Payload tidak menerima field tambahan. ID kelas/kuis/semester adalah integer
yang dikembalikan server, bukan kode mata kuliah atau nomor semester kuliah.
ID program: `CS`, `IS`, `CS_KKI`, `AI`. NPM wajib string, jangan diubah menjadi angka.

Contoh respons tabel nilai:

```json
{
  "quiz": {"id":1,"class_id":1,"title":"Kuis 1","max_score":"20","published":0,"version":1,"created_by":"asdos.ui","published_by":null,"published_at":null},
  "data": [{"npm":"1234567890","name":"Mahasiswa Satu","score":null,"version":0}],
  "can_manage":true
}
```

Untuk menyimpan, kirim `{"score":"17.5","expected_version":0}`. Respons:
`{"data":{"npm":"1234567890","score":"17.5","version":1}}`.
Simpan versi baru di frontend. Untuk perubahan berikutnya kirim versi 1.
Skor belum diisi adalah `null`; jangan menggunakan konversi JavaScript yang
mengubah input kosong menjadi 0. Saat menampilkan desimal boleh menggunakan
koma lokal, tetapi kirim format titik ke API. Jangan merender nama dari
impor/SSO/judul kuis menggunakan HTML mentah.

Contoh fetch dari frontend pada origin backend yang sama:

```javascript
const me = await fetch('/api/auth/me', {credentials:'same-origin'}).then(r => r.json());
const result = await fetch('/api/academic/quizzes/1/grades/1234567890', {
  method:'PUT', credentials:'same-origin',
  headers:{'Content-Type':'application/json','X-CSRF-Token':me.csrf_token},
  body:JSON.stringify({score:'17.5',expected_version:0})
});
const response = await result.json();
if (!result.ok) { /* tampilkan response.detail; jika 409, ambil data ulang */ }
```

Contoh impor (file dari input file HTML):

```javascript
await fetch(`/api/academic/classes/1/students/import?filename=${encodeURIComponent(file.name)}`, {
  method:'POST', credentials:'same-origin',
  headers:{'Content-Type':'application/octet-stream','X-CSRF-Token':me.csrf_token},
  body:file
});
```

Frontend memperoleh kelas melalui GET /classes, lalu memeriksa `can_manage`
untuk menampilkan halaman pengelola. Jangan menentukan izin hanya dari
`/api/auth/me.role`: asdos bisa menjadi mahasiswa di kelas lain. Backend selalu
memeriksa penugasan/keanggotaan per kelas. `class_ids` pada `/api/auth/me`
menunjukkan kelas penugasan asdos, sedangkan `course_ids` adalah penugasan
legacy yang tidak dipakai untuk memberi izin pada API nilai baru.

Untuk teman backend file: gunakan `academic_classes.id`, relasinya ke
`academic_semesters.id`, `academic_courses.code`, dan `academic_programs.id`.
Nama program/SKS ada di `academic_curricula`. Jika endpoint file diintegrasikan
ke aplikasi FastAPI yang sama, gunakan dependency current_user dan helper
class_access dari academic_api sesuai kebijakan akses file yang disepakati.
Hindari membuat API file di bawah /api/academic tanpa berkoordinasi.
