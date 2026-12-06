"""Shared fixtures: a throwaway SQLite database seeded with one project and one user."""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from silp_db.engine import create_all, create_engine, session_factory
from silp_db.models import Project, User
from support import START


@pytest.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    eng = create_engine(f"sqlite+aiosqlite:///{tmp_path / 'events.sqlite'}")
    await create_all(eng)
    sessions = session_factory(eng)
    async with sessions() as s, s.begin():
        stamps = {"created_at": START, "updated_at": START}
        s.add(Project(id="01PROJ", name="Block A", location="Pune", **stamps))
        s.add(User(id="01USER", name="Ravi", role="site_engineer", **stamps))
    yield eng
    await eng.dispose()


@pytest.fixture
def sessions(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return session_factory(engine)
