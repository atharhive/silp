"""Projections: event handlers that keep the jobs and tasks tables in step with the log.

Handlers use only the event (including its simulated timestamp), never the live clock,
so replaying the same events always yields the same rows.
"""

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from sqlalchemy import delete, inspect, select
from sqlalchemy.ext.asyncio import AsyncSession

from silp_core.errors import ProjectionError
from silp_core.events.types import StoredEvent
from silp_db.models import Base, Job, Task, UTCDateTime

Handler = Callable[[AsyncSession, StoredEvent], Awaitable[None]]

# Tables rebuilt from events for one job, in dependency order for snapshots (parents first).
# Deletion goes in reverse. Later milestones add approvals, handoffs and artifacts here.
JOB_TABLES: tuple[type[Base], ...] = (Job, Task)


def _job_id(event: StoredEvent) -> str:
    if event.job_id is None:
        raise ProjectionError(f"event {event.type} (seq {event.seq}) needs a job_id")
    return event.job_id


async def _job_created(session: AsyncSession, event: StoredEvent) -> None:
    p = event.payload
    session.add(
        Job(
            id=_job_id(event),
            project_id=p["project_id"],
            requester_id=p["requester_id"],
            channel=p["channel"],
            text=p["text"],
            status="created",
            plan_version=0,
            created_at=event.ts_sim,
            updated_at=event.ts_sim,
        )
    )


async def _job_status_changed(session: AsyncSession, event: StoredEvent) -> None:
    job = await session.get(Job, _job_id(event))
    if job is None:
        raise ProjectionError(f"job {event.job_id} not found (seq {event.seq})")
    job.status = event.payload["status"]
    job.updated_at = event.ts_sim


async def _plan_created(session: AsyncSession, event: StoredEvent) -> None:
    job = await session.get(Job, _job_id(event))
    if job is None:
        raise ProjectionError(f"job {event.job_id} not found (seq {event.seq})")
    job.plan_version += 1
    job.updated_at = event.ts_sim
    for t in event.payload["tasks"]:
        session.add(
            Task(
                id=t["id"],
                job_id=job.id,
                type=t["type"],
                skill=t["skill"],
                status="pending",
                deps_json=t.get("deps", []),
                input_json=t.get("input", {}),
                attempts=0,
                created_at=event.ts_sim,
                updated_at=event.ts_sim,
            )
        )


async def _task_status_changed(session: AsyncSession, event: StoredEvent) -> None:
    p = event.payload
    task = await session.get(Task, p["task_id"])
    if task is None:
        raise ProjectionError(f"task {p['task_id']} not found (seq {event.seq})")
    task.status = p["status"]
    task.updated_at = event.ts_sim
    if "attempts" in p:
        task.attempts = p["attempts"]
    if "output_envelope" in p:
        task.output_envelope_json = p["output_envelope"]
    if "idempotency_key" in p:
        task.idempotency_key = p["idempotency_key"]
    if "wake_at" in p:
        task.wake_at = datetime.fromisoformat(p["wake_at"]) if p["wake_at"] else None


HANDLERS: dict[str, Handler] = {
    "job_created": _job_created,
    "job_status_changed": _job_status_changed,
    "plan_created": _plan_created,
    "task_status_changed": _task_status_changed,
}


async def apply(session: AsyncSession, event: StoredEvent) -> None:
    """Apply one event to the projections. Event types with no handler are log-only."""
    handler = HANDLERS.get(event.type)
    if handler is not None:
        await handler(session, event)


def _row_to_dict(row: Base) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for attr in inspect(row).mapper.column_attrs:
        value = getattr(row, attr.key)
        out[attr.key] = value.isoformat() if isinstance(value, datetime) else value
    return out


def _dict_to_row(model: type[Base], data: dict[str, Any]) -> Base:
    values: dict[str, Any] = {}
    for column in model.__table__.columns:
        value = data[column.key]
        if isinstance(column.type, UTCDateTime) and value is not None:
            value = datetime.fromisoformat(value)
        values[column.key] = value
    return model(**values)


async def snapshot_job(session: AsyncSession, job_id: str) -> dict[str, Any]:
    """Serialise the job's projection rows (for checkpoints)."""
    state: dict[str, Any] = {}
    for model in JOB_TABLES:
        key_col = model.__table__.c["id" if model is Job else "job_id"]
        rows = (await session.scalars(select(model).where(key_col == job_id))).all()
        state[model.__tablename__] = [_row_to_dict(r) for r in rows]
    return state


async def wipe_job(session: AsyncSession, job_id: str) -> None:
    """Delete the job's projection rows so they can be rebuilt."""
    for model in reversed(JOB_TABLES):
        key_col = model.__table__.c["id" if model is Job else "job_id"]
        await session.execute(delete(model).where(key_col == job_id))


async def restore_job(session: AsyncSession, state: dict[str, Any]) -> None:
    """Re-insert rows from a checkpoint snapshot (parents before children)."""
    for model in JOB_TABLES:
        for row in state.get(model.__tablename__, []):
            session.add(_dict_to_row(model, row))
    await session.flush()
