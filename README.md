# TK_DDP1-E_E8

## Login SSO UI dan role

Backend menggunakan Python + FastAPI. Lihat [panduan SSO, admin, dan asdos](backend/SSO_GUIDE.md).

## Halaman awal publik dan login

Jalankan dari `backend/` dengan `.\.venv\Scripts\python.exe -m uvicorn main:app --reload --no-access-log`.
Buka http://127.0.0.1:8000 untuk landing page, lalu klik Login dan Continue with UI SSO.
Dashboard, materi/arsip kuis dan API tetap memerlukan SSO. Role berasal dari backend.
Frontend utama adalah file HTML/CSS/JS di root repository; hanya daftar file tertentu
yang dilayani FastAPI. Jangan menjalankan Live Server untuk mencoba integrasi login.
Halaman akun/aktivasi admin: `/account.html` (juga tautan Profil pada dashboard).
Folder `frontend/` percobaan lama tidak digunakan dan tidak perlu di-commit.
Lihat [panduan nilai](backend/GRADING_GUIDE.md) dan [kontrak API](backend/GRADING_API.md).
