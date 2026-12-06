"""Records every model call (FR-07) and answers 'how much has this task/job spent?'."""

from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from silp_core.clock import Clock
from silp_db.models import ModelCall


@dataclass(frozen=True)
class CallRecord:
    """One finished model call."""

    trace_id: str
    job_id: str | None
    task_id: str | None
    model: str
    provider: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    cost_inr: float
    latency_ms: int
    ok: bool


class UsageRecorder(Protocol):
    """Where call records go and where spend is read back from."""

    async def record(self, call: CallRecord) -> None:
        """Persist one call."""
        ...

    async def spent_usd(self, *, job_id: str | None = None, task_id: str | None = None) -> float:
        """Total recorded cost for a job or task."""
        ...


class DbUsageRecorder:
    """Stores calls in the model_calls table."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession], clock: Clock) -> None:
        self._sessions = sessions
        self._clock = clock

    async def record(self, call: CallRecord) -> None:
        now = self._clock.now()
        async with self._sessions() as session, session.begin():
            session.add(ModelCall(**call.__dict__, created_at=now, updated_at=now))

    async def spent_usd(self, *, job_id: str | None = None, task_id: str | None = None) -> float:
        query = select(func.coalesce(func.sum(ModelCall.cost_usd), 0.0))
        if job_id is not None:
            query = query.where(ModelCall.job_id == job_id)
        if task_id is not None:
            query = query.where(ModelCall.task_id == task_id)
        async with self._sessions() as session:
            return float(await session.scalar(query) or 0.0)
