"""Task leases and approvals as projections: claim races, expiry, lost leases (FR-06, FR-20)."""

from datetime import timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from silp_core.errors import ClaimConflict, LeaseLost, ProjectionError
from silp_core.events import EventStore, NewEvent, projections
from silp_db.models import Approval, Task
from support import JOB, START, T1, T2, StepClock, create_job, ev, make_store

TASKS = [
    {"id": T1, "type": "extract_bom", "skill": "bom_extractor"},
    {"id": T2, "type": "discover_vendors", "skill": "vendor_discovery", "deps": [T1]},
]


def lease(task: str, owner: str, expires_in: timedelta = timedelta(minutes=30)) -> NewEvent:
    expires = (START + timedelta(minutes=10) + expires_in).isoformat()
    return ev(
        "task_leased", {"task_id": task, "owner": owner, "lease_expires_at": expires}, job_id=JOB
    )


async def get_task(sessions: async_sessionmaker[AsyncSession], task_id: str) -> Task:
    async with sessions() as s:
        task = await s.get(Task, task_id)
    assert task is not None
    return task


async def test_claim_marks_running_with_owner_and_attempt(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    store = make_store(sessions)
    await create_job(store, TASKS)
    await store.append(lease(T1, "w1"))
    task = await get_task(sessions, T1)
    assert (task.status, task.attempts, task.lease_owner) == ("running", 1, "w1")
    assert task.lease_expires_at is not None


async def test_second_claim_loses_the_race(sessions: async_sessionmaker[AsyncSession]) -> None:
    store = make_store(sessions)
    await create_job(store, TASKS)
    await store.append(lease(T1, "w1"))
    before = len(await store.read())
    with pytest.raises(ClaimConflict):
        await store.append(lease(T1, "w2"))
    assert len(await store.read()) == before  # the losing claim left no event behind
    assert (await get_task(sessions, T1)).lease_owner == "w1"


async def test_cannot_claim_in_a_paused_job(sessions: async_sessionmaker[AsyncSession]) -> None:
    store = make_store(sessions)
    await create_job(store, TASKS, status="paused")
    with pytest.raises(ClaimConflict, match="not running"):
        await store.append(lease(T1, "w1"))


async def test_cannot_claim_before_wake_at(sessions: async_sessionmaker[AsyncSession]) -> None:
    store = make_store(sessions)
    await create_job(store, TASKS)
    later = (START + timedelta(days=2)).isoformat()
    await store.append(
        ev(
            "task_status_changed",
            {"task_id": T1, "status": "pending", "wake_at": later},
            job_id=JOB,
        )
    )
    with pytest.raises(ClaimConflict, match="not claimable"):
        await store.append(lease(T1, "w1"))


async def test_lease_expiry_only_after_deadline(sessions: async_sessionmaker[AsyncSession]) -> None:
    clock = StepClock()
    store = make_store(sessions, clock=clock)
    await create_job(store, TASKS)  # 3 events: clock now at START+3m
    await store.append(lease(T1, "w1", expires_in=timedelta(minutes=20)))
    with pytest.raises(ClaimConflict, match="no expired lease"):
        await store.append(ev("task_lease_expired", {"task_id": T1}, job_id=JOB))
    clock.advance(timedelta(hours=1))
    await store.append(ev("task_lease_expired", {"task_id": T1}, job_id=JOB))
    task = await get_task(sessions, T1)
    assert (task.status, task.lease_owner, task.lease_expires_at) == ("pending", None, None)
    assert task.attempts == 1  # the crashed attempt still counts


async def test_finishing_without_the_lease_is_rejected(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    store = make_store(sessions)
    await create_job(store, TASKS)
    await store.append(lease(T1, "w1"))
    with pytest.raises(LeaseLost):
        await store.append(
            ev("task_status_changed", {"task_id": T1, "status": "done", "owner": "w2"}, job_id=JOB)
        )
    await store.append(
        ev("task_status_changed", {"task_id": T1, "status": "done", "owner": "w1"}, job_id=JOB)
    )
    task = await get_task(sessions, T1)
    assert (task.status, task.lease_owner) == ("done", None)


def request_approval(approval_id: str, step: int) -> NewEvent:
    return ev(
        "approval_requested",
        {
            "approval_id": approval_id,
            "task_id": T1,
            "step_index": step,
            "amount_limited": False,
            "action": "send_rfq",
            "required_role": "project_manager",
        },
        job_id=JOB,
    )


async def test_approval_request_and_single_decision(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    store = make_store(sessions)
    await create_job(store, TASKS)
    await store.append(request_approval("01APPR0000000000000000001", 0))
    decision = {
        "approval_id": "01APPR0000000000000000001",
        "decision": "approved",
        "decided_by": "01USER",
        "channel": "telegram",
        "reason": "ok",
    }
    await store.append(ev("approval_decided", decision, job_id=JOB))
    async with sessions() as s:
        row = await s.get(Approval, "01APPR0000000000000000001")
    assert row is not None
    assert (row.status, row.decided_by, row.channel) == ("approved", "01USER", "telegram")
    with pytest.raises(ProjectionError, match="not pending"):
        await store.append(ev("approval_decided", decision, job_id=JOB))


async def test_rebuild_matches_live_with_leases_and_approvals(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    store: EventStore = make_store(sessions, every=4)
    await create_job(store, TASKS)
    await store.append(lease(T1, "w1"))
    await store.append(request_approval("01APPR0000000000000000002", 0))
    await store.append(
        ev("task_status_changed", {"task_id": T1, "status": "done", "owner": "w1"}, job_id=JOB)
    )
    async with sessions() as s:
        live = await projections.snapshot_job(s, JOB)
    assert live["approvals"] and live["tasks"]
    await store.rebuild_job(JOB)
    async with sessions() as s:
        assert await projections.snapshot_job(s, JOB) == live
