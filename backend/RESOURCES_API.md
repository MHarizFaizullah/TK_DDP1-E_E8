# Kontrak API resource (penyimpanan file) untuk tim

Base URL lokal: `http://127.0.0.1:8000/api/resources`.
Semua endpoint memerlukan cookie sesi SSO. Semua POST/DELETE memerlukan header
`X-CSRF-Token` dari `GET /api/auth/me`, sama seperti API nilai. File tidak
pernah dilayani sebagai file statis; semuanya lewat endpoint di bawah, yang
memakai `class_access` dan `quiz_access` milik `academic_api`.

Respons sukses `{"data": ...}`; error `{"detail": ...}`. 401: login ulang;
403: izin/CSRF ditolak; 404: data tidak tersedia (juga untuk resource milik
orang lain, supaya keberadaannya tidak bocor); 409: scan ganda; 413: file
terlalu besar; 422: validasi gagal (format, isi file, NPM).

| Method | Path | Hak akses | Fungsi |
|---|---|---|---|
| GET | /classes/{class_id}?kind=materi\|scan_kuis | Anggota kelas/asdos kelas/admin | Daftar resource yang boleh dilihat, plus `can_manage` |
| POST | /classes/{class_id}/materials?title=...&filename=... | Asdos kelas/admin | Unggah materi, byte mentah |
| POST | /quizzes/{quiz_id}/scans?npm=...&filename=... | Asdos kelas/admin | Unggah scan jawaban satu mahasiswa, byte mentah |
| GET | /{resource_id}/download?inline=true | Sesuai aturan di bawah | Unduh; `inline` hanya untuk PDF/PNG/JPG |
| DELETE | /{resource_id} | Asdos kelas/admin | Hapus resource dan filenya |

Aturan akses:
- `materi`: semua mahasiswa aktif di kelas, asdos kelas, dan admin boleh melihat dan mengunduh.
- `scan_kuis`: hanya mahasiswa pemilik scan (NPM SSO terverifikasi), dan hanya
  setelah kuis dipublikasikan. Asdos kelas dan admin selalu boleh.
- Unggah dan hapus: hanya asdos yang ditugaskan di kelas itu, atau admin.
- Satu mahasiswa hanya punya satu scan per kuis. Untuk mengganti, hapus dulu lalu unggah ulang.

Batas file: materi PDF, PPTX, DOCX, XLSX, PNG, JPG (maks 25 MB); scan PDF, PNG,
JPG (maks 10 MB). Isi file diperiksa terhadap ekstensinya. Nama file dari
pengguna tidak pernah dipakai sebagai path di disk. `npm` wajib string 5 sampai
20 digit, jangan diubah menjadi angka.

Contoh item daftar:

```json
{
  "id": 3, "class_id": 1, "kind": "materi", "title": "Slide 1",
  "quiz_id": null, "npm": null, "original_name": "slide.pdf",
  "mime_type": "application/pdf", "size_bytes": 20481,
  "uploaded_by": "asdos.ui", "created_at": "2026-12-03T08:15:00+00:00",
  "download_url": "/api/resources/3/download"
}
```

Contoh unggah (byte mentah, sama seperti impor roster):

```javascript
const me = await fetch('/api/auth/me', {credentials:'same-origin'}).then(r => r.json());
const query = new URLSearchParams({title: 'Slide 1', filename: file.name});
const res = await fetch(`/api/resources/classes/1/materials?${query}`, {
  method:'POST', credentials:'same-origin',
  headers:{'Content-Type':'application/octet-stream','X-CSRF-Token':me.csrf_token},
  body:file
});
const body = await res.json();
if (!res.ok) { /* tampilkan body.detail; bisa string atau array */ }
```

Untuk scan, ganti URL menjadi `/api/resources/quizzes/1/scans?npm=12345&filename=...`.

Menampilkan file: pakai tautan biasa, misalnya
`<a href="/api/resources/3/download?inline=true" target="_blank">`. Jangan
memakai `<iframe>`, karena `main.py` mengirim `X-Frame-Options: DENY` untuk
semua respons. Jangan merender `title` atau `original_name` sebagai HTML mentah.

Penyimpanan: file ada di `backend/data/resources/` (sudah masuk `.gitignore`
lewat `backend/data/`), metadata di tabel `academic_resources` pada database
yang sama. Lokasi folder bisa diubah dengan env `RESOURCES_DIR` (dikelola
melalui `backend/settings.py`).

## Integrasi di aplikasi

Router resource sudah terpasang di `backend/main.py` pada prefix `/api/resources`,
dan tabel `academic_resources` diinisialisasi otomatis saat startup aplikasi
melalui `init_resources_schema(academic)` di `lifespan`. Untuk verifikasi,
jalankan `python -m unittest discover -s tests` dari folder `backend`.
