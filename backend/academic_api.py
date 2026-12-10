"""Class-scoped API for the backend grading workstream."""
from datetime import datetime, timezone
from decimal import Decimal
import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from academic_store import rows
from database import INTEGRITY_ERRORS
from roster_import import MAX_BYTES, parse_roster, student_record

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
Code = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r'^[A-Z0-9_-]{1,32}$')]
NPM = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r'^[0-9]{5,20}$')]
Username = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, pattern=r'^[a-z0-9._-]{1,100}$')]
Score = Annotated[Decimal, Field(ge=0, le=1000000, max_digits=9, decimal_places=2, allow_inf_nan=False)]


class Payload(BaseModel):
    model_config = ConfigDict(extra='forbid')


class SemesterInput(Payload):
    start_year: int = Field(ge=2000, le=2200)
    term: Literal['ganjil', 'genap', 'pendek']


class CourseInput(Payload):
    code: Code
    name: Text


class CurriculumInput(Payload):
    name: Text
    credits: int = Field(ge=1, le=30)
    elective: bool = False


class ClassInput(Payload):
    course_code: Code
    semester_id: int = Field(gt=0)
    program_id: Literal['CS', 'IS', 'CS_KKI', 'AI']
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
    registration_open: bool = False


class RegistrationInput(Payload):
    open: bool


class ApplicationDecision(Payload):
    status: Literal['approved', 'rejected']


class StudentInput(Payload):
    npm: NPM
    name: Text


class QuizInput(Payload):
    title: Text
    max_score: Score = Field(gt=0)


class GradeInput(Payload):
    score: Score | None
    expected_version: int = Field(ge=0)


class PublishInput(Payload):
    published: bool
    expected_version: int = Field(ge=1)


def now():
    return datetime.now(timezone.utc).isoformat()


def own_npm(db, user):
    npm = user.get('npm', '')
    # Only the verified SSO NPM connects an account to a roster. An ambiguous
    # NPM must be resolved by admin rather than disclosing another student's data.
    if not re.fullmatch(r'[0-9]{5,20}', npm):
        return None
    matches = db.execute('SELECT username FROM users WHERE npm=?', (npm,)).fetchall()
    return npm if len(matches) == 1 and matches[0]['username'] == user['username'] else None


