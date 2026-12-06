"""Shared test helpers: a stepping clock, event builders and ids."""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from silp_core.clock import SimClock
from silp_core.events import EventStore, NewEvent

START = datetime(2026, 12, 6, 9, 0, tzinfo=UTC)
JOB = "01JOB00000000000000000000A"
T1, T2 = "01TASK0000000000000000001", "01TASK0000000000000000002"


class StepClock(SimClock):
    """Advances one simulated minute per reading so every event has a distinct ts_sim."""

    def __init__(self, step: timedelta = timedelta(minutes=1)) -> None:
        super().__init__(START, wall=lambda: 0.0)
        self._t = START
        self._step = step

    def now(self) -> datetime:
        self._t += self._step
        return self._t

    def advance(self, delta: timedelta) -> None:
        """Move time forward without reading it (for lease-expiry tests)."""
        self._t += delta


def make_store(
    sessions: async_sessionmaker[AsyncSession],
    every: int = 50,
    clock: StepClock | None = None,
) -> EventStore:
    return EventStore(sessions, clock or StepClock(), checkpoint_every=every)


def ev(type_: str, payload: dict[str, Any], **kw: Any) -> NewEvent:
    return NewEvent(type=type_, actor="test", trace_id="01TRACE", payload=payload, **kw)


async def create_job(
    store: EventStore, tasks: list[dict[str, Any]], status: str = "running"
) -> None:
    """Create JOB with the given planned tasks and move it to `status`."""
    await store.append(
        ev(
            "job_created",
            {"project_id": "01PROJ", "requester_id": "01USER", "channel": "web", "text": "steel"},
            job_id=JOB,
        )
    )
    await store.append(ev("plan_created", {"tasks": tasks}, job_id=JOB))
    await store.append(ev("job_status_changed", {"status": status}, job_id=JOB))


SNAPSHOTS = Path(__file__).parent / "snapshots"


def assert_snapshot(name: str, text: str) -> None:
    """Compare `text` with tests/snapshots/<name>. UPDATE_SNAPSHOTS=1 rewrites the file."""
    path = SNAPSHOTS / name
    if os.environ.get("UPDATE_SNAPSHOTS"):
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    assert path.exists(), f"missing snapshot {name}; run with UPDATE_SNAPSHOTS=1"
    assert text == path.read_text(encoding="utf-8"), (
        f"{name} changed; review, then UPDATE_SNAPSHOTS=1"
    )
