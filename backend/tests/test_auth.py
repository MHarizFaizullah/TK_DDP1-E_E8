import asyncio
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi.testclient import TestClient

from auth_store import digest
from main import create_app
from settings import Config
from ui_cas import InvalidTicket, SSOUnavailable, parse_identity, verify_ticket

ORIGIN = "http://127.0.0.1:8000"


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = Config(database=Path(self.temp.name) / "auth.sqlite3")
        self.app = create_app(self.config)
        self.client = TestClient(self.app, base_url=ORIGIN, follow_redirects=False)
        self.client.__enter__()
        self.store = self.app.state.store

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp.cleanup()

    def begin(self):
        response = self.client.get("/auth/login")
        self.assertEqual(response.status_code, 303)
        parsed = urlsplit(response.headers["location"])
        self.assertEqual((parsed.netloc, parsed.path), ("sso.ui.ac.id", "/cas2/login"))
        service = parse_qs(parsed.query)["service"][0]
        state = parse_qs(urlsplit(service).query)["state"][0]
        return state, service

    def login(self, username="mhs.ui", sso_role="mahasiswa"):
        if self.client.get("/api/auth/me").status_code == 200:
            self.client.post("/api/auth/logout", headers=self.headers())
        state, service = self.begin()
        raw_pending = self.client.cookies[self.config.cookie_name]
        identity = {"username": username, "name": "Mahasiswa UI", "npm": "12345", "sso_role": sso_role}
        with patch("main.verify_ticket", new=AsyncMock(return_value=identity)) as verifier:
            response = self.client.get("/auth/callback", params={"state": state, "ticket": "ST-valid"})
        self.assertEqual(response.status_code, 303)
        verifier.assert_awaited_once_with(self.config, "ST-valid", service)
        self.assertNotEqual(raw_pending, self.client.cookies[self.config.cookie_name])
        self.assertIsNone(self.store.session(raw_pending))
        profile = self.client.get("/api/auth/me").json()
        return profile

    def headers(self):
        return {"X-CSRF-Token": self.client.get("/api/auth/me").json()["csrf_token"], "Origin": ORIGIN}

    def make_admin(self):
        profile = self.login()
        code = self.store.create_admin_code()
        response = self.client.post("/api/auth/admin/claim", json={"code": code}, headers=self.headers())
        self.assertEqual(response.status_code, 200)
        return code

    def test_landing_login_and_required_assets_are_public(self):
        self.assertEqual(self.client.get("/health").json(), {"status": "ok"})
        for path in ["/", "/index.html", "/login.html", "/script.js", "/style.css", "/assets/pachill.png"]:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            self.assertNotIn("set-cookie", response.headers)
        for path in ["/account.html", "/student-dashboard.html", "/kuis.html", "/materi.html", "/auth.js", "/auth.css", "/docs", "/openapi.json", "/materials/example.pdf"]:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 303)
                self.assertTrue(response.headers["location"].startswith("/login.html?"))
                self.assertIn("no-store", response.headers["cache-control"])
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_login_student_and_frontend(self):
        profile = self.login()
        self.assertEqual(profile["data"]["role"], "mahasiswa")
        self.assertEqual(profile["data"]["role_source"], "sso")
        self.assertIn("csrf_token", profile)
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/auth.js").status_code, 200)

    def test_public_files_do_not_expose_sources_or_database_even_after_login(self):
        for authenticated in [False, True]:
            if authenticated:
                self.login()
            for path in ['/backend/main.py', '/backend/account.html', '/.git/config', '/README.md', '/backend/.env', '/assets/../backend/main.py', '/assets/private.pdf']:
                result = self.client.get(path)
                self.assertIn(result.status_code, {303, 404}, path)
                self.assertNotIn('from fastapi', result.text)

    def test_public_home_post_cannot_bypass_authentication_or_csrf(self):
        self.assertEqual(self.client.post('/').status_code,401)
        self.login()
        self.assertEqual(self.client.post('/').status_code,403)

    def test_role_selection_redirects_to_login_and_does_not_create_session(self):
        response = self.client.get('/role.html')
        self.assertEqual(response.status_code,303)
        self.assertEqual(response.headers['location'],'/login.html')
        self.assertNotIn('set-cookie', response.headers)

    def test_staff_defaults_to_mahasiswa_and_cannot_access_admin_endpoints(self):
        profile = self.login(sso_role='staff')
        self.assertEqual(profile['data']['role'], 'mahasiswa')
        self.assertEqual(profile['data']['role_source'], 'sso_default')
        for path in ['/', '/login.html', '/style.css', '/account.html', '/auth.js', '/student-dashboard.html', '/api/academic/classes']:
            self.assertEqual(self.client.get(path).status_code,200,path)
        self.assertEqual(self.client.get('/api/admin/asdos').status_code,403)

    def test_configured_admin_matches_verified_username_and_skips_account_redirect(self):
        config = Config(database=Path(self.temp.name) / 'configured.sqlite3', admin_sso_username='owner.ui')
        app = create_app(config)
        with TestClient(app, base_url=ORIGIN, follow_redirects=False) as client:
            for username, expected_role in [('other.ui', 'mahasiswa'), ('owner.ui', 'admin')]:
                client.cookies.clear()
                service = parse_qs(urlsplit(client.get('/auth/login').headers['location']).query)['service'][0]
                state = parse_qs(urlsplit(service).query)['state'][0]
                identity = dict(username=username, name='Same Name', npm='', sso_role='staff')
                with patch('main.verify_ticket', new=AsyncMock(return_value=identity)):
                    result = client.get('/auth/callback', params=dict(state=state, ticket='ST-valid'))
                self.assertEqual(result.headers['location'], '/student-dashboard.html')
                profile = client.get('/api/auth/me').json()
                self.assertEqual(profile['data']['role'], expected_role)
                claim = client.post('/api/auth/admin/claim', json={'code': 'old'},
                                    headers={'X-CSRF-Token': profile['csrf_token']})
                self.assertEqual(claim.status_code, 409)
            with self.assertRaises(ValueError):
                app.state.store.create_admin_code()

    def test_login_button_and_default_cas_target(self):
        page = self.client.get('/login.html')
        self.assertIn('onclick="loginSSO()"',page.text)
        self.assertNotIn('simulateSSO()',page.text)
        response = self.client.get('/auth/login')
        self.assertEqual(response.status_code,303)
        self.assertTrue(response.headers['location'].startswith('https://sso.ui.ac.id/cas2/login?'))
        token = self.client.cookies[self.config.cookie_name]
        self.assertEqual(self.store.session(token)['next_path'],'/student-dashboard.html')

    def test_staff_is_never_automatically_asdos(self):
        profile = self.login(sso_role="staff")
        self.assertEqual(profile["data"]["role"], "mahasiswa")
        self.assertEqual(self.client.get("/api/admin/asdos").status_code, 403)
        self.assertEqual(self.client.get("/api/courses/DDP1/manage-access").status_code, 403)

    def test_undocumented_asdos_role_is_not_trusted(self):
        self.assertEqual(self.login(sso_role="asdos")["data"]["role"], "mahasiswa")

    def test_missing_sso_role_defaults_to_mahasiswa(self):
        self.assertEqual(self.login(sso_role="")["data"]["role"], "mahasiswa")

    def test_unsolicited_and_wrong_state_are_rejected(self):
        with patch("main.verify_ticket", new=AsyncMock()) as verifier:
            self.assertEqual(self.client.get("/auth/callback?state=fake&ticket=ST-fake").status_code, 400)
            self.begin()
            self.assertEqual(self.client.get("/auth/callback", params={"state": "fake☃", "ticket": "ST-fake"}).status_code, 400)
            verifier.assert_not_awaited()

    def test_expired_pending_rejected(self):
        state, _ = self.begin()
        with self.store.connect() as db:
            db.execute("UPDATE sessions SET expires=?", (time.time() - 1,))
        self.assertEqual(self.client.get("/auth/callback", params={"state": state, "ticket": "ST-old"}).status_code, 400)

    def test_validation_failure_and_outage_do_not_login(self):
        for failure, status in [(InvalidTicket(), 401), (SSOUnavailable(), 502)]:
            state, _ = self.begin()
            with patch("main.verify_ticket", new=AsyncMock(side_effect=failure)):
                response = self.client.get("/auth/callback", params={"state": state, "ticket": "ST-invalid"})
            self.assertEqual(response.status_code, status)
            self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_callback_replay_rejected(self):
        state, _ = self.begin()
        with patch("main.verify_ticket", new=AsyncMock(return_value={"username":"mhs", "name":"Mhs", "npm":"1", "sso_role":"mahasiswa"})) as verifier:
            self.assertEqual(self.client.get("/auth/callback", params={"state":state, "ticket":"ST-valid"}).status_code, 303)
            self.assertEqual(self.client.get("/auth/callback", params={"state":state, "ticket":"ST-valid"}).status_code, 400)
            self.assertEqual(verifier.await_count, 1)

    def test_admin_claim_requires_sso_csrf_and_valid_code(self):
        code = self.store.create_admin_code()
        self.assertEqual(self.client.post("/api/auth/admin/claim", json={"code": code}).status_code, 401)
        self.login()
        self.assertEqual(self.client.post("/api/auth/admin/claim", json={"code": code}).status_code, 403)
        headers = self.headers()
        self.assertEqual(self.client.post("/api/auth/admin/claim", json={"code":"wrong"}, headers=headers).status_code, 403)
        old_token = self.client.cookies[self.config.cookie_name]
        response = self.client.post("/api/auth/admin/claim", json={"code":code}, headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["role"], "admin")
        self.assertIsNone(self.store.session(old_token))
        self.assertNotEqual(old_token, self.client.cookies[self.config.cookie_name])
        with self.assertRaises(ValueError):
            self.store.create_admin_code()
        self.assertEqual(self.client.post("/api/auth/admin/claim", json={"code":code}, headers=self.headers()).status_code, 409)

    def test_admin_code_expires_and_attempts_are_limited(self):
        self.login()
        code = self.store.create_admin_code()
        with self.store.connect() as db:
            db.execute("UPDATE admin_bootstrap SET expires=?", (time.time()-1,))
        self.assertEqual(self.client.post("/api/auth/admin/claim", json={"code":code}, headers=self.headers()).status_code, 403)
        self.store.create_admin_code()
        for _ in range(5):
            self.assertEqual(self.client.post("/api/auth/admin/claim", json={"code":"wrong"}, headers=self.headers()).status_code, 403)
        self.assertEqual(self.client.post("/api/auth/admin/claim", json={"code":"wrong"}, headers=self.headers()).status_code, 429)

    def test_admin_can_assign_and_revoke_asdos_by_course(self):
        self.make_admin()
        response = self.client.put("/api/admin/asdos/student.ui", json={"course_ids":["DDP1-E", "DDP1-E"]}, headers=self.headers())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["course_ids"], ["DDP1-E"])
        self.assertEqual(len(self.client.get("/api/admin/asdos").json()["data"]), 1)
        self.login("student.ui")
        profile = self.client.get("/api/auth/me").json()["data"]
        self.assertEqual(profile["role"], "asdos")
        self.assertEqual(profile["role_source"], "admin_assignment")
        self.assertEqual(self.client.get("/api/courses/DDP1-E/manage-access").status_code, 200)
        self.assertEqual(self.client.get("/api/courses/MATDIS/manage-access").status_code, 403)
        self.assertEqual(self.client.get("/api/admin/asdos").status_code, 403)
        self.assertEqual(self.client.put("/api/admin/asdos/attacker", json={"course_ids":["DDP1-E"]}, headers=self.headers()).status_code, 403)
        # A revoked assignment affects an already signed-in user immediately.
        self.store.set_asdos("student.ui", [])
        self.assertEqual(self.client.get("/api/auth/me").json()["data"]["role"], "mahasiswa")
        self.assertEqual(self.client.get("/api/courses/DDP1-E/manage-access").status_code, 403)

    def test_student_cannot_manage_course(self):
        self.login()
        self.assertEqual(self.client.get("/api/courses/DDP1-E/manage-access").status_code, 403)

    def test_admin_can_manage_any_course(self):
        self.make_admin()
        self.assertEqual(self.client.get("/api/courses/ANY/manage-access").status_code, 200)

    def test_logout_revokes_session_and_requires_csrf(self):
        self.login()
        token = self.client.cookies[self.config.cookie_name]
        self.assertEqual(self.client.post("/api/auth/logout").status_code, 403)
        response = self.client.post("/api/auth/logout", headers=self.headers())
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["logout_url"].startswith("https://sso.ui.ac.id/cas2/logout?"))
        self.assertIsNone(self.store.session(token))
        self.client.cookies.set(self.config.cookie_name, token)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_wrong_origin_is_rejected_even_with_csrf(self):
        self.login()
        headers = self.headers()
        headers["Origin"] = "https://evil.example"
        self.assertEqual(self.client.post("/api/auth/logout", headers=headers).status_code, 403)

    def test_expired_login_session_and_forged_cookies_rejected(self):
        self.login()
        with self.store.connect() as db:
            db.execute("UPDATE sessions SET expires=?", (time.time()-1,))
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        self.client.cookies.set(self.config.cookie_name, "forged")
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_only_hashes_of_session_tokens_are_stored(self):
        self.login()
        token = self.client.cookies[self.config.cookie_name]
        with self.store.connect() as db:
            row = db.execute("SELECT token_hash FROM sessions WHERE username IS NOT NULL").fetchone()
        self.assertEqual(row[0], digest(token))
        self.assertNotEqual(row[0], token)

    def test_open_redirects_and_host_header_are_rejected(self):
        for next_url in ["//evil.example", "https://evil.example", "/\\evil.example", "/auth/callback"]:
            response = self.client.get("/auth/login", params={"next":next_url})
            token = self.client.cookies[self.config.cookie_name]
            self.assertEqual(self.store.session(token)["next_path"], "/")
        self.assertEqual(self.client.get("/health", headers={"Host":"evil.example"}).status_code, 400)

    def test_frontend_does_not_expose_server_files(self):
        self.login()
        for path in ["/.env", "/backend/data/auth.sqlite3", "/data/auth.sqlite3", "/main.py", "/%2e%2e/backend/main.py"]:
            self.assertEqual(self.client.get(path).status_code, 404, path)

    def test_https_cookies_are_secure(self):
        config = Config(origin="https://hub.example", database=Path(self.temp.name)/"https.sqlite3")
        app = create_app(config)
        with TestClient(app, base_url="https://hub.example", follow_redirects=False) as client:
            response = client.get("/auth/login")
            header = response.headers["set-cookie"].lower()
            self.assertIn("secure", header)
            self.assertIn("httponly", header)
            self.assertIn("samesite=lax", header)

    def test_new_portal_pages_require_auth_and_allow_authenticated_sso_users(self):
        for path in ["/kelas.html", "/enrollment.html", "/portal.js"]:
            anon = self.client.get(path)
            self.assertEqual(anon.status_code, 303, path)
            self.assertTrue(anon.headers["location"].startswith("/login.html?"), path)
        self.login(sso_role="staff")
        for path in ["/kelas.html", "/enrollment.html", "/portal.js"]:
            self.assertEqual(self.client.get(path).status_code, 200, path)
        self.login(sso_role="mahasiswa")
        for path in ["/kelas.html", "/enrollment.html", "/portal.js"]:
            self.assertEqual(self.client.get(path).status_code, 200, path)

    def test_admin_claim_enabled_flag_in_me(self):
        profile = self.login()
        self.assertTrue(profile["admin_claim_enabled"])
        self.make_admin()
        after = self.client.get("/api/auth/me").json()
        self.assertFalse(after["admin_claim_enabled"])
        config = Config(database=Path(self.temp.name) / "env_admin.sqlite3", admin_sso_username="owner.ui")
        app = create_app(config)
        with TestClient(app, base_url=ORIGIN, follow_redirects=False) as client:
            service = parse_qs(urlsplit(client.get("/auth/login").headers["location"]).query)["service"][0]
            state = parse_qs(urlsplit(service).query)["state"][0]
            identity = dict(username="other.ui", name="Other", npm="", sso_role="mahasiswa")
            with patch("main.verify_ticket", new=AsyncMock(return_value=identity)):
                client.get("/auth/callback", params=dict(state=state, ticket="ST-valid"))
            self.assertFalse(client.get("/api/auth/me").json()["admin_claim_enabled"])


