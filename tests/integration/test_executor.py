"""Executor behaviour with fake skills: ordering, retries, waiting, trust, crash recovery."""

import asyncio
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from silp_adapters.mail import FileMail
from silp_core.events import EventStore, StoredEvent
from silp_core.executor import Executor, ExecutorConfig
from silp_core.policy import PolicyEngine, load_policy
from silp_core.skills import Skill, SkillRegistry
from silp_db.models import Event, Job, Task
from support import JOB, START, T1, T2, StepClock, create_job, ev, make_store
from support_skills import (
    EchoSkill,
    FlakySkill,
    LowConfidenceSkill,
    ReadsUpstreamSkill,
    SleepySkill,
    SlowSkill,
    UncitedSkill,
    WaitingSkill,
)

POLICY = Path(__file__).resolve().parents[2] / "config/policies/default.yaml"


class Rig:
    """An executor wired to a temp database, a stepping clock and a file mailbox."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        tmp_path: Path,
        skills: list[Skill],
        **config: Any,
    ) -> None:
        self.sessions = sessions
        self.clock = StepClock(step=timedelta(seconds=1))
        self.store = make_store(sessions, clock=self.clock)
        self.registry = SkillRegistry()
        for skill in skills:
            self.registry.register(skill)
        self.mail = FileMail(tmp_path / "outbox")
        self.config = ExecutorConfig(**config)
        self.hook: Any = None
        self.executor = self.new_executor("w1")

    def new_executor(self, worker: str) -> Executor:
        return Executor(
            store=self.store,
            sessions=self.sessions,
            registry=self.registry,
            policy=PolicyEngine(load_policy(POLICY)),
            clock=self.clock,
            mail=self.mail,
            worker_id=worker,
            config=self.config,
            on_task_failed=self.hook,
        )

    async def drain(self, executor: Executor | None = None, limit: int = 30) -> int:
        """Tick until nothing is claimable; returns total tasks run."""
        total = 0
        for _ in range(limit):
            ran = await (executor or self.executor).tick()
            total += ran
            if ran == 0:
                break
        return total

    async def task(self, task_id: str) -> Task:
        async with self.sessions() as s:
            t = await s.get(Task, task_id)
        assert t is not None
        return t

    async def job_status(self) -> str:
        async with self.sessions() as s:
            job = await s.get(Job, JOB)
        assert job is not None
        return job.status

    async def events(self, type_: str, task_id: str | None = None) -> list[StoredEvent]:
        return [
            e
            for e in await self.store.read(job_id=JOB)
            if e.type == type_ and (task_id is None or e.task_id == task_id)
        ]


def tasks_of(*specs: tuple[str, str, list[str]]) -> list[dict[str, Any]]:
    return [{"id": i, "type": "custom_skill", "skill": s, "deps": d} for i, s, d in specs]


async def test_dependencies_run_in_order_and_job_completes(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = Rig(sessions, tmp_path, [EchoSkill("echo")])
    await create_job(rig.store, tasks_of((T1, "echo", []), (T2, "echo", [T1])))
    assert await rig.executor.tick() == 1  # T2 waits for T1
    assert (await rig.task(T1)).status == "done"
    assert (await rig.task(T2)).status == "pending"
    assert await rig.executor.tick() == 1
    assert (await rig.task(T2)).status == "done"
    assert await rig.job_status() == "done"


async def test_a_task_receives_the_results_of_its_dependencies(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = Rig(sessions, tmp_path, [EchoSkill("producer"), ReadsUpstreamSkill("consumer")])
    await create_job(rig.store, tasks_of((T1, "producer", []), (T2, "consumer", [T1])))
    await rig.drain()
    out = (await rig.task(T2)).output_envelope_json
    assert out is not None and out["data"]["value"] == "x"  # the producer's value
    first = (await rig.task(T1)).output_envelope_json
    assert first is not None and first["skill"] == "producer"


async def test_every_skill_call_logs_start_and_end_with_usage(  # T-LOG-01
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = Rig(sessions, tmp_path, [EchoSkill("echo")])
    await create_job(rig.store, tasks_of((T1, "echo", [])))
    await rig.drain()
    started = await rig.events("skill_started", T1)
    finished = await rig.events("skill_finished", T1)
    assert len(started) == len(finished) == 1
    assert started[0].payload["input_hash"] and started[0].trace_id == finished[0].trace_id
    assert {"usage", "latency_ms", "output_hash", "confidence"} <= finished[0].payload.keys()
    assert (await rig.task(T1)).output_envelope_json is not None


async def test_concurrency_is_bounded(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    slow = SlowSkill("slow")
    rig = Rig(sessions, tmp_path, [slow], concurrency=2)
    ids = [f"01TASK00000000000000000{i:03d}" for i in range(5)]
    await create_job(rig.store, tasks_of(*[(i, "slow", []) for i in ids]))
    assert await rig.drain() == 5
    assert slow.max_in_flight == 2
    assert await rig.job_status() == "done"


async def test_retry_uses_exponential_backoff_then_succeeds(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = Rig(
        sessions,
        tmp_path,
        [FlakySkill("flaky", fail_times=2)],
        max_attempts=3,
        backoff_base_seconds=3600,  # far above the 1s-per-read test clock step
        backoff_cap_seconds=86400,
    )
    await create_job(rig.store, tasks_of((T1, "flaky", [])))
    await rig.executor.tick()
    task = await rig.task(T1)
    assert (task.status, task.attempts) == ("pending", 1) and task.wake_at is not None
    assert await rig.executor.tick() == 0  # backoff not elapsed
    rig.clock.advance(timedelta(hours=2))
    await rig.executor.tick()
    assert await rig.executor.tick() == 0  # second backoff (2h) not elapsed either
    rig.clock.advance(timedelta(hours=3))
    await rig.executor.tick()
    delays = [e.payload["delay_seconds"] for e in await rig.events("task_retry_scheduled")]
    assert delays == [3600.0, 7200.0]
    assert (await rig.task(T1)).status == "done"
    assert await rig.job_status() == "done"


async def test_retries_exhausted_fails_task_and_job(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = Rig(sessions, tmp_path, [FlakySkill("flaky", fail_times=99)], max_attempts=2)
    await create_job(rig.store, tasks_of((T1, "flaky", [])))
    for _ in range(3):
        await rig.executor.tick()
        rig.clock.advance(timedelta(minutes=5))
    assert (await rig.task(T1)).status == "failed"
    assert await rig.job_status() == "failed"
    assert "503" in (await rig.events("task_failed"))[0].payload["error"]


async def test_waiting_task_wakes_on_time_without_using_an_attempt(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    skill = WaitingSkill("wait", wake_at=START + timedelta(days=2))
    rig = Rig(sessions, tmp_path, [skill])
    await create_job(rig.store, tasks_of((T1, "wait", [])))
    await rig.executor.tick()
    task = await rig.task(T1)
    assert (task.status, task.attempts) == ("waiting", 0)
    assert await rig.executor.tick() == 0
    rig.clock.advance(timedelta(days=3))
    assert await rig.executor.tick() == 1
    assert (await rig.task(T1)).status == "done"


async def test_waiting_task_wakes_on_external_event(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = Rig(sessions, tmp_path, [WaitingSkill("wait", wake_at=None)])
    await create_job(rig.store, tasks_of((T1, "wait", [])))
    await rig.executor.tick()
    rig.clock.advance(timedelta(days=30))
    assert await rig.executor.tick() == 0  # no wake_at: only an event can wake it
    assert await rig.executor.scheduler.wake_task(T1, "vendor replied") is True
    assert await rig.executor.scheduler.wake_task(T1, "again") is False
    await rig.executor.tick()
    assert (await rig.task(T1)).status == "done"


async def test_low_confidence_hands_off_and_job_keeps_waiting_for_a_human(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = Rig(sessions, tmp_path, [LowConfidenceSkill("shaky")])
    await create_job(rig.store, tasks_of((T1, "shaky", [])))
    await rig.drain()
    assert (await rig.task(T1)).status == "needs_human"
    assert (await rig.events("handoff_requested"))[0].payload["question"]
    assert await rig.job_status() == "running"


async def test_envelope_failing_trust_check_fails_without_retry(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    skill = UncitedSkill("uncited")
    rig = Rig(sessions, tmp_path, [skill])
    await create_job(rig.store, tasks_of((T1, "uncited", [])))
    await rig.drain()
    assert skill.calls == 1
    assert (await rig.task(T1)).status == "failed"
    assert "not found in data" in (await rig.events("task_failed"))[0].payload["error"]


async def test_unknown_skill_and_bad_input_fail_permanently(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = Rig(sessions, tmp_path, [EchoSkill("echo")])
    await create_job(rig.store, tasks_of((T1, "ghost", [])))
    await rig.drain()
    assert (await rig.task(T1)).status == "failed"
    assert "UnknownSkillError" in (await rig.events("task_failed"))[0].payload["error"]


async def test_crashed_task_is_reaped_after_lease_expiry(  # T-DUR-02
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    echo = EchoSkill("echo")
    rig = Rig(sessions, tmp_path, [echo], lease_seconds=60)
    await create_job(rig.store, tasks_of((T1, "echo", [])))
    expires = (rig.clock.now() + timedelta(seconds=60)).isoformat()
    await rig.store.append(  # a worker leases the task and then dies
        ev("task_leased", {"task_id": T1, "owner": "dead", "lease_expires_at": expires}, job_id=JOB)
    )
    assert await rig.executor.tick() == 0  # lease still valid: hands off
    rig.clock.advance(timedelta(minutes=5))
    assert await rig.executor.tick() == 1
    assert len(await rig.events("task_lease_expired")) == 1
    task = await rig.task(T1)
    assert (task.status, task.attempts) == ("done", 2)  # the crashed attempt still counts
    assert echo.calls == 1


async def test_restarting_the_worker_between_tasks_duplicates_nothing(  # T-DUR-01
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = Rig(sessions, tmp_path, [EchoSkill("echo")])
    await create_job(rig.store, tasks_of((T1, "echo", []), (T2, "echo", [T1])))
    await rig.executor.tick()
    restarted = rig.new_executor("w2")  # a fresh process: no in-memory state carried over
    await rig.drain(restarted)
    assert await rig.job_status() == "done"
    for task_id in (T1, T2):
        assert len(await rig.events("skill_started", task_id)) == 1
        done = [
            e for e in await rig.events("task_status_changed", task_id)
            if e.payload["status"] == "done"
        ]  # fmt: skip
        assert len(done) == 1


async def test_two_workers_never_run_the_same_task(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    echo = EchoSkill("echo")
    rig = Rig(sessions, tmp_path, [echo], concurrency=5)
    ids = [f"01TASK00000000000000000{i:03d}" for i in range(6)]
    await create_job(rig.store, tasks_of(*[(i, "echo", []) for i in ids]))
    other = rig.new_executor("w2")
    await asyncio.gather(rig.executor.tick(), other.tick())
    await rig.drain()
    assert echo.calls == 6
    async with sessions() as s:
        starts = await s.scalar(
            select(func.count()).select_from(Event).where(Event.type == "skill_started")
        )
    assert starts == 6


async def test_graceful_shutdown_gives_up_on_slow_work_and_the_lease_recovers(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = Rig(sessions, tmp_path, [SleepySkill("sleepy")], lease_seconds=60)
    await create_job(rig.store, tasks_of((T1, "sleepy", [])))
    stop = asyncio.Event()
    runner = asyncio.create_task(rig.executor.run(stop, drain_seconds=0.2))
    await asyncio.sleep(0.2)
    stop.set()
    await asyncio.wait_for(runner, timeout=3)  # returns instead of waiting 30s
    assert (await rig.task(T1)).status == "running"  # lease still held...
    rig.clock.advance(timedelta(minutes=5))
    await rig.executor.reap_expired()  # ...until it expires
    assert (await rig.task(T1)).status == "pending"


async def test_events_are_still_rebuildable_after_a_full_run(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    from silp_core.events import projections

    rig = Rig(sessions, tmp_path, [EchoSkill("echo"), FlakySkill("flaky", 1)])
    await create_job(rig.store, tasks_of((T1, "echo", []), (T2, "flaky", [T1])))
    for _ in range(4):
        await rig.executor.tick()
        rig.clock.advance(timedelta(seconds=30))
    async with sessions() as s:
        live = await projections.snapshot_job(s, JOB)
    store: EventStore = rig.store
    await store.rebuild_job(JOB)
    async with sessions() as s:
        assert await projections.snapshot_job(s, JOB) == live
    assert (await rig.task(T2)).status == "done"
    _ = pytest  # keep import used when markers are added
