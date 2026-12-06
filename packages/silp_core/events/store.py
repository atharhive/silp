"""Append-only event store: one transaction per event covers the log, projections, checkpoints."""

import asyncio
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from silp_core.clock import Clock, SystemClock
from silp_core.events import projections
from silp_core.events.types import NewEvent, StoredEvent
from silp_db.models import Checkpoint, Event

DEFAULT_CHECKPOINT_EVERY = 50


def _to_stored(row: Event) -> StoredEvent:
    return StoredEvent(
        seq=row.seq,
        id=row.id,
        type=row.type,
        actor=row.actor,
        trace_id=row.trace_id,
        payload=row.payload_json,
        job_id=row.job_id,
        task_id=row.task_id,
        ts_sim=row.ts_sim,
        ts_wall=row.ts_wall,
    )


class EventStore:
    """Writes events and keeps projections consistent with them (FR-05, FR-07).

    Appends are serialised by a lock (single-writer pattern, ADR 0002); across processes
    SQLite's own write lock plus a busy timeout does the same job.
    """

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        clock: Clock,
        wall: Clock | None = None,
        checkpoint_every: int = DEFAULT_CHECKPOINT_EVERY,
    ) -> None:
        if checkpoint_every < 1:
            raise ValueError("checkpoint_every must be at least 1")
        self._sessions = sessions
        self._clock = clock
        self._wall = wall or SystemClock()
        self._checkpoint_every = checkpoint_every
        self._lock = asyncio.Lock()

    async def append(self, new: NewEvent) -> StoredEvent:
        """Persist `new`, apply its projection and checkpoint if due, all in one transaction."""
        async with self._lock, self._sessions() as session, session.begin():
            row = Event(
                job_id=new.job_id,
                task_id=new.task_id,
                type=new.type,
                actor=new.actor,
                payload_json=new.payload,
                trace_id=new.trace_id,
                ts_sim=self._clock.now(),
                ts_wall=self._wall.now(),
            )
            session.add(row)
            await session.flush()  # assigns seq
            stored = _to_stored(row)
            await projections.apply(session, stored)
            if stored.job_id is not None:
                await self._maybe_checkpoint(session, stored.job_id, stored.seq)
            return stored

    async def read(
        self, *, job_id: str | None = None, after_seq: int = 0, limit: int | None = None
    ) -> list[StoredEvent]:
        """Events in `seq` order, optionally for one job and after a given seq."""
        query = select(Event).where(Event.seq > after_seq).order_by(Event.seq)
        if job_id is not None:
            query = query.where(Event.job_id == job_id)
        if limit is not None:
            query = query.limit(limit)
        async with self._sessions() as session:
            return [_to_stored(r) for r in (await session.scalars(query)).all()]

    async def recent(
        self,
        *,
        before_seq: int | None = None,
        limit: int = 100,
        type: str | None = None,
        actor: str | None = None,
        job_id: str | None = None,
    ) -> list[StoredEvent]:
        """Events newest first, optionally older than `before_seq` and filtered."""
        query = select(Event).order_by(Event.seq.desc()).limit(limit)
        if before_seq is not None:
            query = query.where(Event.seq < before_seq)
        if type is not None:
            query = query.where(Event.type == type)
        if actor is not None:
            query = query.where(Event.actor == actor)
        if job_id is not None:
            query = query.where(Event.job_id == job_id)
        async with self._sessions() as session:
            return [_to_stored(r) for r in (await session.scalars(query)).all()]

    async def rebuild_job(self, job_id: str) -> int:
        """Rebuild the job's projections from its latest checkpoint plus later events.

        Returns the number of events replayed.
        """
        async with self._lock, self._sessions() as session, session.begin():
            latest = await session.scalar(
                select(Checkpoint)
                .where(Checkpoint.job_id == job_id)
                .order_by(Checkpoint.last_event_seq.desc())
                .limit(1)
            )
            await projections.wipe_job(session, job_id)
            after_seq = 0
            if latest is not None:
                await projections.restore_job(session, latest.state_json)
                after_seq = latest.last_event_seq
            rows = (
                await session.scalars(
                    select(Event)
                    .where(Event.job_id == job_id, Event.seq > after_seq)
                    .order_by(Event.seq)
                )
            ).all()
            events: Sequence[StoredEvent] = [_to_stored(r) for r in rows]
            for event in events:
                await projections.apply(session, event)
            return len(events)

    async def _maybe_checkpoint(self, session: AsyncSession, job_id: str, seq: int) -> None:
        last = await session.scalar(
            select(func.max(Checkpoint.last_event_seq)).where(Checkpoint.job_id == job_id)
        )
        since = await session.scalar(
            select(func.count())
            .select_from(Event)
            .where(Event.job_id == job_id, Event.seq > (last or 0))
        )
        if (since or 0) >= self._checkpoint_every:
            state = await projections.snapshot_job(session, job_id)
            session.add(Checkpoint(job_id=job_id, last_event_seq=seq, state_json=state))