def class_access(db, class_id, user, manage=False):
    row = db.execute('SELECT * FROM academic_classes WHERE id=?', (class_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'Kelas tidak ditemukan.')
    manager = user['role'] == 'admin' or bool(db.execute(
        'SELECT 1 FROM academic_assignments WHERE class_id=? AND username=?',
        (class_id, user['username'])).fetchone())
    npm = own_npm(db, user)
    enrolled = npm and db.execute(
        'SELECT 1 FROM academic_enrollments WHERE class_id=? AND npm=? AND active=1',
        (class_id, npm)).fetchone()
    if not manager and (manage or not enrolled):
        raise HTTPException(403, 'Kamu tidak memiliki akses untuk kelas ini.')
    return dict(row), manager


def quiz_access(db, quiz_id, user, manage=False):
    quiz = db.execute('SELECT * FROM academic_quizzes WHERE id=?', (quiz_id,)).fetchone()
    if not quiz:
        raise HTTPException(404, 'Kuis tidak ditemukan.')
    _, manager = class_access(db, quiz['class_id'], user, manage)
    if not manager and not quiz['published']:
        raise HTTPException(404, 'Kuis belum dipublikasikan.')
    return dict(quiz), manager


def enroll(db, class_id, student):
    db.execute('INSERT INTO academic_students VALUES (:npm,:name) ON CONFLICT(npm) DO UPDATE SET name=excluded.name', student)
    db.execute('INSERT INTO academic_enrollments VALUES (?,?,1) ON CONFLICT(class_id,npm) DO UPDATE SET active=1',
               (class_id, student['npm']))


def registration_open(db, class_id):
    if not db.execute('SELECT 1 FROM academic_classes WHERE id=?', (class_id,)).fetchone():
        raise HTTPException(404, 'Kelas tidak ditemukan.')
    return bool(db.execute('SELECT 1 FROM academic_open_registrations WHERE class_id=?', (class_id,)).fetchone())


def registration_npm(db, user):
    npm = own_npm(db, user)
    if not npm:
        raise HTTPException(403, 'Pendaftaran mandiri memerlukan NPM mahasiswa yang valid dan unik dari SSO.')
    return npm


def set_application_status(db, application_id, status, reviewer):
    db.execute('UPDATE academic_asdos_applications SET status=?,reviewed_by=?,reviewed_at=? WHERE id=?',
               (status, reviewer, now(), application_id))


def create_academic_router(store, current_user, admin_user):
    router = APIRouter(prefix='/api/academic', tags=['Kelas dan nilai'], dependencies=[
        Depends(APIKeyHeader(name='X-CSRF-Token', scheme_name='CSRF', auto_error=False))])

    @router.get('/programs')
    def programs(user=Depends(current_user)):
        with store.transaction() as db:
            return {'data': rows(db.execute('SELECT * FROM academic_programs ORDER BY id'))}

    @router.get('/courses')
    def courses(program_id: str | None = None, user=Depends(current_user)):
        with store.transaction() as db:
            if program_id:
                return {'data': rows(db.execute('SELECT course_code AS code,name,credits,elective,source_url FROM academic_curricula WHERE program_id=? ORDER BY name', (program_id,)))}
            return {'data': rows(db.execute('SELECT * FROM academic_courses ORDER BY name'))}

    @router.put('/courses/{code}')
    def save_course(code: Code, payload: CourseInput, user=Depends(admin_user)):
        if code != payload.code:
            raise HTTPException(422, 'Kode pada URL dan payload harus sama.')
        with store.transaction() as db:
            db.execute('INSERT INTO academic_courses VALUES (?,?) ON CONFLICT(code) DO UPDATE SET name=excluded.name', (code, payload.name))
        return {'data': payload.model_dump()}

    @router.put('/programs/{program_id}/courses/{code}')
    def save_curriculum(program_id: str, code: Code, payload: CurriculumInput, user=Depends(admin_user)):
        with store.transaction() as db:
            if not db.execute('SELECT 1 FROM academic_programs WHERE id=?', (program_id,)).fetchone() or not db.execute('SELECT 1 FROM academic_courses WHERE code=?', (code,)).fetchone():
                raise HTTPException(404, 'Program atau mata kuliah tidak ditemukan.')
            db.execute('INSERT INTO academic_curricula VALUES (?,?,?,?,?,?) ON CONFLICT(program_id,course_code) DO UPDATE SET name=excluded.name,credits=excluded.credits,elective=excluded.elective,source_url=excluded.source_url',
                       (program_id, code, payload.name, payload.credits, int(payload.elective), 'admin'))
        return {'status': 'ok'}

    @router.get('/semesters')
    def semesters(user=Depends(current_user)):
        with store.transaction() as db:
            return {'data': rows(db.execute("SELECT *, CAST(start_year AS TEXT) || '/' || CAST(start_year+1 AS TEXT) AS academic_year FROM academic_semesters ORDER BY start_year DESC,id DESC"))}

    @router.post('/semesters', status_code=201)
    def add_semester(payload: SemesterInput, user=Depends(admin_user)):
        with store.transaction() as db:
            try:
                semester_id = db.execute('INSERT INTO academic_semesters(start_year,term) VALUES (?,?) RETURNING id',
                                         (payload.start_year, payload.term)).fetchone()['id']
            except INTEGRITY_ERRORS:
                raise HTTPException(409, 'Semester tersebut sudah ada.')
        return {'data': {'id': semester_id, **payload.model_dump()}}

    @router.get('/classes')
    def classes(user=Depends(current_user)):
        with store.transaction() as db:
            result = []
            for cls in rows(db.execute('''SELECT c.*,s.start_year,s.term,k.name AS course_name,o.class_id IS NOT NULL AS registration_open
                FROM academic_classes c JOIN academic_semesters s ON s.id=c.semester_id
                JOIN academic_curricula k ON k.course_code=c.course_code AND k.program_id=c.program_id
                LEFT JOIN academic_open_registrations o ON o.class_id=c.id ORDER BY c.id''')):
                try:
                    _, manager = class_access(db, cls['id'], user)
                except HTTPException as exc:
                    if exc.status_code == 403:
                        continue
                    raise
                result.append({**cls, 'can_manage': manager, 'registration_open': bool(cls['registration_open'])})
            return {'data': result}

    @router.get('/enrollment/classes')
    def enrollment_catalog(semester_id: int | None = Query(default=None, gt=0), program_id: str | None = None,
                           q: str = Query(default='', max_length=150), user=Depends(current_user)):
        with store.transaction() as db:
            npm = own_npm(db, user)
            data = rows(db.execute('''SELECT c.*,s.start_year,s.term,k.name AS course_name,p.name AS program_name,
                CASE WHEN e.active=1 THEN 'enrolled' WHEN e.active=0 THEN 'removed'
                     WHEN :npm IS NULL THEN 'unavailable' ELSE 'available' END AS student_status,
                CASE WHEN a.username IS NOT NULL THEN 'approved'
                     ELSE COALESCE(r.status,'none') END AS asdos_status
                FROM academic_open_registrations o JOIN academic_classes c ON c.id=o.class_id
                JOIN academic_semesters s ON s.id=c.semester_id
                JOIN academic_programs p ON p.id=c.program_id
                JOIN academic_curricula k ON k.course_code=c.course_code AND k.program_id=c.program_id
                LEFT JOIN academic_enrollments e ON e.class_id=c.id AND e.npm=:npm
                LEFT JOIN academic_assignments a ON a.class_id=c.id AND a.username=:username
                LEFT JOIN academic_asdos_applications r ON r.class_id=c.id AND r.username=:username
                WHERE c.semester_id=COALESCE(:semester_id,c.semester_id)
                    AND c.program_id=COALESCE(:program_id,c.program_id)
                    AND (instr(lower(k.name),:q)>0 OR instr(lower(c.course_code),:q)>0)
                ORDER BY s.start_year DESC,s.id DESC,k.name,c.label,c.id''',
                dict(npm=npm, username=user['username'], semester_id=semester_id, program_id=program_id, q=q.strip().lower())))
        return {'data': data}

    @router.post('/classes', status_code=201)
    def add_class(payload: ClassInput, user=Depends(admin_user)):
        with store.transaction() as db:
            if not db.execute('SELECT 1 FROM academic_semesters WHERE id=?', (payload.semester_id,)).fetchone():
                raise HTTPException(404, 'Semester tidak ditemukan.')
            if not db.execute('SELECT 1 FROM academic_curricula WHERE program_id=? AND course_code=?', (payload.program_id, payload.course_code)).fetchone():
                raise HTTPException(422, 'Mata kuliah belum terdaftar pada program ini.')
            try:
                class_id = db.execute('INSERT INTO academic_classes(course_code,semester_id,program_id,label) VALUES (:course_code,:semester_id,:program_id,:label) RETURNING id',
                                      payload.model_dump()).fetchone()['id']
            except INTEGRITY_ERRORS:
                raise HTTPException(409, 'Kelas tersebut sudah ada.')
            if payload.registration_open:
                db.execute('INSERT INTO academic_open_registrations VALUES (?)', (class_id,))
        return {'data': {'id': class_id, **payload.model_dump()}}

    @router.put('/classes/{class_id}/registration')
    def set_registration(class_id: int, payload: RegistrationInput, user=Depends(admin_user)):
        with store.transaction() as db:
            class_access(db, class_id, user)
            if payload.open:
                db.execute('INSERT INTO academic_open_registrations VALUES (?) ON CONFLICT DO NOTHING', (class_id,))
            else:
                db.execute('DELETE FROM academic_open_registrations WHERE class_id=?', (class_id,))
        return {'data': {'class_id': class_id, 'open': payload.open}}

    @router.put('/classes/{class_id}/enrollment')
    def self_enroll(class_id: int, user=Depends(current_user)):
        with store.transaction() as db:
            npm = registration_npm(db, user)
            is_open = registration_open(db, class_id)
            existing = db.execute('SELECT active FROM academic_enrollments WHERE class_id=? AND npm=?',
                                  (class_id, npm)).fetchone()
            if existing and not existing['active']:
                raise HTTPException(409, 'Keanggotaan telah dinonaktifkan. Hubungi admin.')
            if not existing:
                if not is_open:
                    raise HTTPException(409, 'Pendaftaran kelas ditutup.')
                name = user['name'].strip()[:150] or user['username']
                db.execute('INSERT INTO academic_students VALUES (?,?) ON CONFLICT(npm) DO NOTHING', (npm, name))
                db.execute('INSERT INTO academic_enrollments(class_id,npm) VALUES (?,?)', (class_id, npm))
        return {'data': {'class_id': class_id, 'status': 'enrolled'}}

    @router.put('/classes/{class_id}/asdos-application')
    def apply_asdos(class_id: int, user=Depends(current_user)):
        username = user['username']
        with store.transaction() as db:
            registration_npm(db, user)
            is_open = registration_open(db, class_id)
            existing = db.execute('SELECT * FROM academic_asdos_applications WHERE class_id=? AND username=?',
                                  (class_id, username)).fetchone()
            if existing:
                return {'data': dict(existing)}
            if db.execute('SELECT 1 FROM academic_assignments WHERE class_id=? AND username=?', (class_id, username)).fetchone():
                raise HTTPException(409, 'Kamu sudah ditugaskan sebagai asdos kelas ini.')
            if not is_open:
                raise HTTPException(409, 'Pendaftaran kelas ditutup.')
            application_id = db.execute('''INSERT INTO academic_asdos_applications(class_id,username,status,submitted_at)
                VALUES (?,?,'pending',?) RETURNING id''', (class_id, username, now())).fetchone()['id']
            return {'data': dict(db.execute('SELECT * FROM academic_asdos_applications WHERE id=?', (application_id,)).fetchone())}

    @router.get('/me/asdos-applications')
    def my_applications(user=Depends(current_user)):
        with store.transaction() as db:
            return {'data': rows(db.execute('SELECT * FROM academic_asdos_applications WHERE username=? ORDER BY id DESC',
                                           (user['username'],)))}

    @router.get('/asdos-applications')
    def applications(status: Literal['pending', 'approved', 'rejected', 'revoked'] = 'pending', user=Depends(admin_user)):
        with store.transaction() as db:
            return {'data': rows(db.execute('''SELECT a.*,u.name,u.npm,c.course_code,c.semester_id,c.program_id,c.label
                FROM academic_asdos_applications a JOIN users u ON u.username=a.username
                JOIN academic_classes c ON c.id=a.class_id WHERE a.status=? ORDER BY a.id''', (status,)))}

    @router.put('/asdos-applications/{application_id}')
    def review_application(application_id: int, payload: ApplicationDecision, user=Depends(admin_user)):
        with store.transaction() as db:
            application = db.execute('SELECT * FROM academic_asdos_applications WHERE id=?', (application_id,)).fetchone()
            if not application:
                raise HTTPException(404, 'Pendaftaran asdos tidak ditemukan.')
            if application['status'] == payload.status:
                return {'data': dict(application)}
            if application['status'] != 'pending':
                raise HTTPException(409, 'Pendaftaran asdos sudah diproses.')
            if payload.status == 'approved':
                db.execute('INSERT INTO academic_assignments VALUES (?,?) ON CONFLICT DO NOTHING',
                           (application['class_id'], application['username']))
            set_application_status(db, application_id, payload.status, user['username'])
            return {'data': dict(db.execute('SELECT * FROM academic_asdos_applications WHERE id=?', (application_id,)).fetchone())}

    @router.get('/classes/{class_id}')
    def class_detail(class_id: int, user=Depends(current_user)):
        with store.transaction() as db:
            cls, manager = class_access(db, class_id, user)
            return {'data': {**cls, 'can_manage': manager, 'registration_open': registration_open(db, class_id)}}

    @router.get('/users')
    def users(q: str = Query(default='', max_length=100), user=Depends(admin_user)):
        query = q.strip().lower()
        with store.transaction() as db:
            return {'data': rows(db.execute('SELECT username,name,npm,sso_role FROM users WHERE instr(lower(username),?)>0 OR instr(lower(name),?)>0 ORDER BY username LIMIT 100', (query, query)))}

    @router.get('/classes/{class_id}/asdos')
    def assignments(class_id: int, user=Depends(admin_user)):
        with store.transaction() as db:
            class_access(db, class_id, user)
            return {'data': rows(db.execute('SELECT a.username,u.name FROM academic_assignments a JOIN users u ON u.username=a.username WHERE class_id=? ORDER BY a.username', (class_id,)))}

    @router.put('/classes/{class_id}/asdos/{username}')
    def assign(class_id: int, username: Username, user=Depends(admin_user)):
        with store.transaction() as db:
            class_access(db, class_id, user)
            if not db.execute('SELECT 1 FROM users WHERE username=?', (username,)).fetchone():
                raise HTTPException(404, 'Pengguna harus login SSO setidaknya sekali sebelum ditugaskan.')
            db.execute('INSERT INTO academic_assignments VALUES (?,?) ON CONFLICT DO NOTHING', (class_id, username))
            application = db.execute('SELECT id FROM academic_asdos_applications WHERE class_id=? AND username=? AND status<>?',
                                     (class_id, username, 'approved')).fetchone()
            if application:
                set_application_status(db, application['id'], 'approved', user['username'])
        return {'status': 'ok'}

    @router.delete('/classes/{class_id}/asdos/{username}')
    def revoke(class_id: int, username: Username, user=Depends(admin_user)):
        with store.transaction() as db:
            class_access(db, class_id, user)
            db.execute('DELETE FROM academic_assignments WHERE class_id=? AND username=?', (class_id, username))
            application = db.execute('SELECT id FROM academic_asdos_applications WHERE class_id=? AND username=? AND status=?',
                                     (class_id, username, 'approved')).fetchone()
            if application:
                set_application_status(db, application['id'], 'revoked', user['username'])
        return {'status': 'ok'}

    @router.get('/classes/{class_id}/students')
    def roster(class_id: int, user=Depends(current_user)):
        with store.transaction() as db:
            class_access(db, class_id, user, manage=True)
            return {'data': rows(db.execute('SELECT s.* FROM academic_students s JOIN academic_enrollments e ON e.npm=s.npm WHERE e.class_id=? AND e.active=1 ORDER BY s.npm', (class_id,)))}

    @router.put('/classes/{class_id}/students/{npm}')
    def add_student(class_id: int, npm: NPM, payload: StudentInput, user=Depends(admin_user)):
        if npm != payload.npm:
            raise HTTPException(422, 'NPM pada URL dan payload harus sama.')
        with store.transaction() as db:
            class_access(db, class_id, user)
            enroll(db, class_id, student_record(payload.npm, payload.name))
        return {'data': payload.model_dump()}

    @router.delete('/classes/{class_id}/students/{npm}')
    def remove_student(class_id: int, npm: NPM, user=Depends(admin_user)):
        with store.transaction() as db:
            class_access(db, class_id, user)
            db.execute('UPDATE academic_enrollments SET active=0 WHERE class_id=? AND npm=?', (class_id, npm))
        return {'status': 'ok'}

    @router.get('/roster-template.csv')
    def template(user=Depends(admin_user)):
        return Response('npm,name\r\n', media_type='text/csv', headers={'Content-Disposition': 'attachment; filename="roster-template.csv"'})

    @router.post('/classes/{class_id}/students/import')
    async def import_students(class_id: int, request: Request, filename: str = Query(max_length=200), user=Depends(admin_user)):
        with store.transaction() as db:
            class_access(db, class_id, user)
        content = bytearray()
        async for chunk in request.stream():
            content.extend(chunk)
            if len(content) > MAX_BYTES:
                raise HTTPException(413, 'Ukuran impor maksimal 2 MB.')
        students = parse_roster(bytes(content), filename)
        with store.transaction() as db:
            class_access(db, class_id, user)
            for student in students:
                enroll(db, class_id, student)
        return {'imported': len(students), 'mode': 'upsert', 'detail': 'Mahasiswa lain tidak dihapus.'}

    @router.post('/classes/{class_id}/quizzes', status_code=201)
    def add_quiz(class_id: int, payload: QuizInput, user=Depends(current_user)):
        with store.transaction() as db:
            class_access(db, class_id, user, manage=True)
            quiz_id = db.execute('INSERT INTO academic_quizzes(class_id,title,max_score,created_by) VALUES (?,?,?,?) RETURNING id',
                                 (class_id, payload.title, str(payload.max_score), user['username'])).fetchone()['id']
            return {'data': dict(db.execute('SELECT * FROM academic_quizzes WHERE id=?', (quiz_id,)).fetchone())}

    @router.get('/classes/{class_id}/quizzes')
    def quizzes(class_id: int, user=Depends(current_user)):
        with store.transaction() as db:
            _, manager = class_access(db, class_id, user)
            return {'data': rows(db.execute('SELECT id,class_id,title,max_score,published,version FROM academic_quizzes WHERE class_id=? AND (published=1 OR ?=1) ORDER BY id', (class_id, int(manager))))}

    @router.get('/quizzes/{quiz_id}/grades')
    def grades(quiz_id: int, user=Depends(current_user)):
        with store.transaction() as db:
            quiz, manager = quiz_access(db, quiz_id, user)
            npm = own_npm(db, user)
            result = rows(db.execute('''SELECT s.npm,s.name,g.score,COALESCE(g.version,0) AS version
                FROM academic_enrollments e JOIN academic_students s ON s.npm=e.npm
                LEFT JOIN academic_grades g ON g.npm=e.npm AND g.quiz_id=?
                WHERE e.class_id=? AND e.active=1 AND (?=1 OR e.npm=?) ORDER BY e.npm''',
                (quiz_id, quiz['class_id'], int(manager), npm)))
            return {'quiz': quiz, 'data': result, 'can_manage': manager}

    @router.put('/quizzes/{quiz_id}/grades/{npm}')
    def save_grade(quiz_id: int, npm: NPM, payload: GradeInput, user=Depends(current_user)):
        with store.transaction() as db:
            quiz, _ = quiz_access(db, quiz_id, user, manage=True)
            if user.get('npm') == npm:
                raise HTTPException(403, 'Tidak boleh mengubah nilai sendiri. Minta asdos lain atau admin.')
            if not db.execute('SELECT 1 FROM academic_enrollments WHERE class_id=? AND npm=? AND active=1', (quiz['class_id'], npm)).fetchone():
                raise HTTPException(404, 'Mahasiswa tidak terdaftar aktif dalam kelas kuis ini.')
            if payload.score is not None and payload.score > Decimal(quiz['max_score']):
                raise HTTPException(422, 'Nilai melebihi nilai maksimum kuis.')
            old = db.execute('SELECT * FROM academic_grades WHERE quiz_id=? AND npm=?', (quiz_id, npm)).fetchone()
            version = old['version'] if old else 0
            if payload.expected_version != version:
                raise HTTPException(409, 'Nilai sudah berubah. Muat ulang data sebelum menyimpan.')
            score = str(payload.score) if payload.score is not None else None
            timestamp = now()
            db.execute('INSERT INTO academic_grades VALUES (?,?,?,?,?,?) ON CONFLICT(quiz_id,npm) DO UPDATE SET score=excluded.score,version=excluded.version,updated_by=excluded.updated_by,updated_at=excluded.updated_at',
                       (quiz_id, npm, score, version+1, user['username'], timestamp))
            db.execute('INSERT INTO academic_grade_history(quiz_id,npm,old_score,new_score,version,changed_by,changed_at,was_published) VALUES (?,?,?,?,?,?,?,?)',
                       (quiz_id, npm, old['score'] if old else None, score, version+1, user['username'], timestamp, quiz['published']))
        return {'data': {'npm': npm, 'score': score, 'version': version+1}}

    @router.put('/quizzes/{quiz_id}/publication')
    def publish(quiz_id: int, payload: PublishInput, user=Depends(current_user)):
        with store.transaction() as db:
            quiz, _ = quiz_access(db, quiz_id, user, manage=True)
            if payload.expected_version != quiz['version']:
                raise HTTPException(409, 'Status kuis sudah berubah. Muat ulang data.')
            db.execute('UPDATE academic_quizzes SET published=?,version=version+1,published_by=?,published_at=? WHERE id=?',
                       (int(payload.published), user['username'], now(), quiz_id))
            return {'data': dict(db.execute('SELECT * FROM academic_quizzes WHERE id=?', (quiz_id,)).fetchone())}

    @router.get('/quizzes/{quiz_id}/grades/{npm}/history')
    def history(quiz_id: int, npm: NPM, user=Depends(current_user)):
        with store.transaction() as db:
            quiz_access(db, quiz_id, user, manage=True)
            return {'data': rows(db.execute('SELECT * FROM academic_grade_history WHERE quiz_id=? AND npm=? ORDER BY id', (quiz_id, npm)))}

    @router.get('/me/grades')
    def my_grades(user=Depends(current_user)):
        with store.transaction() as db:
            npm = own_npm(db, user)
            if not npm:
                raise HTTPException(403, 'NPM mahasiswa dari SSO tidak tersedia atau ambigu. Hubungi admin.')
            return {'data': rows(db.execute('''SELECT q.id AS quiz_id,q.class_id,q.title,q.max_score,
                c.course_code,c.program_id,c.label,s.start_year,s.term,g.score,COALESCE(g.version,0) AS version
                FROM academic_quizzes q JOIN academic_classes c ON c.id=q.class_id
                JOIN academic_semesters s ON s.id=c.semester_id
                JOIN academic_enrollments e ON e.class_id=c.id AND e.npm=? AND e.active=1
                LEFT JOIN academic_grades g ON g.quiz_id=q.id AND g.npm=e.npm
                WHERE q.published=1 ORDER BY q.id''', (npm,)))}

    return router
