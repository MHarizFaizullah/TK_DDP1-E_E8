"""Run locally: python manage_auth.py create-admin-code. Never a public API."""
import argparse
from auth_store import Store
from settings import load_config


def main():
    parser = argparse.ArgumentParser(description="Pengaturan admin pertama Academic Hub")
    parser.add_argument("command", choices=["create-admin-code"])
    args = parser.parse_args()
    config = load_config()
    store = Store(config.database, config.admin_sso_username, config.database_url)
    store.init()
    try:
        code = store.create_admin_code()
    except ValueError as exc:
        parser.exit(1, str(exc) + "\n")
    print("Kode admin pertama (rahasia, sekali pakai, berlaku 24 jam):")
    print(code)
    print("Login SSO, lalu masukkan kode di formulir Aktifkan admin pertama.")


if __name__ == "__main__":
    main()
