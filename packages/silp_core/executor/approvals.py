"""ApprovalService: decisions, ordering, audit and escalation (FR-20..FR-24)."""

from collections.abc import Sequence
from datetime import timedelta
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from ulid import ULID

from silp_core.clock import Clock
from silp_core.errors import SilpError
from silp_core.events import EventStore, NewEvent
from silp_core.policy import Actor, ApprovalStep, Deny, PolicyEngine, RequireApproval, Role
from silp_db.models import Approval, Task


class ApprovalError(SilpError):
    """The approval does not exist, is already decided, or is out of order."""


class PolicyDenied(SilpError):
    """The actor is not allowed to decide this approval."""


class ApprovalService:
    """Records who approved what, re-checking role and limit on every decision."""

    def __init__(
        self,
        store: EventStore,
        sessions: async_sessionmaker[AsyncSession],
        policy: PolicyEngine,
        clock: Clock,
    ) -> None:
        self._store = store
        self._sessions = sessions
        self._policy = policy
        self._clock = clock

    async def decide(
        self,
        approval_id: str,
        actor: Actor,
        *,
        approve: bool,
        channel: str,
        reason: str | None = None,
    ) -> None:
        """Approve or reject one step. Raises PolicyDenied or ApprovalError; never silently."""
        async with self._sessions() as session:
            approval = await session.get(Approval, approval_id)
            if approval is None:
                raise ApprovalError(f"approval {approval_id} not found")
            siblings = (
                await session.scalars(
                    select(Approval)
                    .where(Approval.task_id == approval.task_id, Approval.action == approval.action)
                    .order_by(Approval.step_index)
                )
            ).all()
        # Check the approver against the amount this approval was requested for (recorded when
        # the executor derived it from verified data), never against planner-written task input.
        context = {"amount_inr": approval.amount_inr}
        step = ApprovalStep(
            role=cast(Role, approval.required_role), amount_limited=approval.amount_limited
        )
        verdict = self._policy.can_decide(actor, approval.action, step, context)
        trace = approval.id
        if isinstance(verdict, Deny):
            await self._store.append(
                NewEvent(
                    "approval_denied",
                    actor.user_id,
                    trace,
                    {"approval_id": approval.id, "role": actor.role, "reason": verdict.reason},
                    approval.job_id,
                    approval.task_id,
                )
            )
            raise PolicyDenied(verdict.reason)

        # Authority first: a caller who may not decide learns nothing about the queue's state.
        if approval.status != "pending":
            raise ApprovalError(f"approval {approval_id} is already {approval.status}")
        if any(s.step_index < approval.step_index and s.status == "pending" for s in siblings):
            raise ApprovalError("an earlier approval step is still pending")

        await self._store.append(
            NewEvent(
                "approval_decided",
                actor.user_id,
                trace,
                {
                    "approval_id": approval.id,
                    "decision": "approved" if approve else "rejected",
                    "decided_by": actor.user_id,
                    "channel": channel,
                    "reason": reason,
                },
                approval.job_id,
                approval.task_id,
            )
        )
        if not approve:
            await self._reject(approval, siblings, actor)
        elif all(s.status == "approved" or s.id == approval.id for s in siblings):
            await self._resume(approval)

    async def open(self, task_id: str, action: str, context: dict[str, Any]) -> list[str]:
        """Open the approval steps for a task that wants an irreversible action.

        Used by interfaces (MCP, API) that ask for an action. The task must already be parked
        (awaiting_approval) so no worker can claim it; nothing runs until humans approve.
        Idempotent per task and action.
        """
        async with self._sessions() as session:
            task = await session.get(Task, task_id)
            if task is None:
                raise ApprovalError(f"task {task_id} not found")
            existing = (
                await session.scalars(
                    select(Approval).where(Approval.task_id == task_id, Approval.action == action)
                )
            ).all()
        if existing:
            return [a.id for a in sorted(existing, key=lambda a: a.step_index)]
        decision = self._policy.check(Actor("executor", "service"), action, context)
        if isinstance(decision, Deny):
            raise PolicyDenied(decision.reason)
        if not isinstance(decision, RequireApproval):
            return []
        ids: list[str] = []
        for index, step in enumerate(decision.steps):
            approval_id = new_approval_id()
            ids.append(approval_id)
            await self._store.append(
                NewEvent(
                    "approval_requested",
                    "approvals",
                    approval_id,
                    {
                        "approval_id": approval_id,
                        "task_id": task_id,
                        "step_index": index,
                        "amount_limited": step.amount_limited,
                        "action": action,
                        "amount_inr": context.get("amount_inr"),
                        "required_role": step.role,
                        "summary": decision.reason,
                    },
                    task.job_id,
                    task_id,
                )
            )
        return ids

    async def escalate_overdue(self, hours: int) -> int:
        """Hand approvals pending longer than `hours` (simulated) to an admin (FR-23)."""
        cutoff = self._clock.now() - timedelta(hours=hours)
        async with self._sessions() as session:
            overdue = (
                await session.scalars(
                    select(Approval).where(
                        Approval.status == "pending",
                        Approval.updated_at <= cutoff,
                        Approval.required_role != "admin",
                    )
                )
            ).all()
        for a in overdue:
            await self._store.append(
                NewEvent(
                    "approval_escalated",
                    "scheduler",
                    a.id,
                    {"approval_id": a.id, "from_role": a.required_role, "required_role": "admin"},
                    a.job_id,
                    a.task_id,
                )
            )
        return len(overdue)

    async def _resume(self, approval: Approval) -> None:
        await self._store.append(
            NewEvent(
                "task_status_changed",
                "approvals",
                approval.id,
                {"task_id": approval.task_id, "status": "pending"},
                approval.job_id,
                approval.task_id,
            )
        )

    async def _reject(self, approval: Approval, siblings: Sequence[Approval], actor: Actor) -> None:
        for other in siblings:
            if other.id != approval.id and other.status == "pending":
                await self._store.append(
                    NewEvent(
                        "approval_decided",
                        actor.user_id,
                        approval.id,
                        {
                            "approval_id": other.id,
                            "decision": "cancelled",
                            "decided_by": actor.user_id,
                            "reason": "an earlier step was rejected",
                        },
                        other.job_id,
                        other.task_id,
                    )
                )
        await self._store.append(
            NewEvent(
                "task_failed",
                "approvals",
                approval.id,
                {"error": "approval rejected"},
                approval.job_id,
                approval.task_id,
            )
        )
        await self._store.append(
            NewEvent(
                "task_status_changed",
                "approvals",
                approval.id,
                {"task_id": approval.task_id, "status": "failed"},
                approval.job_id,
                approval.task_id,
            )
        )
        await self._store.append(
            NewEvent(
                "job_status_changed",
                "approvals",
                approval.id,
                {"status": "failed"},
                approval.job_id,
            )
        )


def new_approval_id() -> str:
    """A fresh ULID for an approval row."""
    return str(ULID())
