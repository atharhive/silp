"""Executor: leases ready tasks, runs skills, applies the trust layer, retries and finishes jobs.

Every state change is an event (FR-05). Claiming is a compare-and-swap inside the event
transaction, so several workers can share one database safely (FR-06).
"""

import asyncio
import contextlib
import hashlib
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from ulid import ULID

from silp_core.clock import Clock
from silp_core.errors import ClaimConflict, LeaseLost, TrustError
from silp_core.events import EventStore, NewEvent
from silp_core.executor.approvals import new_approval_id
from silp_core.executor.scheduler import Scheduler
from silp_core.policy import Actor, Allow, Deny, PolicyEngine, RequireApproval
from silp_core.skills import (
    ApprovalContextProvider,
    MailAdapter,
    RetryableError,
    Skill,
    SkillContext,
    SkillRegistry,
    TaskWaiting,
    UnknownSkillError,
)
from silp_core.trust import DEFAULT_THRESHOLD, apply_handoff_policy, enforce_citations
from silp_db.models import Approval, Job, Task
from silp_schemas import SilpEnvelope

EXECUTOR_ACTOR = Actor("executor", "service")

# Called when a task fails for good. Return True if the plan was revised and the job goes on.
FailureHook = Callable[[str, str, str], Awaitable[bool]]


@dataclass(frozen=True)
class ExecutorConfig:
    """Tunables. Defaults follow the PRD (concurrency 3, three attempts)."""

    concurrency: int = 3
    lease_seconds: float = 60.0
    max_attempts: int = 3
    backoff_base_seconds: float = 2.0
    backoff_cap_seconds: float = 300.0
    confidence_threshold: float = DEFAULT_THRESHOLD


def idempotency_key(task_id: str, scope: str = "") -> str:
    """Stable key for a task's side effects. Same task and scope always give the same key."""
    return hashlib.sha256(f"{task_id}:{scope}".encode()).hexdigest()[:32]


def _hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:16]


