"""Server-side sessions and application roles; independent of academic data tables."""
from contextlib import contextmanager
import hashlib
from pathlib import Path
import secrets
import time

from database import connect, create_tables, table_exists


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class Store:
    def __init__(self, path, admin_sso_username="", database_url=""):
        self.path = Path(path)
        self.admin_sso_username = admin_sso_username
        self.database_url = database_url

    @contextmanager
    def connect(self, *, write=False):
        with connect(self.path, self.database_url, write=write) as connection:
            yield connection

    def init(self):
        if not self.database_url:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect(write=True) as db:
            create_tables(db, '''
                CREATE TABLE IF NOT EXISTS users (
                    username TEXT PRIMARY KEY, name TEXT NOT NULL,
                    npm TEXT NOT NULL, sso_role TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY, username TEXT,
                    csrf TEXT NOT NULL, expires DOUBLE PRECISION NOT NULL,
                    state_hash TEXT, service TEXT, next_path TEXT, started DOUBLE PRECISION
                );
                CREATE TABLE IF NOT EXISTS web_login_pending (
                    token_hash TEXT PRIMARY KEY REFERENCES sessions(token_hash) ON DELETE CASCADE,
                    challenge TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS web_login_codes (
                    code_hash TEXT PRIMARY KEY, challenge TEXT NOT NULL,
                    username TEXT NOT NULL REFERENCES users(username),
                    next_path TEXT NOT NULL, expires DOUBLE PRECISION NOT NULL
                );
                CREATE TABLE IF NOT EXISTS admins (username TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS asdos_courses (
                    username TEXT NOT NULL, course_id TEXT NOT NULL,
                    PRIMARY KEY (username, course_id)
                );
                CREATE TABLE IF NOT EXISTS admin_bootstrap (
                    id INTEGER PRIMARY KEY CHECK (id=1), code_hash TEXT NOT NULL,
                    expires DOUBLE PRECISION NOT NULL, consumed_by TEXT
                );
                CREATE TABLE IF NOT EXISTS claim_attempts (
                    username TEXT PRIMARY KEY, failures INTEGER NOT NULL,
                    locked_until DOUBLE PRECISION NOT NULL
                );
            ''')

    def new_pending(self, origin, next_path, challenge=None):
        from urllib.parse import urlencode
        raw = secrets.token_urlsafe(32)
        state = secrets.token_urlsafe(32)
        service = origin + "/auth/callback?" + urlencode({"state": state})
        now = time.time()
        with self.connect(write=True) as db:
            db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
            db.execute(
                "INSERT INTO sessions VALUES (?,NULL,?,?,?,?,?,?)",
                (digest(raw), secrets.token_urlsafe(32), now + 600,
                 digest(state), service, next_path, now),
            )
            if challenge:
                db.execute("INSERT INTO web_login_pending VALUES (?,?)", (digest(raw), challenge))
        return raw, service

    def session(self, raw):
        if not raw or len(raw) > 200:
            return None
        with self.connect() as db:
            row = db.execute("SELECT * FROM sessions WHERE token_hash=? AND expires>?",
                             (digest(raw), time.time())).fetchone()
        return dict(row) if row else None

    def consume_pending(self, raw, state):
        if not raw or not state or len(raw) > 200 or len(state) > 200:
            return None
        with self.connect(write=True) as db:
            row = db.execute("SELECT s.*,p.challenge FROM sessions s LEFT JOIN web_login_pending p "
                             "ON p.token_hash=s.token_hash WHERE s.token_hash=? AND s.expires>?",
                             (digest(raw), time.time())).fetchone()
            if not row or not row["state_hash"] or not secrets.compare_digest(row["state_hash"], digest(state)):
                return None
            db.execute("DELETE FROM sessions WHERE token_hash=?", (digest(raw),))
            return dict(row)

    @staticmethod
    def save_identity(db, identity):
        db.execute("INSERT INTO users VALUES (:username,:name,:npm,:sso_role) "
                   "ON CONFLICT(username) DO UPDATE SET name=excluded.name, npm=excluded.npm, sso_role=excluded.sso_role", identity)

    @staticmethod
    def issue_session(db, username, seconds):
        raw = secrets.token_urlsafe(32)
        db.execute("INSERT INTO sessions (token_hash,username,csrf,expires) VALUES (?,?,?,?)",
                   (digest(raw), username, secrets.token_urlsafe(32), time.time() + seconds))
        return raw

    def login(self, identity, seconds):
        with self.connect(write=True) as db:
            self.save_identity(db, identity)
            return self.issue_session(db, identity['username'], seconds)

    def create_web_code(self, identity, challenge, next_path):
        raw = secrets.token_urlsafe(32)
        now = time.time()
        with self.connect(write=True) as db:
            self.save_identity(db, identity)
            db.execute('DELETE FROM web_login_codes WHERE expires<=?', (now,))
            db.execute('INSERT INTO web_login_codes VALUES (?,?,?,?,?)',
                       (digest(raw), challenge, identity['username'], next_path, now + 90))
        return raw

    def exchange_web_code(self, code, verifier, seconds):
        code_hash = digest(code)
        with self.connect(write=True) as db:
            row = db.execute('SELECT * FROM web_login_codes WHERE code_hash=? AND expires>?',
                             (code_hash, time.time())).fetchone()
            if not row or not secrets.compare_digest(row['challenge'], digest(verifier)):
                return None
            db.execute('DELETE FROM web_login_codes WHERE code_hash=?', (code_hash,))
            return self.issue_session(db, row['username'], seconds), row['next_path']

    def delete_session(self, raw):
        if raw:
            with self.connect(write=True) as db:
                db.execute("DELETE FROM sessions WHERE token_hash=?", (digest(raw),))

    def profile(self, username):
        with self.connect() as db:
            user = db.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
            if not user:
                return None
            courses = [row['course_id'] for row in db.execute(
                "SELECT course_id FROM asdos_courses WHERE username=? ORDER BY course_id", (username,))]
            admin = db.execute("SELECT 1 FROM admins WHERE username=?", (username,)).fetchone()
            class_ids = [row['class_id'] for row in db.execute(
                "SELECT class_id FROM academic_assignments WHERE username=? ORDER BY class_id", (username,))] if table_exists(
                    db, 'academic_assignments') else []
        profile = dict(user)
        if username == self.admin_sso_username:
            role, source = "admin", "admin_config"
        elif admin:
            role, source = "admin", "special_code"
        elif courses or class_ids:
            role, source = "asdos", "admin_assignment"
        elif user["sso_role"] == "mahasiswa":
            role, source = "mahasiswa", "sso"
        else:
            role, source = "mahasiswa", "sso_default"
        profile.update(role=role, role_source=source, course_ids=courses, class_ids=class_ids)
        return profile

    def can_claim_admin(self):
        if self.admin_sso_username:
            return False
        with self.connect() as db:
            return db.execute("SELECT 1 FROM admins LIMIT 1").fetchone() is None

    def create_admin_code(self):
        if self.admin_sso_username:
            raise ValueError("Admin dikelola melalui ADMIN_SSO_USERNAME.")
        code = secrets.token_urlsafe(32)
        with self.connect(write=True) as db:
            if db.execute("SELECT 1 FROM admins LIMIT 1").fetchone():
                raise ValueError("Admin pertama sudah ada; kode bootstrap baru tidak dibuat.")
            db.execute("INSERT INTO admin_bootstrap VALUES (1,?,?,NULL) ON CONFLICT(id) "
                       "DO UPDATE SET code_hash=excluded.code_hash,expires=excluded.expires,consumed_by=NULL",
                       (digest(code), time.time() + 24 * 60 * 60))
            db.execute("DELETE FROM claim_attempts")
        return code

    def claim_admin(self, username, code):
        if self.admin_sso_username:
            return 409
        now = time.time()
        with self.connect(write=True) as db:
            attempt = db.execute("SELECT * FROM claim_attempts WHERE username=?", (username,)).fetchone()
            if attempt and attempt["locked_until"] > now:
                return 429
            if db.execute("SELECT 1 FROM admins LIMIT 1").fetchone():
                return 409
            row = db.execute("SELECT * FROM admin_bootstrap WHERE id=1").fetchone()
            if not row or row["consumed_by"] or row["expires"] <= now or not secrets.compare_digest(row["code_hash"], digest(code)):
                failures = (attempt["failures"] if attempt and attempt["locked_until"] == 0 else 0) + 1
                db.execute("INSERT INTO claim_attempts VALUES (?,?,?) ON CONFLICT(username) DO UPDATE SET "
                           "failures=excluded.failures,locked_until=excluded.locked_until",
                           (username, failures, now + 900 if failures >= 5 else 0))
                return 403
            db.execute("UPDATE admin_bootstrap SET consumed_by=? WHERE id=1", (username,))
            db.execute("INSERT INTO admins VALUES (?)", (username,))
            return 200

    def rotate_session(self, raw, seconds):
        old = self.session(raw)
        new = secrets.token_urlsafe(32)
        with self.connect(write=True) as db:
            db.execute("DELETE FROM sessions WHERE token_hash=?", (digest(raw),))
            db.execute("INSERT INTO sessions (token_hash,username,csrf,expires) VALUES (?,?,?,?)",
                       (digest(new), old["username"], secrets.token_urlsafe(32), time.time() + seconds))
        return new

    def set_asdos(self, username, courses):
        with self.connect(write=True) as db:
            db.execute("DELETE FROM asdos_courses WHERE username=?", (username,))
            db.executemany("INSERT INTO asdos_courses VALUES (?,?)", [(username, course) for course in sorted(set(courses))])

    def list_asdos(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT username, course_id FROM asdos_courses ORDER BY username,course_id")]
