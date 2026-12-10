"""Penyimpanan file per kelas: materi dan scan jawaban kuis.

Aturan akses memakai helper yang sama dengan academic_api (class_access,
quiz_access, own_npm), sehingga keanggotaan kelas, penugasan asdos, dan status
publikasi kuis tidak diduplikasi di sini. CSRF dan origin untuk semua method
selain GET sudah diperiksa oleh session_guard di main.py.
"""
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
from typing import Literal
import uuid
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from fastapi.security import APIKeyHeader

from academic_api import class_access, own_npm, quiz_access
from academic_store import rows
from database import INTEGRITY_ERRORS, create_tables

SCHEMA = '''
CREATE TABLE IF NOT EXISTS academic_resources (
 id INTEGER PRIMARY KEY,
 class_id INTEGER NOT NULL REFERENCES academic_classes(id),
 kind TEXT NOT NULL CHECK(kind IN ('materi','scan_kuis')),
 title TEXT NOT NULL,
 quiz_id INTEGER REFERENCES academic_quizzes(id),
 npm TEXT REFERENCES academic_students(npm),
 original_name TEXT NOT NULL, stored_name TEXT NOT NULL UNIQUE,
 mime_type TEXT NOT NULL, size_bytes INTEGER NOT NULL, sha256 TEXT NOT NULL,
 uploaded_by TEXT NOT NULL REFERENCES users(username), created_at TEXT NOT NULL,
 CHECK((kind='materi' AND quiz_id IS NULL AND npm IS NULL)
    OR (kind='scan_kuis' AND quiz_id IS NOT NULL AND npm IS NOT NULL)),
 UNIQUE(quiz_id,npm)
);
CREATE INDEX IF NOT EXISTS academic_resources_class ON academic_resources(class_id,kind);
CREATE TABLE IF NOT EXISTS academic_resource_contents (
 resource_id INTEGER PRIMARY KEY REFERENCES academic_resources(id) ON DELETE CASCADE,
 content BLOB NOT NULL
);
'''

OOXML = 'application/vnd.openxmlformats-officedocument'
# ekstensi -> (tipe MIME yang ditetapkan server, awal isi file yang sah)
FILE_TYPES = {
    '.pdf': ('application/pdf', b'%PDF-'),
    '.png': ('image/png', b'\x89PNG\r\n\x1a\n'),
    '.jpg': ('image/jpeg', b'\xff\xd8\xff'),
    '.jpeg': ('image/jpeg', b'\xff\xd8\xff'),
    '.pptx': (OOXML + '.presentationml.presentation', b'PK\x03\x04'),
    '.docx': (OOXML + '.wordprocessingml.document', b'PK\x03\x04'),
    '.xlsx': (OOXML + '.spreadsheetml.sheet', b'PK\x03\x04'),
}
MATERIAL_EXT = set(FILE_TYPES)
SCAN_EXT = {'.pdf', '.png', '.jpg', '.jpeg'}
MAX_MATERIAL = 25 * 1024 * 1024
MAX_SCAN = 10 * 1024 * 1024
INLINE_OK = {'application/pdf', 'image/png', 'image/jpeg'}
PUBLIC_FIELDS = ('id', 'class_id', 'kind', 'title', 'quiz_id', 'npm', 'original_name',
                 'mime_type', 'size_bytes', 'uploaded_by', 'created_at')


def clean_name(filename):
    name = Path(filename.replace('\\', '/')).name
    return re.sub(r'[\x00-\x1f"]', '', name)[:150] or 'file'


async def read_body(request, limit):
    message = f'Ukuran file maksimal {limit // (1024 * 1024)} MB.'
    declared = request.headers.get('content-length', '')
    if declared.isdigit() and int(declared) > limit:
        raise HTTPException(413, message)
    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > limit:
            raise HTTPException(413, message)
    return bytes(content)


def save_file(directory, data, filename, allowed):
    """Validasi lalu simpan. Nama di disk acak, jadi nama dari pengguna tidak pernah menjadi path."""
    name = clean_name(filename)
    ext = Path(name).suffix.lower()
    if ext not in allowed:
        raise HTTPException(422, 'Format file harus salah satu dari: ' + ', '.join(sorted(allowed)) + '.')
    mime, magic = FILE_TYPES[ext]
    if not data.startswith(magic):
        raise HTTPException(422, 'Isi file tidak sesuai dengan ekstensinya.')
    stored = uuid.uuid4().hex + ext
    if directory is not None:
        directory.mkdir(parents=True, exist_ok=True)
        (directory / stored).write_bytes(data)
    return dict(original_name=name, stored_name=stored, mime_type=mime,
                size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest())


def public(row):
    out = {key: row[key] for key in PUBLIC_FIELDS}
    out['download_url'] = f"/api/resources/{row['id']}/download"
    return out


def init_resources_schema(store):
    """Siapkan tabel metadata file akademik saat startup aplikasi."""
    with store.transaction() as db:
        create_tables(db, SCHEMA)


