"""Admin commands: `python -m silp_services migrate | create-admin NAME`."""

import argparse
import asyncio
import os
from pathlib import Path

from alembic import command
from alembic.config import Config

from silp_services.runtime import Settings, build_runtime


def migrate() -> None:
    """Bring the database to the latest schema."""
    settings = Settings.from_env()
    os.environ["SILP_DB_URL"] = settings.db_url  # alembic's env.py reads it from here
    Path("var").mkdir(exist_ok=True)
    command.upgrade(Config("alembic.ini"), "head")
    print("database is up to date")


async def create_admin(name: str) -> None:
    """Create an admin user and print its API key. The key is shown only now."""
    rt = build_runtime(Settings.from_env())
    try:
        key_id, secret = await rt.app.auth.create_api_key(name, "admin")
    finally:
        await rt.aclose()
    print(f"admin key {key_id} created. Save it now, it cannot be shown again:\n{secret}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="silp_services")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate", help="apply database migrations")
    admin = sub.add_parser("create-admin", help="create an admin and print its API key")
    admin.add_argument("name")
    args = parser.parse_args()
    if args.cmd == "migrate":
        migrate()
    else:
        asyncio.run(create_admin(args.name))


if __name__ == "__main__":
    main()
