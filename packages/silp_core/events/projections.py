"""Projections: event handlers that keep the jobs and tasks tables in step with the log.

Handlers use only the event (including its simulated timestamp), never the live clock,
so replaying the same events always yields the same rows.
"""

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from sqlalchemy import delete, inspect, select
from sqlalchemy.ext.asyncio import AsyncSession

from silp_core.errors import ClaimConflict, LeaseLost, ProjectionError
from silp_core.events.types import StoredEvent
from silp_db.models import Approval, Base, Job, Task, UTCDateTime

Handler = Callable[[AsyncSession, StoredEvent], Awaitable[None]]

# Tables rebuilt from events for one job, in dependency order for snapshots (parents first).
# Deletion goes in reverse. Later milestones add handoffs and artifacts here.
JOB_TABLES: tuple[type[Base], ...] = (Job, Task, Approval)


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


def _add_tasks(session: AsyncSession, job: Job, tasks: list[dict[str, Any]], at: datetime) -> None:
    for t in tasks:
        session.add(
            Task(
                id=t["id"],
                job_id=job.id,
                type=t["type"],
                skill=t["skill"],
                description=t.get("description", ""),
                status=t.get("status", "pending"),
                deps_json=t.get("deps", []),
                input_json=t.get("input", {}),
                attempts=0,
                created_at=at,
                updated_at=at,
            )
        )


async def _plan_created(session: AsyncSession, event: StoredEvent) -> None:
    job = await session.get(Job, _job_id(event))
    if job is None:
        raise ProjectionError(f"job {event.job_id} not found (seq {event.seq})")
    job.plan_version += 1
    job.updated_at = event.ts_sim
    _add_tasks(session, job, event.payload["tasks"], event.ts_sim)


# Tasks a revised plan may drop. Running and finished tasks are left alone.
SUPERSEDABLE = ("pending", "waiting", "awaiting_approval", "needs_human", "failed")


async def _plan_revised(session: AsyncSession, event: StoredEvent) -> None:
    """Cancel superseded tasks and add the revised ones (FR-09)."""
    job = await session.get(Job, _job_id(event))
    if job is None:
        raise ProjectionError(f"job {event.job_id} not found (seq {event.seq})")
    for task_id in event.payload.get("cancel", []):
        task = await session.get(Task, task_id)
        if task is not None and task.status in SUPERSEDABLE:
            task.status = "cancelled"
            task.updated_at = event.ts_sim
            _clear_lease(task)
    job.plan_version += 1
    job.updated_at = event.ts_sim
    _add_tasks(session, job, event.payload.get("tasks", []), event.ts_sim)


async def _get_task(session: AsyncSession, task_id: str, event: StoredEvent) -> Task:
    task = await session.get(Task, task_id)
    if task is None:
        raise ProjectionError(f"task {task_id} not found (seq {event.seq})")
    return task


def _clear_lease(task: Task) -> None:
    task.lease_owner = None
    task.lease_expires_at = None


async def _task_status_changed(session: AsyncSession, event: StoredEvent) -> None:
    p = event.payload
    task = await _get_task(session, p["task_id"], event)
    owner = p.get("owner")
    if owner is not None and task.lease_owner != owner:
        raise LeaseLost(f"task {task.id} is leased to {task.lease_owner}, not {owner}")
    task.status = p["status"]
    task.updated_at = event.ts_sim
    if p["status"] != "running":
        _clear_lease(task)
    if "attempts" in p:
        task.attempts = p["attempts"]
    if "output_envelope" in p:
        task.output_envelope_json = p["output_envelope"]
    if "idempotency_key" in p:
        task.idempotency_key = p["idempotency_key"]
    if "wake_at" in p:
        task.wake_at = datetime.fromisoformat(p["wake_at"]) if p["wake_at"] else None


async def _task_leased(session: AsyncSession, event: StoredEvent) -> None:
    """Claim a task. Doubles as compare-and-swap: only a pending, due task can be leased."""
    p = event.payload
    task = await _get_task(session, p["task_id"], event)
    job = await session.get(Job, task.job_id)
    if job is None or job.status != "running":
        raise ClaimConflict(f"job of task {task.id} is not running")
    if task.status != "pending" or (task.wake_at is not None and task.wake_at > event.ts_sim):
        raise ClaimConflict(f"task {task.id} is not claimable (status {task.status})")
    task.status = "running"
    task.attempts += 1
    task.lease_owner = p["owner"]
    task.lease_expires_at = datetime.fromisoformat(p["lease_expires_at"])
    task.wake_at = None
    task.updated_at = event.ts_sim


async def _task_lease_expired(session: AsyncSession, event: StoredEvent) -> None:
    """Return a crashed task to pending, but only if its lease has really run out."""
    task = await _get_task(session, event.payload["task_id"], event)
    expired = task.lease_expires_at is not None and task.lease_expires_at <= event.ts_sim
    if task.status != "running" or not expired:
        raise ClaimConflict(f"task {task.id} has no expired lease")
    task.status = "pending"
    _clear_lease(task)
    task.updated_at = event.ts_sim


async def _approval_requested(session: AsyncSession, event: StoredEvent) -> None:
    p = event.payload
    session.add(
        Approval(
            id=p["approval_id"],
            job_id=_job_id(event),
            task_id=p["task_id"],
            step_index=p["step_index"],
            amount_limited=p["amount_limited"],
            action=p["action"],
            amount_inr=p.get("amount_inr"),
            required_role=p["required_role"],
            status="pending",
            created_at=event.ts_sim,
            updated_at=event.ts_sim,
        )
    )


async def _approval_decided(session: AsyncSession, event: StoredEvent) -> None:
    p = event.payload
    approval = await session.get(Approval, p["approval_id"])
    if approval is None or approval.status != "pending":
        raise ProjectionError(f"approval {p['approval_id']} is not pending (seq {event.seq})")
    approval.status = p["decision"]
    approval.decided_by = p["decided_by"]
    approval.decided_at = event.ts_sim
    approval.channel = p.get("channel")
    approval.reason = p.get("reason")
    approval.updated_at = event.ts_sim


async def _approval_escalated(session: AsyncSession, event: StoredEvent) -> None:
    approval = await session.get(Approval, event.payload["approval_id"])
    if approval is None or approval.status != "pending":
        raise ProjectionError(f"approval {event.payload['approval_id']} is not pending")
    approval.required_role = event.payload["required_role"]
    approval.updated_at = event.ts_sim


HANDLERS: dict[str, Handler] = {
    "job_created": _job_created,
    "job_status_changed": _job_status_changed,
    "plan_created": _plan_created,
    "plan_revised": _plan_revised,
    "task_status_changed": _task_status_changed,
    "task_leased": _task_leased,
    "task_lease_expired": _task_lease_expired,
    "approval_requested": _approval_requested,
    "approval_decided": _approval_decided,
    "approval_escalated": _approval_escalated,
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