def create_resources_router(store, current_user, files_dir=None):
    directory = None if store.auth.database_url else Path(files_dir or os.getenv('RESOURCES_DIR') or store.auth.path.parent / 'resources')

    router = APIRouter(prefix='/api/resources', tags=['Resource file'], dependencies=[
        Depends(APIKeyHeader(name='X-CSRF-Token', scheme_name='CSRF', auto_error=False))])

    def insert(saved, user, data, **fields):
        values = dict(fields, **saved, uploaded_by=user['username'],
                      created_at=datetime.now(timezone.utc).isoformat())
        try:
            with store.transaction() as db:
                columns = ','.join(values)  # nama kolom dari kode ini, nilai lewat placeholder
                marks = ','.join('?' * len(values))
                new_id = db.execute(f'INSERT INTO academic_resources({columns}) VALUES ({marks}) RETURNING id',
                                    tuple(values.values())).fetchone()['id']
                if directory is None:
                    db.execute('INSERT INTO academic_resource_contents VALUES (?,?)', (new_id, data))
                return dict(db.execute('SELECT * FROM academic_resources WHERE id=?', (new_id,)).fetchone())
        except INTEGRITY_ERRORS as error:
            if directory is not None:
                (directory / saved['stored_name']).unlink(missing_ok=True)
            if 'UNIQUE' in str(error) or getattr(error, 'sqlstate', None) == '23505':
                raise HTTPException(409, 'Scan untuk mahasiswa dan kuis ini sudah ada. Hapus dulu jika ingin menggantinya.')
            raise HTTPException(404, 'Kelas atau kuis tidak ditemukan.')
        except Exception:
            if directory is not None:
                (directory / saved['stored_name']).unlink(missing_ok=True)
            raise

    def load(resource_id, user, manage=False):
        """Ambil resource yang boleh dilihat. Yang tidak berhak selalu 404 agar keberadaannya tidak bocor."""
        with store.transaction() as db:
            row = db.execute('SELECT * FROM academic_resources WHERE id=?', (resource_id,)).fetchone()
            if row is None:
                raise HTTPException(404, 'Resource tidak ditemukan.')
            row = dict(row)
            try:
                if row['kind'] == 'materi':
                    class_access(db, row['class_id'], user)
                else:
                    _, manager = quiz_access(db, row['quiz_id'], user)
                    if not manager and own_npm(db, user) != row['npm']:
                        raise HTTPException(404)
            except HTTPException:
                raise HTTPException(404, 'Resource tidak ditemukan.')
            if manage:
                class_access(db, row['class_id'], user, manage=True)  # 403 bila bukan pengelola
        return row

    @router.get('/classes/{class_id}')
    def list_resources(class_id: int, kind: Literal['materi', 'scan_kuis'] | None = None, user=Depends(current_user)):
        with store.transaction() as db:
            _, manager = class_access(db, class_id, user)
            sql = ('SELECT r.* FROM academic_resources r LEFT JOIN academic_quizzes q ON q.id=r.quiz_id '
                   'WHERE r.class_id=?')
            args = [class_id]
            if kind:
                sql += ' AND r.kind=?'
                args.append(kind)
            if not manager:  # mahasiswa: semua materi, dan hanya scan miliknya pada kuis yang sudah publik
                sql += " AND (r.kind='materi' OR (r.npm=? AND q.published=1))"
                args.append(own_npm(db, user))
            data = rows(db.execute(sql + ' ORDER BY r.id DESC', args))
        return {'data': [public(row) for row in data], 'can_manage': manager}

    @router.post('/classes/{class_id}/materials', status_code=201)
    async def upload_material(class_id: int, request: Request, title: str = Query(min_length=1, max_length=200),
                              filename: str = Query(min_length=1, max_length=200), user=Depends(current_user)):
        title = title.strip()
        if not title:
            raise HTTPException(422, 'Judul wajib diisi.')
        with store.transaction() as db:
            class_access(db, class_id, user, manage=True)
        data = await read_body(request, MAX_MATERIAL)
        saved = save_file(directory, data, filename, MATERIAL_EXT)
        return {'data': public(insert(saved, user, data, class_id=class_id, kind='materi', title=title))}

    @router.post('/quizzes/{quiz_id}/scans', status_code=201)
    async def upload_scan(quiz_id: int, request: Request, npm: str = Query(pattern=r'^[0-9]{5,20}$'),
                          filename: str = Query(min_length=1, max_length=200), user=Depends(current_user)):
        with store.transaction() as db:
            quiz, _ = quiz_access(db, quiz_id, user, manage=True)
            if not db.execute('SELECT 1 FROM academic_enrollments WHERE class_id=? AND npm=? AND active=1',
                              (quiz['class_id'], npm)).fetchone():
                raise HTTPException(422, 'NPM bukan mahasiswa aktif di kelas ini.')
        data = await read_body(request, MAX_SCAN)
        saved = save_file(directory, data, filename, SCAN_EXT)
        row = insert(saved, user, data, class_id=quiz['class_id'], kind='scan_kuis',
                     title='Scan ' + quiz['title'], quiz_id=quiz_id, npm=npm)
        return {'data': public(row)}

    @router.get('/{resource_id}/download')
    def download(resource_id: int, inline: bool = False, user=Depends(current_user)):
        row = load(resource_id, user)
        disposition = 'inline' if inline and row['mime_type'] in INLINE_OK else 'attachment'
        if directory is None:
            with store.transaction() as db:
                file = db.execute('SELECT content FROM academic_resource_contents WHERE resource_id=?',
                                  (resource_id,)).fetchone()
            if file is None:
                raise HTTPException(404, 'File tidak ditemukan di penyimpanan.')
            filename = quote(row['original_name'], safe='')
            return Response(file['content'], media_type=row['mime_type'],
                            headers={'Content-Disposition': f"{disposition}; filename*=UTF-8''{filename}"})
        path = directory / row['stored_name']
        if not path.is_file():
            raise HTTPException(404, 'File tidak ditemukan di penyimpanan.')
        return FileResponse(path, media_type=row['mime_type'], filename=row['original_name'],
                            content_disposition_type=disposition)

    @router.delete('/{resource_id}')
    def delete_resource(resource_id: int, user=Depends(current_user)):
        row = load(resource_id, user, manage=True)
        with store.transaction() as db:
            db.execute('DELETE FROM academic_resources WHERE id=?', (resource_id,))
        if directory is not None:
            (directory / row['stored_name']).unlink(missing_ok=True)
        return {'data': {'id': resource_id, 'deleted': True}}

    return router
