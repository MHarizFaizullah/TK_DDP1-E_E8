from dataclasses import dataclass
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class Config:
    origin: str = "http://127.0.0.1:8000"
    database: Path = BASE_DIR / "data" / "auth.sqlite3"
    database_url: str = ""
    web_origin: str = ""
    resources_dir: Path | None = None
    frontend: Path = BASE_DIR.parent
    cookie_name: str = "academic_hub_session"
    session_seconds: int = 8 * 60 * 60
    cas_url: str = "https://sso.ui.ac.id/cas2/"
    admin_sso_username: str = ""

    def __post_init__(self):
        if self.admin_sso_username and not re.fullmatch(r"[a-z0-9._-]{1,100}", self.admin_sso_username):
            raise ValueError("ADMIN_SSO_USERNAME harus berupa username SSO UI yang valid.")
        parts = urlsplit(self.origin)
        if (not parts.hostname or parts.username or parts.password or parts.path
                or parts.query or parts.fragment
                or not (parts.scheme == "https" or (
                    parts.scheme == "http" and parts.hostname in {"127.0.0.1", "localhost"}
                ))):
            raise ValueError("APP_ORIGIN harus origin HTTPS; HTTP hanya untuk localhost/127.0.0.1.")
        if self.web_origin:
            web = urlsplit(self.web_origin)
            if (web.scheme != "https" or not web.hostname or web.username or web.password
                    or web.path or web.query or web.fragment or self.web_origin == self.origin
                    or parts.scheme != "https"):
                raise ValueError("WEB_ORIGIN harus origin HTTPS frontend yang berbeda dari APP_ORIGIN.")
            if not self.admin_sso_username:
                raise ValueError("Tetapkan ADMIN_SSO_USERNAME untuk deployment dengan WEB_ORIGIN.")
        if self.database_url and urlsplit(self.database_url).scheme not in {"postgresql", "postgres"}:
            raise ValueError("DATABASE_URL harus URL koneksi PostgreSQL.")

    @property
    def secure_cookie(self):
        return urlsplit(self.origin).scheme == "https"

    @property
    def effective_resources_dir(self) -> Path:
        return self.resources_dir if self.resources_dir is not None else self.database.parent / "resources"


def load_config():
    resources = os.getenv("RESOURCES_DIR", "").strip()
    return Config(
        origin=os.getenv("APP_ORIGIN", "http://127.0.0.1:8000").rstrip("/"),
        database=Path(os.getenv("AUTH_DATABASE", str(BASE_DIR / "data" / "auth.sqlite3"))),
        database_url=os.getenv("DATABASE_URL", "").strip(),
        web_origin=os.getenv("WEB_ORIGIN", "").strip().rstrip("/"),
        resources_dir=Path(resources) if resources else None,
        admin_sso_username=os.getenv("ADMIN_SSO_USERNAME", "").strip().lower(),
    )
