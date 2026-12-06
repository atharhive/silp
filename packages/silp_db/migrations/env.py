"""Alembic environment: runs migrations against SILP_DB_URL using the async engine."""

import asyncio
import os

from alembic import context
from sqlalchemy.engine import Connection

from silp_db.engine import create_engine
from silp_db.models import Base

DEFAULT_URL = "sqlite+aiosqlite:///var/silp.sqlite"
URL = os.environ.get("SILP_DB_URL", DEFAULT_URL)
target_metadata = Base.metadata


def _run(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


async def _run_online() -> None:
    engine = create_engine(URL)
    async with engine.connect() as conn:
        await conn.run_sync(_run)
    await engine.dispose()


if context.is_offline_mode():
    context.configure(url=URL, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(_run_online())