class CASTests(unittest.TestCase):
    def test_parses_real_protocol_attributes(self):
        body = b'<cas:serviceResponse xmlns:cas="http://www.yale.edu/tp/cas"><cas:authenticationSuccess><cas:user>Student.UI</cas:user><cas:attributes><cas:nama>Nama Mahasiswa</cas:nama><cas:peran_user>mahasiswa</cas:peran_user><cas:npm>123</cas:npm></cas:attributes></cas:authenticationSuccess></cas:serviceResponse>'
        identity = parse_identity(body)
        self.assertEqual(identity["username"], "student.ui")
        self.assertEqual(identity["sso_role"], "mahasiswa")

    def test_rejects_invalid_or_unsafe_xml(self):
        for body in [b'not xml', b'<!DOCTYPE x [<!ENTITY e "bad">]><x>&e;</x>',
                     b'<cas:serviceResponse xmlns:cas="http://www.yale.edu/tp/cas"><cas:authenticationFailure/></cas:serviceResponse>']:
            with self.assertRaises((SSOUnavailable, InvalidTicket)):
                parse_identity(body)

    def test_cas_service_and_tls_defaults_are_preserved(self):
        original = httpx.AsyncClient
        observed = []
        def handler(request):
            observed.append(request)
            return httpx.Response(200, content=b'<cas:serviceResponse xmlns:cas="http://www.yale.edu/tp/cas"><cas:authenticationSuccess><cas:user>mhs</cas:user></cas:authenticationSuccess></cas:serviceResponse>')
        def factory(**kwargs):
            self.assertNotIn("verify", kwargs)  # httpx verifies TLS by default.
            self.assertFalse(kwargs["follow_redirects"])
            return original(transport=httpx.MockTransport(handler), **kwargs)
        service = ORIGIN + "/auth/callback?state=example"
        with patch("ui_cas.httpx.AsyncClient", side_effect=factory):
            identity = asyncio.run(verify_ticket(Config(), "ST-example", service))
        self.assertEqual(identity["username"], "mhs")
        self.assertEqual(str(observed[0].url.copy_with(query=None)), "https://sso.ui.ac.id/cas2/serviceValidate")
        self.assertEqual(observed[0].url.params["service"], service)


if __name__ == "__main__":
    unittest.main()
