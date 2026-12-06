"""Event store: ordering, projections, immutability, checkpoints, rebuild (PRD M2)."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import DatabaseError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from silp_core.clock import SimClock
from silp_core.errors import ProjectionError
from silp_core.events import EventStore, NewEvent, projections
from silp_db.engine import create_all, create_engine, session_factory
from silp_db.models import Checkpoint, Job, Project, Task, User

START = datetime(2026, 12, 6, 9, 0, tzinfo=UTC)
JOB = "01JOB00000000000000000000A"
T1, T2 = "01TASK0000000000000000001", "01TASK0000000000000000002"


class StepClock(SimClock):
    """Advances one simulated minute per reading so every event has a distinct ts_sim."""

    def __init__(self) -> None:
        super().__init__(START, wall=lambda: 0.0)
        self._t = START

    def now(self) -> datetime:
        self._t += timedelta(minutes=1)
        return self._t


@pytest.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    eng = create_engine(f"sqlite+aiosqlite:///{tmp_path / 'events.sqlite'}")
    await create_all(eng)
    sessions = session_factory(eng)
    async with sessions() as s, s.begin():
        s.add(
            Project(
                id="01PROJ", name="Block A", location="Pune", created_at=START, updated_at=START
            )
        )
        s.add(
            User(id="01USER", name="Ravi", role="site_engineer", created_at=START, updated_at=START)
        )
    yield eng
    await eng.dispose()


@pytest.fixture
def sessions(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return session_factory(engine)


def make_store(sessions: async_sessionmaker[AsyncSession], every: int = 50) -> EventStore:
    return EventStore(sessions, StepClock(), checkpoint_every=every)


def ev(type_: str, payload: dict[str, Any], **kw: Any) -> NewEvent:
    return NewEvent(type=type_, actor="test", trace_id="01TRACE", payload=payload, **kw)


async def run_job(store: EventStore) -> None:
    """A small realistic job history: create, plan two tasks, run both."""
    await store.append(
        ev(
            "job_created",
            {"project_id": "01PROJ", "requester_id": "01USER", "channel": "web", "text": "steel"},
            job_id=JOB,
        )
    )
    tasks = [
        {"id": T1, "type": "extract_bom", "skill": "bom_extractor"},
        {"id": T2, "type": "discover_vendors", "skill": "vendor_discovery", "deps": [T1]},
    ]
    await store.append(ev("plan_created", {"tasks": tasks}, job_id=JOB))
    await store.append(ev("job_status_changed", {"status": "running"}, job_id=JOB))
    await store.append(
        ev("task_status_changed", {"task_id": T1, "status": "running", "attempts": 1}, job_id=JOB)
    )
    await store.append(
        ev(
            "task_status_changed",
            {"task_id": T1, "status": "done", "output_envelope": {"status": "ok"}},
            job_id=JOB,
            task_id=T1,
        )
    )
    await store.append(
        ev(
            "task_status_changed",
            {"task_id": T2, "status": "waiting", "wake_at": "2026-12-10T09:00:00+00:00"},
            job_id=JOB,
        )
    )


async def projection_state(sessions: async_sessionmaker[AsyncSession]) -> dict[str, Any]:
    async with sessions() as s:
        return await projections.snapshot_job(s, JOB)


async def test_seq_increases_and_timestamps_are_recorded(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    store = make_store(sessions)
    a = await store.append(ev("note", {}))
    b = await store.append(ev("note", {}))
    assert b.seq == a.seq + 1
    assert b.ts_sim > a.ts_sim
    assert b.ts_wall.tzinfo is not None


async def test_projections_follow_events(sessions: async_sessionmaker[AsyncSession]) -> None:
    await run_job(make_store(sessions))
    async with sessions() as s:
        job = await s.get(Job, JOB)
        t1, t2 = await s.get(Task, T1), await s.get(Task, T2)
    assert job is not None and (job.status, job.plan_version) == ("running", 1)
    assert t1 is not None and (t1.status, t1.attempts) == ("done", 1)
    assert t1.output_envelope_json == {"status": "ok"}
    assert t2 is not None and t2.deps_json == [T1]
    assert t2.wake_at == datetime(2026, 12, 10, 9, 0, tzinfo=UTC)


async def test_read_filters_by_job_and_after_seq(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    store = make_store(sessions)
    await store.append(ev("note", {}))
    await run_job(store)
    mine = await store.read(job_id=JOB)
    assert [e.type for e in mine][:2] == ["job_created", "plan_created"]
    assert len(await store.read(after_seq=mine[0].seq - 1)) == len(mine)  # note precedes the job
    assert len(await store.read(after_seq=mine[0].seq)) == len(mine) - 1  # after_seq is exclusive
    assert len(await store.read(job_id=JOB, limit=2)) == 2


async def test_events_cannot_be_updated_or_deleted(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    store = make_store(sessions)
    stored = await store.append(ev("note", {"a": 1}))
    from silp_db.models import Event

    async with sessions() as s:
        with pytest.raises(DatabaseError, match="append-only"):
            await s.execute(update(Event).where(Event.seq == stored.seq).values(actor="evil"))
    async with sessions() as s:
        with pytest.raises(DatabaseError, match="append-only"):
            await s.execute(delete(Event).where(Event.seq == stored.seq))


async def test_bad_projection_rolls_back_the_event(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    store = make_store(sessions)
    with pytest.raises(ProjectionError):
        await store.append(ev("job_status_changed", {"status": "x"}, job_id="01MISSING"))
    assert await store.read() == []  # event and projection commit together or not at all


async def test_concurrent_appends_get_unique_contiguous_seqs(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    store = make_store(sessions)
    results = await asyncio.gather(*[store.append(ev("note", {"i": i})) for i in range(25)])
    seqs = sorted(r.seq for r in results)
    assert seqs == list(range(seqs[0], seqs[0] + 25))


async def test_checkpoint_written_every_n_events(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    await run_job(make_store(sessions, every=3))  # 6 events for the job
    async with sessions() as s:
        count = await s.scalar(select(func.count()).select_from(Checkpoint))
    assert count == 2


async def test_rebuild_from_events_equals_live_projection(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    store = make_store(sessions)  # no checkpoint at default 50
    await run_job(store)
    live = await projection_state(sessions)
    async with sessions() as s, s.begin():  # corrupt the projection
        await s.execute(text("UPDATE tasks SET status='failed', attempts=9"))
        await s.execute(delete(Task).where(Task.id == T2))
    assert await projection_state(sessions) != live
    assert await store.rebuild_job(JOB) == 6
    assert await projection_state(sessions) == live


async def test_rebuild_from_checkpoint_replays_only_later_events(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    store = make_store(sessions, every=4)  # checkpoint after the 4th job event
    await run_job(store)
    live = await projection_state(sessions)
    async with sessions() as s, s.begin():
        await s.execute(text("UPDATE tasks SET status='failed'"))
    applied: list[int] = []
    real_apply = projections.apply

    async def spy(session: AsyncSession, event: Any) -> None:
        applied.append(event.seq)
        await real_apply(session, event)

    monkeypatch.setattr(projections, "apply", spy)
    replayed = await store.rebuild_job(JOB)
    assert replayed == 2  # events 5 and 6 only
    assert len(applied) == 2
    assert await projection_state(sessions) == live
