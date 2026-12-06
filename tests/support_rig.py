"""A wired executor over a temp database, a stepping clock and a file mailbox, for tests."""

from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from silp_adapters.mail import FileMail
from silp_core.events import StoredEvent
from silp_core.executor import Executor, ExecutorConfig
from silp_core.policy import PolicyEngine, load_policy
from silp_core.skills import Skill, SkillRegistry
from silp_db.models import Job, Task
from support import JOB, StepClock, make_store

POLICY = Path(__file__).resolve().parents[1] / "config/policies/default.yaml"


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
