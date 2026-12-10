from dataclasses import replace
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, parse_qsl, quote, urlencode, urlsplit
import uuid

from fastapi.testclient import TestClient

from auth_store import digest
from main import create_app
from settings import Config

API = 'https://pachill-api.example.org'
WEB = 'https://pachill.web.app'
VERIFIER = 'v' * 43


class WebDeploymentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        config = Config(origin=API, web_origin=WEB, database=Path(temp.name) / 'auth.sqlite3', admin_sso_username='demo.admin')
        test_database = os.getenv('PACHILL_TEST_DATABASE_URL')
        if test_database:
            import psycopg
            from psycopg import sql
            schema = 'pachill_test_' + uuid.uuid4().hex
            with psycopg.connect(test_database, autocommit=True) as db:
                db.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))

            def delete_schema():
                with psycopg.connect(test_database, autocommit=True) as db:
                    db.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))

            self.addCleanup(delete_schema)
            url = urlsplit(test_database)
            options = parse_qsl(url.query) + [('options', f'-c search_path={schema}')]
            config = replace(config, database_url=url._replace(query=urlencode(options, quote_via=quote)).geturl())
        app = create_app(config)
        self.app = app
        self.client = TestClient(app, base_url=API, follow_redirects=False)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def start_login(self, username='demo.admin', npm='12345'):
        first = self.client.get('/auth/login', params={'challenge': digest(VERIFIER), 'next': '/kelas.html?id=1'})
        self.assertEqual(first.status_code, 303)
        service = parse_qs(urlsplit(first.headers['location']).query)['service'][0]
        state = parse_qs(urlsplit(service).query)['state'][0]
        identity = dict(username=username, name='Demo SSO User', npm=npm, sso_role='mahasiswa')
        with patch('main.verify_ticket', new=AsyncMock(return_value=identity)):
            finish = self.client.get('/auth/callback', params={'state': state, 'ticket': 'ST-valid'})
        self.assertEqual(finish.status_code, 303)
        target = urlsplit(finish.headers['location'])
        self.assertEqual((target.scheme, target.hostname, target.path), ('https', 'pachill.web.app', '/login.html'))
        self.assertFalse(target.query)
        return parse_qs(target.fragment)['sso_code'][0]

    def exchange(self, code, verifier=VERIFIER, origin=WEB):
        return self.client.post('/api/auth/exchange', headers={'Origin': origin}, json={'code': code, 'verifier': verifier})

    def login_headers(self, username='demo.admin', npm='12345'):
        claim = self.exchange(self.start_login(username, npm))
        self.assertEqual(claim.status_code, 200, claim.text)
        self.assertEqual(claim.json()['next'], '/kelas.html?id=1')
        headers = {'Origin': WEB, 'Authorization': 'Bearer ' + claim.json()['token']}
        profile = self.client.get('/api/auth/me', headers=headers).json()
        return {**headers, 'X-CSRF-Token': profile['csrf_token']}, profile['data']

    def test_exchange_checks_verifier_origin_and_replay(self):
        code = self.start_login()
        self.assertEqual(self.client.get('/api/auth/me').status_code, 401)
        self.assertEqual(self.exchange(code, origin='https://unrelated.example').status_code, 403)
        self.assertEqual(self.exchange(code, verifier='x' * 43).status_code, 401)
        good = self.exchange(code)
        self.assertEqual(good.status_code, 200)
        self.assertIn('no-store', good.headers['cache-control'])
        self.assertNotIn('set-cookie', good.headers)
        self.assertEqual(self.exchange(code).status_code, 401)
        bare = {'Origin': WEB, 'Authorization': 'Bearer ' + good.json()['token']}
        profile = self.client.get('/api/auth/me', headers=bare)
        self.assertEqual(profile.json()['data']['role'], 'admin')
        self.assertEqual(self.client.post('/api/auth/logout', headers=bare).status_code, 403)
        logout = self.client.post('/api/auth/logout', headers={**bare, 'X-CSRF-Token': profile.json()['csrf_token']})
        self.assertEqual(parse_qs(urlsplit(logout.json()['logout_url']).query)['url'], [WEB + '/'])
        self.assertEqual(self.client.get('/api/auth/me', headers=bare).status_code, 401)

    def test_cross_origin_class_enrollment_upload_and_download(self):
        probe = {'Access-Control-Request-Method': 'PUT', 'Access-Control-Request-Headers': 'authorization,x-csrf-token'}
        self.assertEqual(self.client.options('/api/academic/classes/1/enrollment', headers={**probe, 'Origin': WEB}).status_code, 200)
        self.assertEqual(self.client.options('/api/academic/classes/1/enrollment', headers={**probe, 'Origin': 'https://unrelated.example'}).status_code, 400)
        headers, _ = self.login_headers()
        semester = self.client.post('/api/academic/semesters', headers=headers, json={'start_year': 2026, 'term': 'ganjil'})
        self.assertEqual(semester.status_code, 201, semester.text)
        cls = self.client.post('/api/academic/classes', headers=headers, json={
            'semester_id': semester.json()['data']['id'], 'course_code': 'CSGE601020', 'program_id': 'CS', 'label': 'A', 'registration_open': True,
        })
        self.assertEqual(cls.status_code, 201, cls.text)
        class_id = cls.json()['data']['id']
        data = b'%PDF-1.7\nTest academic material.'
        upload = self.client.post(f'/api/resources/classes/{class_id}/materials?title=Example&filename=notes.pdf',
                                  headers=headers, content=data)
        self.assertEqual(upload.status_code, 201, upload.text)
        download = upload.json()['data']['download_url']
        student, profile = self.login_headers('demo.student', '54321')
        self.assertEqual(profile['role'], 'mahasiswa')
        self.assertEqual(self.client.get(download, headers=student).status_code, 404)
        catalog = self.client.get('/api/academic/enrollment/classes', headers=student)
        self.assertEqual(catalog.status_code, 200, catalog.text)
        self.assertEqual(catalog.json()['data'][0]['id'], class_id)
        joined = self.client.put(f'/api/academic/classes/{class_id}/enrollment', headers=student)
        self.assertEqual(joined.status_code, 200, joined.text)
        result = self.client.get(download, headers=student)
        self.assertEqual(result.content, data)
        self.assertEqual(result.headers['access-control-allow-origin'], WEB)
        self.assertIn('Content-Disposition', result.headers['access-control-expose-headers'])
