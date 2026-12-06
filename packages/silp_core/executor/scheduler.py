"""Scheduler: wakes waiting tasks on a date or an external event (FR-08, FR-10)."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from silp_core.clock import Clock
from silp_core.events import EventStore, NewEvent
from silp_db.models import Task

ACTOR = "scheduler"


class Scheduler:
    """Moves `waiting` tasks back to `pending`. Waiting tasks use no compute while they wait."""

    def __init__(
        self, store: EventStore, sessions: async_sessionmaker[AsyncSession], clock: Clock
    ) -> None:
        self._store = store
        self._sessions = sessions
        self._clock = clock

    async def wake_due(self) -> int:
        """Wake every waiting task whose wake_at has passed. Returns how many woke."""
        now = self._clock.now()
        async with self._sessions() as session:
            due = (
                await session.scalars(
                    select(Task).where(
                        Task.status == "waiting", Task.wake_at.is_not(None), Task.wake_at <= now
                    )
                )
            ).all()
        for task in due:
            await self._wake(task.job_id, task.id, "wake time reached")
        return len(due)

    async def wake_task(self, task_id: str, reason: str) -> bool:
        """Wake one waiting task because something happened (a vendor replied, ...)."""
        async with self._sessions() as session:
            task = await session.get(Task, task_id)
        if task is None or task.status != "waiting":
            return False
        await self._wake(task.job_id, task.id, reason)
        return True

    async def _wake(self, job_id: str, task_id: str, reason: str) -> None:
        trace = f"wake-{task_id}"[:26]
        await self._store.append(
            NewEvent("task_woken", ACTOR, trace, {"reason": reason}, job_id, task_id)
        )
        await self._store.append(
            NewEvent(
                "task_status_changed",
                ACTOR,
                trace,
                {"task_id": task_id, "status": "pending", "wake_at": None},
                job_id,
                task_id,
            )
        )
