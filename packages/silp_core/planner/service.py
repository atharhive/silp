"""PlanningService: runs the planner for a job and records the outcome as events (FR-01..03, 09)."""

from collections.abc import Collection, Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from ulid import ULID

from silp_core.clock import Clock
from silp_core.errors import BudgetExceeded, LLMError, SilpError
from silp_core.events import EventStore, NewEvent
from silp_core.llm import CallContext
from silp_core.planner.models import PlanResult
from silp_core.planner.planner import (
    DocRef,
    DoneTask,
    FailedTask,
    Planner,
    ProjectContext,
    ReplanContext,
)
from silp_db.models import Document, Job, Project, Task
from silp_schemas import Handoff

ACTOR = "planner"
DEFAULT_REVIEW_THRESHOLD = 8  # plans with more tasks than this wait for the requester (FR-03)
DEFAULT_MAX_REPLANS = 2
REPLAN_SUPERSEDES = ("pending", "waiting", "awaiting_approval", "needs_human")


class PlanEditError(SilpError):
    """A requested change to a plan would break it (for example removing a task others need)."""


class PlanningService:
    """Plans jobs, handles plan review and revises plans after failures."""

    def __init__(
        self,
        planner: Planner,
        store: EventStore,
        sessions: async_sessionmaker[AsyncSession],
        clock: Clock,
        *,
        review_threshold: int = DEFAULT_REVIEW_THRESHOLD,
        max_replans: int = DEFAULT_MAX_REPLANS,
    ) -> None:
        self._planner = planner
        self._store = store
        self._sessions = sessions
        self._clock = clock
        self._review_threshold = review_threshold
        self._max_replans = max_replans

    async def plan_job(self, job_id: str) -> PlanResult:
        """Plan a freshly created job. Leaves it running, awaiting review, or needing a human."""
        job, project = await self._load(job_id)
        if job.status != "created":
            raise PlanEditError(f"job {job_id} is {job.status}, not created")
        trace = str(ULID())
        ctx = CallContext(trace_id=trace, job_id=job_id)
        try:
            result = await self._planner.plan(
                job.text, _project_ctx(project, await self._docs(project.id)), ctx
            )
        except BudgetExceeded as exc:
            await self._pause_for_budget(job_id, trace, exc)
            raise
        except LLMError as exc:  # no key, no credit, provider down: ask a person, do not crash
            result = PlanResult(
                status="needs_human",
                handoff=Handoff(
                    question=f"I could not reach a language model to plan this job: {exc}",
                    options=["Retry planning", "Cancel the job"],
                ),
            )
        await self._log(job_id, trace, "plan_generated", _summary(result))
        for gap in result.gaps:
            await self._log(job_id, trace, "skill_gap_detected", gap.model_dump())

        if result.status != "ok" or not result.tasks:
            question = (
                result.handoff.model_dump()
                if result.handoff
                else {
                    "question": "No available skill can do the work in this job. "
                    "A new skill may be needed. How should I proceed?",
                    "options": ["Wait for a new skill", "Cancel the job"],
                }
            )
            await self._log(job_id, trace, "handoff_requested", question)
            await self._set_job(job_id, trace, "needs_human")
            return result

        ids = {t.key: str(ULID()) for t in result.tasks}
        await self._store.append(
            NewEvent(
                "plan_created",
                ACTOR,
                trace,
                {"tasks": _task_payloads(result, ids)},
                job_id=job_id,
            )
        )
        needs_review = len(result.tasks) > self._review_threshold
        await self._set_job(job_id, trace, "plan_review" if needs_review else "running")
        return result

    async def confirm_plan(self, job_id: str, remove_task_ids: Collection[str] = ()) -> None:
        """Requester approves a plan under review, optionally dropping tasks first (FR-03)."""
        job, _ = await self._load(job_id)
        if job.status != "plan_review":
            raise PlanEditError(f"job {job_id} is {job.status}, not awaiting plan review")
        trace = str(ULID())
        if remove_task_ids:
            async with self._sessions() as session:
                tasks = (await session.scalars(select(Task).where(Task.job_id == job_id))).all()
            by_id = {t.id: t for t in tasks}
            unknown = [i for i in remove_task_ids if i not in by_id]
            if unknown:
                raise PlanEditError(f"unknown task ids: {unknown}")
            blocked = sorted(
                t.id
                for t in tasks
                if t.id not in remove_task_ids and set(t.deps_json) & set(remove_task_ids)
            )
            if blocked:
                raise PlanEditError(f"tasks {blocked} depend on a task being removed")
            await self._store.append(
                NewEvent(
                    "plan_revised",
                    ACTOR,
                    trace,
                    {"reason": "removed by requester", "cancel": sorted(remove_task_ids)},
                    job_id=job_id,
                )
            )
        await self._set_job(job_id, trace, "running")

    async def replan_after_failure(self, job_id: str, task_id: str, error: str) -> bool:
        """Revise the remaining plan after a permanent failure. True if the job can go on."""
        job, project = await self._load(job_id)
        async with self._sessions() as session:
            tasks = (await session.scalars(select(Task).where(Task.job_id == job_id))).all()
        revisions = [
            e for e in await self._store.read(job_id=job_id) if e.type == "plan_revised"
            and e.payload.get("auto")
        ]  # fmt: skip
        failed = next((t for t in tasks if t.id == task_id), None)
        if failed is None or len(revisions) >= self._max_replans:
            return False
        done = tuple(
            DoneTask(t.id, t.skill, t.description or t.type) for t in tasks if t.status == "done"
        )
        trace = str(ULID())
        ctx = CallContext(trace_id=trace, job_id=job_id)
        try:
            result = await self._planner.replan(
                job.text,
                _project_ctx(project, await self._docs(project.id)),
                ReplanContext(done, FailedTask(failed.id, failed.skill), error),
                ctx,
            )
        except BudgetExceeded as exc:
            await self._pause_for_budget(job_id, trace, exc)
            return True  # paused, not failed: an admin decides
        await self._log(job_id, trace, "plan_generated", {**_summary(result), "replan": True})
        if result.status != "ok" or not result.tasks:
            return False
        ids = {t.key: str(ULID()) for t in result.tasks}
        done_ids = {t.id for t in done}
        cancel = [t.id for t in tasks if t.status in REPLAN_SUPERSEDES or t.id == task_id]
        await self._store.append(
            NewEvent(
                "plan_revised",
                ACTOR,
                trace,
                {
                    "reason": error,
                    "auto": True,
                    "cancel": cancel,
                    "tasks": _task_payloads(result, ids, existing=done_ids),
                },
                job_id=job_id,
            )
        )
        return True

    # ---- helpers --------------------------------------------------------------------------

    async def _load(self, job_id: str) -> tuple[Job, Project]:
        async with self._sessions() as session:
            job = await session.get(Job, job_id)
            if job is None:
                raise PlanEditError(f"job {job_id} not found")
            project = await session.get(Project, job.project_id)
        if project is None:
            raise PlanEditError(f"project {job.project_id} not found")
        return job, project

    async def _docs(self, project_id: str) -> Sequence[Document]:
        async with self._sessions() as session:
            rows = await session.scalars(
                select(Document).where(Document.project_id == project_id).order_by(Document.id)
            )
            return rows.all()

    async def _set_job(self, job_id: str, trace: str, status: str) -> None:
        await self._store.append(
            NewEvent("job_status_changed", ACTOR, trace, {"status": status}, job_id=job_id)
        )

    async def _log(self, job_id: str, trace: str, type_: str, payload: dict[str, Any]) -> None:
        await self._store.append(NewEvent(type_, ACTOR, trace, payload, job_id=job_id))

    async def _pause_for_budget(self, job_id: str, trace: str, exc: BudgetExceeded) -> None:
        await self._log(
            job_id,
            trace,
            "budget_exceeded",
            {"scope": exc.scope, "spent_usd": exc.spent_usd, "limit_usd": exc.limit_usd},
        )
        await self._set_job(job_id, trace, "paused")


def _project_ctx(project: Project, docs: Sequence[Document] = ()) -> ProjectContext:
    start = project.start_date.date().isoformat() if project.start_date else None
    refs = tuple(DocRef(d.id, d.filename, d.kind) for d in docs)
    return ProjectContext(project.name, project.location, start, project.id, refs)


def _summary(result: PlanResult) -> dict[str, Any]:
    return {
        "status": result.status,
        "tasks": len(result.tasks),
        "gaps": len(result.gaps),
        "attempts": result.attempts,
        "issues": list(result.issues),
        "usage": result.usage.model_dump(),
    }


def _task_payloads(
    result: PlanResult, ids: dict[str, str], existing: Collection[str] = ()
) -> list[dict[str, Any]]:
    """Plan tasks as event payloads. Draft keys become ULIDs; ids of finished tasks pass through."""
    return [
        {
            "id": ids[t.key],
            "type": t.type,
            "skill": t.skill,
            "description": t.description,
            "deps": [ids.get(d, d) for d in t.deps if d in ids or d in existing],
            "input": t.input,
        }
        for t in result.tasks
    ]
