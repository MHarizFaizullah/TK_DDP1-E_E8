import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import resources_api
from main import create_app
from settings import Config, load_config

ORIGIN = 'http://127.0.0.1:8000'
PDF = b'%PDF-1.4 isi percobaan'


class ResourceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = Config(database=Path(self.temp.name) / 'test.sqlite3')
        self.app = create_app(self.config)
        self.client = TestClient(self.app, base_url=ORIGIN, follow_redirects=False)
        self.client.__enter__()
        self.auth = self.app.state.store
        self.files = Path(self.temp.name) / 'resources'
        for username, npm in [('admin', '99999'), ('asdos', '88888'), ('asdos2', '77777'),
                              ('student', '12345'), ('student2', '54321'), ('outsider', '66666')]:
            self.auth.login(dict(username=username, name=username, npm=npm, sso_role='mahasiswa'), 3600)
        with self.auth.connect() as db:
            db.execute('INSERT INTO admins VALUES (?)', ('admin',))
        self.sign_in('admin')
        semester = self.academic('POST', '/semesters', {'start_year': 2026, 'term': 'ganjil'})['data']['id']
        self.cls = self.new_class(semester, 'E')
        self.other = self.new_class(semester, 'F')
        self.academic('PUT', f'/classes/{self.cls}/asdos/asdos')
        self.academic('PUT', f'/classes/{self.other}/asdos/asdos2')
        for npm, name in [('12345', 'Student'), ('54321', 'Student Two')]:
            self.academic('PUT', f'/classes/{self.cls}/students/{npm}', {'npm': npm, 'name': name})
        self.quiz = self.new_quiz('Kuis 1')
        self.quiz2 = self.new_quiz('Kuis 2')

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp.cleanup()

    def sign_in(self, username):
        with self.auth.connect() as db:
            identity = dict(db.execute('SELECT * FROM users WHERE username=?', (username,)).fetchone())
        token = self.auth.login(identity, 3600)
        self.client.cookies.clear()
        self.client.cookies.set(self.config.cookie_name, token)
        self.csrf = self.auth.session(token)['csrf']

    def academic(self, method, path, payload=None, expected=None):
        headers = {'X-CSRF-Token': self.csrf, 'Origin': ORIGIN}
        response = self.client.request(method, '/api/academic' + path, json=payload, headers=headers)
        self.assertLess(response.status_code, 300, response.text)
        return response.json()

    def new_class(self, semester, label):
        return self.academic('POST', '/classes', dict(course_code='CSGE601020', semester_id=semester,
                                                      program_id='CS', label=label))['data']['id']

    def new_quiz(self, title):
        return self.academic('POST', f'/classes/{self.cls}/quizzes', {'title': title, 'max_score': '20'})['data']['id']

    def publish(self, quiz):
        self.academic('PUT', f'/quizzes/{quiz}/publication', dict(published=True, expected_version=1))

    def res(self, method, path, expected, body=None, **params):
        headers = {'X-CSRF-Token': self.csrf, 'Origin': ORIGIN, 'Content-Type': 'application/octet-stream'}
        response = self.client.request(method, '/api/resources' + path, content=body, params=params, headers=headers)
        self.assertEqual(response.status_code, expected, response.text)
        return response

    def materi(self, expected=201, body=PDF, filename='slide.pdf', cls=None):
        return self.res('POST', f'/classes/{cls or self.cls}/materials', expected, body,
                        title='Slide 1', filename=filename)

    def scan(self, quiz=None, npm='12345', expected=201, body=PDF):
        return self.res('POST', f'/quizzes/{quiz or self.quiz}/scans', expected, body, npm=npm, filename='jawaban.pdf')

    def test_materi_visible_and_downloadable_by_enrolled_students(self):
        self.sign_in('asdos')
        item = self.materi().json()['data']
        self.assertEqual(item['kind'], 'materi')
        self.sign_in('student')
        listing = self.res('GET', f'/classes/{self.cls}', 200).json()
        self.assertEqual([r['id'] for r in listing['data']], [item['id']])
        self.assertFalse(listing['can_manage'])
        download = self.res('GET', f"/{item['id']}/download", 200)
        self.assertEqual(download.content, PDF)
        self.assertTrue(download.headers['content-disposition'].startswith('attachment'))
        self.assertEqual(download.headers['x-content-type-options'], 'nosniff')
        inline = self.res('GET', f"/{item['id']}/download", 200, inline='true')
        self.assertTrue(inline.headers['content-disposition'].startswith('inline'))

    def test_outsiders_cannot_see_class_resources(self):
        self.sign_in('asdos')
        item = self.materi().json()['data']
        self.sign_in('outsider')
        self.res('GET', f'/classes/{self.cls}', 403)
        self.res('GET', f"/{item['id']}/download", 404)

    def test_only_assigned_staff_manage_the_class(self):
        self.sign_in('student')
        self.materi(403)
        self.sign_in('asdos2')  # asdos kelas lain
        self.materi(403)
        self.sign_in('admin')
        self.materi(201)

    def test_rejects_bad_files(self):
        self.sign_in('asdos')
        self.materi(422, body=b'MZ', filename='virus.exe')
        self.materi(422, body=b'bukan pdf', filename='palsu.pdf')
        self.materi(422, body=b'', filename='kosong.pdf')
        old = resources_api.MAX_MATERIAL
        resources_api.MAX_MATERIAL = 10
        try:
            self.materi(413)
        finally:
            resources_api.MAX_MATERIAL = old

    def test_user_filename_never_becomes_a_path(self):
        self.sign_in('asdos')
        item = self.materi(filename='../../evil.pdf').json()['data']
        self.assertEqual(item['original_name'], 'evil.pdf')
        stored = list(self.files.iterdir())
        self.assertEqual(len(stored), 1)
        self.assertRegex(stored[0].name, r'^[0-9a-f]{32}\.pdf$')

    def test_scan_visible_only_to_owner_after_publication(self):
        self.sign_in('asdos')
        scan = self.scan().json()['data']
        self.sign_in('student')
        self.res('GET', f"/{scan['id']}/download", 404)  # kuis belum publik
        self.sign_in('asdos')
        self.res('GET', f"/{scan['id']}/download", 200)
        self.publish(self.quiz)
        self.sign_in('student')
        self.assertEqual(self.res('GET', f"/{scan['id']}/download", 200).content, PDF)
        self.assertEqual(len(self.res('GET', f'/classes/{self.cls}?kind=scan_kuis', 200).json()['data']), 1)
        self.sign_in('student2')  # mahasiswa lain di kelas yang sama
        self.res('GET', f"/{scan['id']}/download", 404)
        self.assertEqual(self.res('GET', f'/classes/{self.cls}?kind=scan_kuis', 200).json()['data'], [])
        self.sign_in('outsider')
        self.res('GET', f"/{scan['id']}/download", 404)

    def test_scan_rules(self):
        self.sign_in('asdos')
        self.scan()
        self.scan(expected=409)                      # satu scan per mahasiswa per kuis
        self.scan(npm='66666', expected=422)         # bukan mahasiswa kelas ini
        self.res('POST', '/quizzes/9999/scans', 404, PDF, npm='12345', filename='a.pdf')
        self.sign_in('student')
        self.scan(quiz=self.quiz2, expected=403)
        self.sign_in('asdos2')
        self.scan(quiz=self.quiz2, expected=403)

    def test_delete_removes_record_and_file(self):
        self.sign_in('asdos')
        item = self.materi().json()['data']
        self.sign_in('student')
        self.res('DELETE', f"/{item['id']}", 403)
        self.sign_in('asdos')
        self.res('DELETE', f"/{item['id']}", 200)
        self.res('GET', f"/{item['id']}/download", 404)
        self.assertEqual(list(self.files.iterdir()), [])

    def test_login_and_csrf_are_enforced(self):
        self.sign_in('asdos')
        self.client.cookies.clear()
        self.assertEqual(self.client.get(f'/api/resources/classes/{self.cls}').status_code, 401)
        self.sign_in('asdos')
        response = self.client.post(f'/api/resources/classes/{self.cls}/materials', content=PDF,
                                    params=dict(title='x', filename='x.pdf'), headers={'Origin': ORIGIN})
        self.assertEqual(response.status_code, 403)

    def test_resources_schema_initialized_on_startup_and_resources_dir_config(self):
        with self.app.state.academic.transaction() as db:
            table = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='academic_resources'").fetchone()
        self.assertIsNotNone(table)
        custom_dir = Path(self.temp.name) / 'custom_res'
        with patch.dict(os.environ, {'RESOURCES_DIR': str(custom_dir)}):
            cfg = load_config()
        self.assertEqual(cfg.effective_resources_dir, custom_dir)


if __name__ == '__main__':
    unittest.main()
