"""T-DUR-03: kill -9 a real worker during an RFQ send; restart; exactly one email, job completes."""

import asyncio
import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine
from worker_main import SendRfq

from silp_adapters.mail import FileMail
from silp_core.clock import SystemClock
from silp_core.events import EventStore, NewEvent
from silp_core.executor import ApprovalService, Executor, ExecutorConfig
from silp_core.policy import Actor, PolicyEngine, load_policy
from silp_core.skills import SkillRegistry
from silp_db.engine import session_factory
from silp_db.models import Approval, Task
from support import JOB, T1

ROOT = Path(__file__).resolve().parents[2]
WORKER = Path(__file__).parent / "worker_main.py"


async def run_worker(engine: AsyncEngine, outbox: Path, worker_id: str, crash_at: str = "") -> int:
    env = {
        **os.environ,
        "PYTHONPATH": f"{ROOT / 'packages'}:{ROOT / 'tests'}",
        "DB_URL": str(engine.url),
        "OUTBOX": str(outbox),
        "WORKER_ID": worker_id,
        "CRASH_AT": crash_at,
        "LEASE_SECONDS": "2",
        "DEADLINE_SECONDS": "30",
    }
    proc = await asyncio.create_subprocess_exec(sys.executable, str(WORKER), env=env)
    return await asyncio.wait_for(proc.wait(), timeout=60)


async def approved_rfq_job(engine: AsyncEngine, outbox: Path) -> None:
    """Create a job whose RFQ task is approved and ready, using the real approval flow."""
    sessions = session_factory(engine)
    clock = SystemClock()
    store = EventStore(sessions, clock)
    await store.append(
        NewEvent(
            "job_created",
            "test",
            "01TRACE",
            {"project_id": "01PROJ", "requester_id": "01USER", "channel": "web", "text": "rfq"},
            job_id=JOB,
        )
    )
    task = {"id": T1, "type": "send_rfq", "skill": "send_rfq", "deps": [], "input": {}}
    await store.append(NewEvent("plan_created", "test", "01TRACE", {"tasks": [task]}, job_id=JOB))
    await store.append(
        NewEvent("job_status_changed", "test", "01TRACE", {"status": "running"}, job_id=JOB)
    )
    # Park the task at the approval gate with an in-process executor, then approve as a PM.
    registry = SkillRegistry()
    registry.register(SendRfq())
    policy = PolicyEngine(load_policy(ROOT / "config/policies/default.yaml"))
    executor = Executor(
        store=store,
        sessions=sessions,
        registry=registry,
        policy=policy,
        clock=clock,
        mail=FileMail(outbox),
        worker_id="setup",
        config=ExecutorConfig(),
    )
    await executor.tick()
    async with sessions() as s:
        approval = (await s.scalars(select(Approval))).one()
    await ApprovalService(store, sessions, policy, clock).decide(
        approval.id, Actor("01USER", "project_manager"), approve=True, channel="test"
    )


@pytest.mark.parametrize("crash_at", ["after_send", "before_send"])
async def test_kill9_mid_send_then_restart_sends_exactly_one_email(
    engine: AsyncEngine, tmp_path: Path, crash_at: str
) -> None:
    outbox = tmp_path / "outbox"
    await approved_rfq_job(engine, outbox)
    sessions = session_factory(engine)

    code = await run_worker(engine, outbox, "worker-a", crash_at=crash_at)
    assert code == -9  # SIGKILL, not a clean exit
    async with sessions() as s:
        task = await s.get(Task, T1)
    assert task is not None and task.status == "running"  # died holding the lease
    assert len(FileMail(outbox).sent()) == (1 if crash_at == "after_send" else 0)

    assert await run_worker(engine, outbox, "worker-b") == 0  # restart: reaps, retries, finishes

    assert len(FileMail(outbox).sent()) == 1  # exactly one email, never two
    async with sessions() as s:
        task = await s.get(Task, T1)
    assert task is not None and (task.status, task.attempts) == ("done", 2)
    store = EventStore(sessions, SystemClock())
    types = [e.type for e in await store.read(job_id=JOB)]
    assert types.count("task_lease_expired") == 1
    assert types.count("skill_started") == 2  # the crashed attempt and the retry
    assert types.count("skill_finished") == 1
    assert types[-1] == "job_status_changed"
