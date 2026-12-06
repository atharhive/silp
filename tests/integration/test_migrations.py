"""The Alembic migrations must build a schema identical to the SQLAlchemy models."""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

ROOT = Path(__file__).resolve().parents[2]


def test_migrations_apply_and_match_models(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SILP_DB_URL", f"sqlite+aiosqlite:///{tmp_path / 'm.sqlite'}")
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "packages/silp_db/migrations"))
    command.upgrade(cfg, "head")
    command.check(cfg)  # raises if the models differ from the migrated schema


def test_migrations_downgrade_to_base_and_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SILP_DB_URL", f"sqlite+aiosqlite:///{tmp_path / 'd.sqlite'}")
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "packages/silp_db/migrations"))
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    command.check(cfg)