class Executor:
    """Runs tasks for every job whose status is `running`."""

    def __init__(
        self,
        *,
        store: EventStore,
        sessions: async_sessionmaker[AsyncSession],
        registry: SkillRegistry,
        policy: PolicyEngine,
        clock: Clock,
        mail: MailAdapter,
        worker_id: str,
        config: ExecutorConfig | None = None,
        on_task_failed: FailureHook | None = None,
    ) -> None:
        self._store = store
        self._sessions = sessions
        self._registry = registry
        self._policy = policy
        self._clock = clock
        self._mail = mail
        self._worker = worker_id
        self._cfg = config or ExecutorConfig()
        self._on_failed = on_task_failed
        self.scheduler = Scheduler(store, sessions, clock)

    # ---- loop -----------------------------------------------------------------------------

    async def tick(self) -> int:
        """One pass: reap crashed leases, wake due tasks, claim and run. Returns tasks run."""
        await self.reap_expired()
        await self.scheduler.wake_due()
        claimed = await self.claim(self._cfg.concurrency)
        await asyncio.gather(*(self._run(task) for task in claimed))
        return len(claimed)

    async def run(
        self, stop: asyncio.Event, poll_seconds: float = 0.5, drain_seconds: float = 10.0
    ) -> None:
        """Tick until `stop` is set, then give in-flight work `drain_seconds` to finish.

        Work still running after that is cancelled; its lease expires and another worker
        (or this one after restart) picks the task up again.
        """
        while not stop.is_set():
            tick = asyncio.create_task(self.tick())
            stopper = asyncio.create_task(stop.wait())
            await asyncio.wait({tick, stopper}, return_when=asyncio.FIRST_COMPLETED)
            if not tick.done():
                try:
                    await asyncio.wait_for(asyncio.shield(tick), drain_seconds)
                except TimeoutError:
                    tick.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await tick
                return
            stopper.cancel()
            if tick.result() == 0:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), poll_seconds)

    # ---- leasing --------------------------------------------------------------------------

    async def reap_expired(self) -> int:
        """Return tasks whose worker died (lease expired) to `pending` (FR-06)."""
        now = self._clock.now()
        async with self._sessions() as session:
            stale = (
                await session.scalars(
                    select(Task).where(Task.status == "running", Task.lease_expires_at <= now)
                )
            ).all()
        reaped = 0
        for task in stale:
            try:
                await self._append("task_lease_expired", task, {}, trace=f"reap-{task.id}"[:26])
                reaped += 1
            except ClaimConflict:
                continue  # someone else reaped or finished it first
        return reaped

    async def claim(self, limit: int) -> list[Task]:
        """Lease up to `limit` tasks whose dependencies are done."""
        now = self._clock.now()
        async with self._sessions() as session:
            candidates = (
                await session.scalars(
                    select(Task)
                    .join(Job, Job.id == Task.job_id)
                    .where(
                        Job.status == "running",
                        Task.status == "pending",
                        or_(Task.wake_at.is_(None), Task.wake_at <= now),
                    )
                    .order_by(Task.created_at, Task.id)
                )
            ).all()
            done: set[str] = set()
            if candidates:
                done = set(
                    (
                        await session.scalars(
                            select(Task.id).where(
                                Task.job_id.in_({c.job_id for c in candidates}),
                                Task.status == "done",
                            )
                        )
                    ).all()
                )
        expires = (now + timedelta(seconds=self._cfg.lease_seconds)).isoformat()
        claimed: list[Task] = []
        for task in candidates:
            if len(claimed) >= limit:
                break
            if not set(task.deps_json) <= done:
                continue
            try:
                await self._append(
                    "task_leased",
                    task,
                    {"owner": self._worker, "lease_expires_at": expires},
                    trace=f"lease-{task.id}"[:26],
                )
            except ClaimConflict:
                continue  # another worker won the race
            async with self._sessions() as session:
                fresh = await session.get(Task, task.id)
            if fresh is not None:
                claimed.append(fresh)
        return claimed

    # ---- running one task -----------------------------------------------------------------

    async def _run(self, task: Task) -> None:
        trace = str(ULID())
        try:
            await self._run_inner(task, trace)
        except LeaseLost:
            await self._append("task_result_discarded", task, {"worker": self._worker}, trace)

    async def _run_inner(self, task: Task, trace: str) -> None:
        try:
            skill = self._registry.get(task.skill)
            inp = skill.input_model.model_validate(task.input_json)
        except (UnknownSkillError, ValidationError) as exc:
            await self._fail(task, trace, f"{type(exc).__name__}: {exc}")
            return
        if skill.irreversible and not await self._approved(task, skill, trace):
            return

        upstream = await self._upstream(task)
        ctx = SkillContext(
            clock=self._clock,
            mail=self._mail,
            trace_id=trace,
            job_id=task.job_id,
            task_id=task.id,
            idempotency_key=idempotency_key(task.id),
            upstream=upstream,
        )
        started = self._clock.now()
        await self._append(
            "skill_started",
            task,
            {
                "skill": skill.name,
                "version": skill.version,
                "attempt": task.attempts,
                "input_hash": _hash(task.input_json),
            },
            trace,
        )
        try:
            env = await asyncio.wait_for(skill.run(ctx, inp), timeout=self._cfg.lease_seconds * 0.9)
        except TaskWaiting as wait:
            await self._wait(task, trace, wait)
            return
        except (RetryableError, TimeoutError) as exc:
            await self._retry_or_fail(task, trace, f"{type(exc).__name__}: {exc}")
            return
        except Exception as exc:
            await self._retry_or_fail(task, trace, f"{type(exc).__name__}: {exc}")
            return

        latency_ms = int((self._clock.now() - started).total_seconds() * 1000)
        try:
            enforce_citations(env)
        except TrustError as exc:
            await self._fail(task, trace, f"trust check failed: {exc}")
            return
        env = apply_handoff_policy(env, threshold=self._cfg.confidence_threshold)
        await self._append(
            "skill_finished",
            task,
            {
                "skill": skill.name,
                "status": env.status,
                "confidence": env.confidence,
                "output_hash": _hash(env.model_dump(mode="json")),
                "usage": env.usage.model_dump(),
                "latency_ms": latency_ms,
            },
            trace,
        )
        if env.status == "error":
            await self._retry_or_fail(
                task, trace, "; ".join(env.warnings) or "skill reported error"
            )
        elif env.status == "needs_human":
            await self._append(
                "handoff_requested", task, env.handoff.model_dump() if env.handoff else {}, trace
            )
            await self._set_status(
                task, trace, "needs_human", output_envelope=env.model_dump(mode="json")
            )
        else:
            await self._set_status(
                task,
                trace,
                "done",
                output_envelope=env.model_dump(mode="json"),
                idempotency_key=ctx.idempotency_key,
            )
            await self._finalise_job(task.job_id, trace)

    async def _upstream(self, task: Task) -> dict[str, SilpEnvelope]:
        """Envelopes of the finished tasks this one depends on."""
        if not task.deps_json:
            return {}
        async with self._sessions() as session:
            rows = (
                await session.scalars(
                    select(Task).where(Task.id.in_(task.deps_json), Task.status == "done")
                )
            ).all()
        return {
            r.id: SilpEnvelope.model_validate(r.output_envelope_json)
            for r in rows
            if r.output_envelope_json
        }

    # ---- approvals ------------------------------------------------------------------------

    async def _approved(self, task: Task, skill: Skill, trace: str) -> bool:
        """True when an irreversible skill may run now; otherwise parks or fails the task."""
        action = skill.approval_action
        if action is None:
            await self._fail(task, trace, f"irreversible skill {skill.name} has no approval_action")
            return False
        async with self._sessions() as session:
            steps = (
                await session.scalars(
                    select(Approval)
                    .where(Approval.task_id == task.id, Approval.action == action)
                    .order_by(Approval.step_index)
                )
            ).all()
        if not steps:
            if isinstance(skill, ApprovalContextProvider):
                context = skill.approval_context(await self._upstream(task))
            else:
                context = task.input_json.get("approval_context", {})
            decision = self._policy.check(EXECUTOR_ACTOR, action, context)
            if isinstance(decision, Deny):
                await self._fail(task, trace, f"policy denied {action}: {decision.reason}")
                return False
            if isinstance(decision, Allow):
                return True
            assert isinstance(decision, RequireApproval)  # noqa: S101 - exhaustive union
            for index, step in enumerate(decision.steps):
                await self._append(
                    "approval_requested",
                    task,
                    {
                        "approval_id": new_approval_id(),
                        "task_id": task.id,
                        "step_index": index,
                        "amount_limited": step.amount_limited,
                        "action": action,
                        "amount_inr": context.get("amount_inr"),
                        "required_role": step.role,
                        "summary": decision.reason,
                    },
                    trace,
                )
            await self._park(task, trace)
            return False
        if any(s.status in ("rejected", "cancelled") for s in steps):
            await self._fail(task, trace, "approval rejected")
            return False
        if any(s.status == "pending" for s in steps):
            await self._park(task, trace)
            return False
        return True

    async def _park(self, task: Task, trace: str) -> None:
        """Wait for a human. Waiting does not count as an attempt."""
        await self._set_status(task, trace, "awaiting_approval", attempts=task.attempts - 1)

    # ---- outcomes -------------------------------------------------------------------------

    async def _wait(self, task: Task, trace: str, wait: TaskWaiting) -> None:
        extra: dict[str, Any] = {"attempts": task.attempts - 1}
        extra["wake_at"] = wait.wake_at.isoformat() if wait.wake_at else None
        await self._append("task_waiting", task, {"reason": wait.reason}, trace)
        await self._set_status(task, trace, "waiting", **extra)

    async def _retry_or_fail(self, task: Task, trace: str, error: str) -> None:
        if task.attempts >= self._cfg.max_attempts:
            await self._fail(task, trace, error)
            return
        delay = min(
            self._cfg.backoff_cap_seconds,
            self._cfg.backoff_base_seconds * 2 ** (task.attempts - 1),
        )
        wake = self._clock.now() + timedelta(seconds=delay)
        await self._append(
            "task_retry_scheduled", task, {"error": error, "delay_seconds": delay}, trace
        )
        await self._set_status(task, trace, "pending", wake_at=wake.isoformat())

    async def _fail(self, task: Task, trace: str, error: str) -> None:
        await self._append("task_failed", task, {"error": error}, trace)
        await self._set_status(task, trace, "failed")
        if self._on_failed is not None and await self._on_failed(task.job_id, task.id, error):
            return  # the plan was revised; the job carries on
        await self._finalise_job(task.job_id, trace, failed=True)

    async def _finalise_job(self, job_id: str, trace: str, failed: bool = False) -> None:
        async with self._sessions() as session:
            job = await session.get(Job, job_id)
            statuses = (
                await session.scalars(select(Task.status).where(Task.job_id == job_id))
            ).all()
        if job is None or job.status != "running":
            return
        if failed:
            new_status = "failed"
        elif all(s in ("done", "cancelled") for s in statuses) and "done" in statuses:
            new_status = "done"
        else:
            return
        await self._store.append(
            NewEvent(
                "job_status_changed", self._worker, trace, {"status": new_status}, job_id=job_id
            )
        )

    # ---- plumbing -------------------------------------------------------------------------

    async def _set_status(self, task: Task, trace: str, status: str, **extra: Any) -> None:
        await self._append(
            "task_status_changed",
            task,
            {"status": status, "owner": self._worker, **extra},
            trace,
        )

    async def _append(self, type_: str, task: Task, payload: dict[str, Any], trace: str) -> None:
        await self._store.append(
            NewEvent(
                type_, self._worker, trace, {"task_id": task.id, **payload}, task.job_id, task.id
            )
        )
