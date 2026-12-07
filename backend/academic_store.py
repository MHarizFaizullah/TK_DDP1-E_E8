"""Academic tables share the existing SQLite database and SSO users.

All grade writes and permission checks run in the same transaction. No legacy
course-wide assignment grants access to these class-scoped tables.
"""
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3

SCHEMA = '''
CREATE TABLE IF NOT EXISTS academic_programs (
 id TEXT PRIMARY KEY, name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS academic_courses (
 code TEXT PRIMARY KEY, name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS academic_curricula (
 program_id TEXT NOT NULL REFERENCES academic_programs(id),
 course_code TEXT NOT NULL REFERENCES academic_courses(code),
 name TEXT NOT NULL, credits INTEGER NOT NULL CHECK(credits BETWEEN 1 AND 30),
 elective INTEGER NOT NULL CHECK(elective IN (0,1)), source_url TEXT NOT NULL,
 PRIMARY KEY(program_id,course_code)
);
CREATE TABLE IF NOT EXISTS academic_semesters (
 id INTEGER PRIMARY KEY, start_year INTEGER NOT NULL CHECK(start_year BETWEEN 2000 AND 2200),
 term TEXT NOT NULL CHECK(term IN ('ganjil','genap','pendek')),
 UNIQUE(start_year,term)
);
CREATE TABLE IF NOT EXISTS academic_classes (
 id INTEGER PRIMARY KEY,
 course_code TEXT NOT NULL REFERENCES academic_courses(code),
 semester_id INTEGER NOT NULL REFERENCES academic_semesters(id),
 program_id TEXT NOT NULL REFERENCES academic_programs(id), label TEXT NOT NULL,
 UNIQUE(course_code,semester_id,program_id,label)
);
CREATE TABLE IF NOT EXISTS academic_assignments (
 class_id INTEGER NOT NULL REFERENCES academic_classes(id),
 username TEXT NOT NULL REFERENCES users(username),
 PRIMARY KEY(class_id,username)
);
CREATE TABLE IF NOT EXISTS academic_open_registrations (
 class_id INTEGER PRIMARY KEY REFERENCES academic_classes(id)
);
CREATE TABLE IF NOT EXISTS academic_asdos_applications (
 id INTEGER PRIMARY KEY,
 class_id INTEGER NOT NULL REFERENCES academic_classes(id),
 username TEXT NOT NULL REFERENCES users(username),
 status TEXT NOT NULL CHECK(status IN ('pending','approved','rejected','revoked')),
 submitted_at TEXT NOT NULL,
 reviewed_by TEXT REFERENCES users(username), reviewed_at TEXT,
 UNIQUE(class_id,username)
);
CREATE TABLE IF NOT EXISTS academic_students (
 npm TEXT PRIMARY KEY, name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS academic_enrollments (
 class_id INTEGER NOT NULL REFERENCES academic_classes(id),
 npm TEXT NOT NULL REFERENCES academic_students(npm),
 active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
 PRIMARY KEY(class_id,npm)
);
CREATE TABLE IF NOT EXISTS academic_quizzes (
 id INTEGER PRIMARY KEY, class_id INTEGER NOT NULL REFERENCES academic_classes(id),
 title TEXT NOT NULL, max_score TEXT NOT NULL,
 published INTEGER NOT NULL DEFAULT 0 CHECK(published IN (0,1)),
 version INTEGER NOT NULL DEFAULT 1,
 created_by TEXT NOT NULL REFERENCES users(username),
 published_by TEXT REFERENCES users(username), published_at TEXT
);
CREATE TABLE IF NOT EXISTS academic_grades (
 quiz_id INTEGER NOT NULL REFERENCES academic_quizzes(id),
 npm TEXT NOT NULL REFERENCES academic_students(npm), score TEXT,
 version INTEGER NOT NULL, updated_by TEXT NOT NULL REFERENCES users(username),
 updated_at TEXT NOT NULL,
 PRIMARY KEY(quiz_id,npm)
);
CREATE TABLE IF NOT EXISTS academic_grade_history (
 id INTEGER PRIMARY KEY, quiz_id INTEGER NOT NULL REFERENCES academic_quizzes(id),
 npm TEXT NOT NULL REFERENCES academic_students(npm),
 old_score TEXT, new_score TEXT, version INTEGER NOT NULL,
 changed_by TEXT NOT NULL REFERENCES users(username), changed_at TEXT NOT NULL,
 was_published INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS academic_enrollment_npm ON academic_enrollments(npm,class_id);
CREATE INDEX IF NOT EXISTS academic_assignment_user ON academic_assignments(username,class_id);
'''


class AcademicStore:
    def __init__(self, auth_store):
        self.auth = auth_store

    def init(self):
        with self.transaction() as db:
            db.executescript(SCHEMA)
            source = Path(__file__).with_name('course_catalog.json')
            catalogue = json.loads(source.read_text(encoding='utf-8'))
            for program in catalogue['programs']:
                db.execute('INSERT OR IGNORE INTO academic_programs VALUES (?,?)',
                           (program['id'], program['name']))
                for course in program['courses']:
                    db.execute('INSERT OR IGNORE INTO academic_courses VALUES (?,?)',
                               (course['code'], course['name']))
                    db.execute('INSERT OR IGNORE INTO academic_curricula VALUES (?,?,?,?,?,?)',
                               (program['id'], course['code'], course['name'], course['credits'],
                                int(course['elective']), program['source_url']))

    @contextmanager
    def transaction(self):
        with self.auth.connect() as db:
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('BEGIN IMMEDIATE')
            yield db


def rows(cursor):
    return [dict(row) for row in cursor]
