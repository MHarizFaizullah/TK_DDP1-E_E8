from contextlib import asynccontextmanager
import secrets
import re
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from auth_store import Store, digest
from academic_store import AcademicStore
from academic_api import create_academic_router
from resources_api import create_resources_router, init_resources_schema
from settings import load_config
from ui_cas import InvalidTicket, SSOUnavailable, verify_ticket


def safe_next(value):
    value = value or "/"
    if (not value.startswith("/") or value.startswith("//") or "\\" in value
            or any(ord(char) < 32 for char in value)
            or urlsplit(value).netloc or urlsplit(value).scheme
            or urlsplit(value).path.startswith("/auth/")):
        return "/"
    return value


def current_user(request: Request):
    if not getattr(request.state, "user", None):
        raise HTTPException(401, "Login SSO diperlukan.")
    return request.state.user


def admin_user(user=Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Hanya admin yang boleh melakukan tindakan ini.")
    return user


class AdminClaim(BaseModel):
    code: str = Field(min_length=1, max_length=200)


class AsdosAssignment(BaseModel):
    course_ids: list[str] = Field(min_length=1, max_length=50)


class WebLoginExchange(BaseModel):
    code: str = Field(pattern=r'^[a-zA-Z0-9_-]{43}$')
    verifier: str = Field(pattern=r'^[a-zA-Z0-9_-]{43}$')


def create_app(config=None):
    config = config or load_config()
    store = Store(config.database, config.admin_sso_username, config.database_url)
    academic = AcademicStore(store)
    # Publish specific frontend files, never the repository directory itself.
    pages = {name: config.frontend / name for name in (
        "index.html", "login.html", "script.js", "portal.js", "style.css",
        "student-dashboard.html", "kuis.html", "materi.html", "kelas.html", "enrollment.html",
        "assets/pachill.png", "assets/pachill.jpeg",
    )}
    pages.update({"account.html": Path(__file__).with_name("account.html"),
                  "auth.js": Path(__file__).with_name("auth.js"),
                  "auth.css": Path(__file__).with_name("auth.css")})
    public_pages = {"/", "/index.html", "/login.html", "/role.html", "/script.js", "/style.css",
                    "/assets/pachill.png", "/assets/pachill.jpeg"}

    @asynccontextmanager
    async def lifespan(app):
        store.init()
        academic.init()
        init_resources_schema(academic)
        yield

    app = FastAPI(title="Academic Hub", lifespan=lifespan, redoc_url=None)
    app.state.store = store
    app.state.config = config
    app.state.academic = academic

    def set_cookie(response, token, seconds):
        response.set_cookie(config.cookie_name, token, max_age=seconds,
                            httponly=True, secure=config.secure_cookie, samesite="lax", path="/")

    @app.middleware("http")
    async def session_guard(request, call_next):
        path = request.url.path
        token = request.cookies.get(config.cookie_name)
        if config.web_origin and path.startswith('/api/'):
            scheme, _, value = request.headers.get('Authorization', '').partition(' ')
            token = value if scheme.lower() == 'bearer' else None
        request.state.token = token
        session = store.session(token)
        request.state.session = session
        request.state.user = store.profile(session["username"]) if session and session["username"] else None
        public = request.method in {"GET", "HEAD"} and path in public_pages | {"/health", "/auth/login", "/auth/callback"}
        public = public or bool(config.web_origin and request.method == 'POST' and path == '/api/auth/exchange')
        if not public and not request.state.user:
            if path.startswith("/api/") or request.method not in {"GET", "HEAD"}:
                response = JSONResponse({"detail": "Login SSO diperlukan."}, 401)
            else:
                response = RedirectResponse("/login.html?" + urlencode({"next": safe_next(path + ("?" + request.url.query if request.url.query else ""))}), 303)
        elif not public and request.method not in {"GET", "HEAD", "OPTIONS"}:
            supplied = request.headers.get("X-CSRF-Token", "")
            origin = request.headers.get("Origin")
            if (len(supplied) > 200 or not secrets.compare_digest(digest(supplied), digest(session["csrf"]))
                    or (origin is not None and origin != (config.web_origin or config.origin))):
                response = JSONResponse({"detail": "Token CSRF atau origin tidak valid."}, 403)
            else:
                response = await call_next(request)
        else:
            response = await call_next(request)
        response.headers["Cache-Control"] = "private, no-store, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[urlsplit(config.origin).hostname])
    if config.web_origin:
        app.add_middleware(CORSMiddleware, allow_origins=[config.web_origin],
                           allow_methods=['GET', 'HEAD', 'POST', 'PUT', 'DELETE'],
                           allow_headers=['Authorization', 'Content-Type', 'X-CSRF-Token'],
                           expose_headers=['Content-Disposition'])

    @app.get("/health")
    def health_check():
        return {"status": "ok"}

    @app.get("/auth/login")
    def login(request: Request, next: str = "/student-dashboard.html", challenge: str = ''):
        target = safe_next(next)
        if config.web_origin and not re.fullmatch(r'[0-9a-f]{64}', challenge):
            return RedirectResponse(config.web_origin + '/login.html?' + urlencode({'next': target}), 303)
        if request.state.user and not config.web_origin:
            return RedirectResponse(target, 303)
        store.delete_session(request.cookies.get(config.cookie_name))
        token, service = store.new_pending(config.origin, target, challenge if config.web_origin else None)
        response = RedirectResponse(config.cas_url + "login?" + urlencode({"service": service}), 303)
        set_cookie(response, token, 600)
        return response

    @app.get("/auth/callback")
    async def callback(request: Request, state: str = "", ticket: str = ""):
        pending = store.consume_pending(request.cookies.get(config.cookie_name), state)
        if not pending:
            raise HTTPException(400, "Sesi login tidak valid atau kedaluwarsa. Buka /auth/login lagi.")
        try:
            identity = await verify_ticket(config, ticket, pending["service"])
        except InvalidTicket:
            raise HTTPException(401, "Tiket SSO ditolak. Mulai login ulang di /auth/login.")
        except SSOUnavailable:
            raise HTTPException(502, "SSO UI tidak dapat diverifikasi. Coba /auth/login lagi nanti.")
        if config.web_origin:
            if not pending['challenge']:
                raise HTTPException(400, 'Mulai ulang login dari halaman PaChill.')
            code = store.create_web_code(identity, pending['challenge'], pending['next_path'])
            response = RedirectResponse(config.web_origin + '/login.html#' + urlencode({'sso_code': code}), 303)
            response.delete_cookie(config.cookie_name, path='/', secure=True, httponly=True, samesite='lax')
            return response
        token = store.login(identity, config.session_seconds)
        response = RedirectResponse(safe_next(pending["next_path"]), 303)
        set_cookie(response, token, config.session_seconds)
        return response

    @app.post('/api/auth/exchange')
    def exchange(payload: WebLoginExchange, request: Request):
        if not config.web_origin or request.headers.get('Origin') != config.web_origin:
            raise HTTPException(403, 'Origin login tidak valid.')
        result = store.exchange_web_code(payload.code, payload.verifier, config.session_seconds)
        if not result:
            raise HTTPException(401, 'Sesi login tidak valid atau kedaluwarsa.')
        token, next_path = result
        return {'token': token, 'next': safe_next(next_path)}

    @app.get("/api/auth/me")
    def me(request: Request, user=Depends(current_user)):
        return {
            "data": user,
            "csrf_token": request.state.session["csrf"],
            "admin_claim_enabled": store.can_claim_admin(),
        }

    @app.post("/api/auth/logout")
    def logout(request: Request, user=Depends(current_user)):
        store.delete_session(request.state.token)
        response = JSONResponse({"logout_url": config.cas_url + "logout?" + urlencode({"url": (config.web_origin or config.origin) + "/"})})
        response.delete_cookie(config.cookie_name, path="/", secure=config.secure_cookie, httponly=True, samesite="lax")
        return response

    @app.post("/api/auth/admin/claim")
    def claim_admin(payload: AdminClaim, request: Request, user=Depends(current_user)):
        result = store.claim_admin(user["username"], payload.code)
        if result != 200:
            messages = {403: "Kode admin salah atau kedaluwarsa.",
                        409: "Admin sudah ditetapkan; kode tidak dapat dipakai lagi.",
                        429: "Terlalu banyak percobaan. Tunggu 15 menit."}
            raise HTTPException(result, messages[result])
        raw = store.rotate_session(request.cookies.get(config.cookie_name), config.session_seconds)
        response = JSONResponse({"data": store.profile(user["username"])})
        set_cookie(response, raw, config.session_seconds)
        return response

    @app.get("/api/admin/asdos")
    def list_asdos(user=Depends(admin_user)):
        return {"data": store.list_asdos()}

    @app.put("/api/admin/asdos/{username}")
    def assign_asdos(username: str, payload: AsdosAssignment, user=Depends(admin_user)):
        import re
        username = username.strip().lower()
        if not re.fullmatch(r"[a-z0-9._-]{1,100}", username):
            raise HTTPException(422, "Username SSO tidak valid.")
        courses = [course.strip() for course in payload.course_ids]
        if any(not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", course) for course in courses):
            raise HTTPException(422, "Gunakan ID mata kuliah berupa huruf, angka, underscore, atau tanda minus.")
        store.set_asdos(username, courses)
        return {"username": username, "course_ids": sorted(set(courses)), "role_source": "admin_assignment"}

    @app.delete("/api/admin/asdos/{username}")
    def revoke_asdos(username: str, user=Depends(admin_user)):
        store.set_asdos(username.strip().lower(), [])
        return {"status": "ok"}

    @app.get("/api/courses/{course_id}/manage-access")
    def course_management_access(course_id: str, user=Depends(current_user)):
        if user["role"] != "admin" and not (user["role"] == "asdos" and course_id in user["course_ids"]):
            raise HTTPException(403, "Kamu tidak ditugaskan untuk mengelola mata kuliah ini.")
        return {"allowed": True, "course_id": course_id}

    app.include_router(create_academic_router(academic, current_user, admin_user))
    app.include_router(create_resources_router(academic, current_user, files_dir=config.effective_resources_dir))
    @app.get("/", include_in_schema=False)
    def landing():
        return FileResponse(pages["index.html"])

    @app.get("/role.html", include_in_schema=False)
    def role_page():
        # Roles are granted by the backend after SSO, not selected before login.
        return RedirectResponse("/login.html", 303)

    def serve_file(path):
        def page():
            return FileResponse(path)
        return page

    for name, file_path in pages.items():
        app.add_api_route("/" + name, serve_file(file_path), methods=["GET", "HEAD"], include_in_schema=False)
    return app


app = create_app()
