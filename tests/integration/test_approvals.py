"""Approval gate: irreversible skills wait for the right human, in order, and never skip it."""

from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from silp_core.executor import ApprovalError, ApprovalService, PolicyDenied
from silp_core.policy import Actor, PolicyEngine, load_policy
from silp_db.models import Approval
from support import JOB, T1, create_job
from support_rig import Rig, tasks_of
from support_skills import EchoSkill, GatedSkill

POLICY = Path(__file__).resolve().parents[2] / "config/policies/default.yaml"
PM = Actor("01USER", "project_manager")  # 01USER is the seeded user, so FK checks pass
FIN = Actor("01USER", "finance")
ADMIN = Actor("01USER", "admin")
SERVICE = Actor("01USER", "service")
LAKH = 100_000


def service_for(rig: Rig) -> ApprovalService:
    return ApprovalService(rig.store, rig.sessions, PolicyEngine(load_policy(POLICY)), rig.clock)


async def approvals(sessions: async_sessionmaker[AsyncSession]) -> list[Approval]:
    async with sessions() as s:
        return list((await s.scalars(select(Approval).order_by(Approval.step_index))).all())


def gated_task(context: dict[str, object]) -> list[dict[str, object]]:
    return [
        {
            "id": T1,
            "type": "send_rfq",
            "skill": "gated",
            "deps": [],
            "input": {"approval_context": context},
        }
    ]


async def test_irreversible_skill_waits_for_approval_then_runs_once(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    skill = GatedSkill("gated", "send_rfq")
    rig = Rig(sessions, tmp_path, [skill])
    await create_job(rig.store, gated_task({}))
    await rig.executor.tick()
    (approval,) = await approvals(sessions)
    assert (approval.required_role, approval.status) == ("project_manager", "pending")
    task = await rig.task(T1)
    assert (task.status, task.attempts) == ("awaiting_approval", 0)
    assert skill.calls == 0 and rig.mail.sent() == []  # nothing happened yet
    assert await rig.executor.tick() == 0  # parked tasks are not claimed

    await service_for(rig).decide(approval.id, PM, approve=True, channel="telegram")
    assert (await rig.task(T1)).status == "pending"
    await rig.drain()
    assert (await rig.task(T1)).status == "done"
    assert skill.calls == 1 and len(rig.mail.sent()) == 1
    assert await rig.job_status() == "done"


async def test_wrong_role_and_service_cannot_approve_and_attempts_are_audited(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = Rig(sessions, tmp_path, [GatedSkill("gated", "send_rfq")])
    await create_job(rig.store, gated_task({}))
    await rig.executor.tick()
    (approval,) = await approvals(sessions)
    svc = service_for(rig)
    for actor in (FIN, SERVICE, Actor("01USER", "site_engineer")):
        with pytest.raises(PolicyDenied):
            await svc.decide(approval.id, actor, approve=True, channel="web")
    assert len(await rig.events("approval_denied")) == 3
    assert (await approvals(sessions))[0].status == "pending"
    assert (await rig.task(T1)).status == "awaiting_approval"


async def test_cannot_decide_twice(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = Rig(sessions, tmp_path, [GatedSkill("gated", "send_rfq")])
    await create_job(rig.store, gated_task({}))
    await rig.executor.tick()
    (approval,) = await approvals(sessions)
    svc = service_for(rig)
    await svc.decide(approval.id, PM, approve=True, channel="web")
    with pytest.raises(ApprovalError, match="already approved"):
        await svc.decide(approval.id, ADMIN, approve=True, channel="web")
    with pytest.raises(ApprovalError, match="not found"):
        await svc.decide("01NOSUCH", PM, approve=True, channel="web")


async def test_rejection_fails_the_task_and_the_job_and_sends_nothing(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    skill = GatedSkill("gated", "send_rfq")
    rig = Rig(sessions, tmp_path, [skill])
    await create_job(rig.store, gated_task({}))
    await rig.executor.tick()
    (approval,) = await approvals(sessions)
    await service_for(rig).decide(
        approval.id, PM, approve=False, channel="web", reason="wrong vendor list"
    )
    assert (await rig.task(T1)).status == "failed"
    assert await rig.job_status() == "failed"
    assert skill.calls == 0 and rig.mail.sent() == []
    assert (await approvals(sessions))[0].reason == "wrong vendor list"


async def test_first_time_vendor_po_needs_pm_then_finance_in_order(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    skill = GatedSkill("gated", "issue_po")
    rig = Rig(sessions, tmp_path, [skill])
    ctx = {"amount_inr": 38 * LAKH, "first_time_vendor": True}
    await create_job(rig.store, gated_task(ctx))
    await rig.executor.tick()
    pm_step, fin_step = await approvals(sessions)
    assert (pm_step.required_role, fin_step.required_role) == ("project_manager", "finance")
    svc = service_for(rig)

    with pytest.raises(ApprovalError, match="earlier approval step"):
        await svc.decide(fin_step.id, FIN, approve=True, channel="web")  # out of order
    with pytest.raises(PolicyDenied):
        await svc.decide(pm_step.id, FIN, approve=True, channel="web")  # finance is not the PM

    await svc.decide(pm_step.id, PM, approve=True, channel="telegram")
    assert (await rig.task(T1)).status == "awaiting_approval"  # one sign-off is not enough
    with pytest.raises(PolicyDenied):
        await svc.decide(fin_step.id, PM, approve=True, channel="web")  # 38 lakh > PM limit
    await svc.decide(fin_step.id, FIN, approve=True, channel="telegram")
    assert (await rig.task(T1)).status == "pending"
    await rig.drain()
    assert (await rig.task(T1)).status == "done" and skill.calls == 1


async def test_rejecting_the_first_step_cancels_the_rest(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = Rig(sessions, tmp_path, [GatedSkill("gated", "issue_po")])
    await create_job(rig.store, gated_task({"amount_inr": 38 * LAKH, "first_time_vendor": True}))
    await rig.executor.tick()
    pm_step, _ = await approvals(sessions)
    await service_for(rig).decide(pm_step.id, PM, approve=False, channel="web")
    assert [a.status for a in await approvals(sessions)] == ["rejected", "cancelled"]
    assert (await rig.task(T1)).status == "failed"


async def test_overdue_approval_escalates_to_admin(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = Rig(sessions, tmp_path, [GatedSkill("gated", "send_rfq")])
    await create_job(rig.store, gated_task({}))
    await rig.executor.tick()
    (approval,) = await approvals(sessions)
    svc = service_for(rig)
    assert await svc.escalate_overdue(hours=24) == 0  # not overdue yet
    rig.clock.advance(timedelta(hours=25))
    assert await svc.escalate_overdue(hours=24) == 1
    assert await svc.escalate_overdue(hours=24) == 0  # already with the admin
    assert (await approvals(sessions))[0].required_role == "admin"
    with pytest.raises(PolicyDenied):
        await svc.decide(approval.id, PM, approve=True, channel="web")
    await svc.decide(approval.id, ADMIN, approve=True, channel="web")
    assert (await rig.task(T1)).status == "pending"


async def test_policy_denial_fails_the_task_instead_of_asking(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = Rig(sessions, tmp_path, [GatedSkill("gated", "launch_rocket")])  # not a known action
    await create_job(rig.store, gated_task({}))
    await rig.drain()
    assert (await rig.task(T1)).status == "failed"
    assert "unknown action" in (await rig.events("task_failed"))[0].payload["error"]
    assert await approvals(sessions) == []


async def test_reversible_skills_never_ask(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = Rig(sessions, tmp_path, [EchoSkill("echo")])
    await create_job(rig.store, tasks_of((T1, "echo", [])))
    await rig.drain()
    assert await approvals(sessions) == []
    assert JOB  # job id constant is used by helpers


async def test_someone_who_may_not_decide_is_refused_whatever_the_approval_state(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    """Authority is checked before state, so a refused caller learns nothing about the queue."""
    rig = Rig(sessions, tmp_path, [GatedSkill("gated", "issue_po")])
    await create_job(rig.store, gated_task({"amount_inr": 38 * LAKH, "first_time_vendor": True}))
    await rig.executor.tick()
    pm_step, fin_step = await approvals(sessions)
    svc = service_for(rig)
    with pytest.raises(PolicyDenied):  # out of order for a finance user, but forbidden for service
        await svc.decide(fin_step.id, SERVICE, approve=True, channel="mcp")
    await svc.decide(pm_step.id, PM, approve=True, channel="web")
    with pytest.raises(PolicyDenied):  # already decided, still forbidden for service
        await svc.decide(pm_step.id, SERVICE, approve=True, channel="mcp")
    with pytest.raises(ApprovalError, match="already approved"):  # an allowed caller is told why
        await svc.decide(pm_step.id, PM, approve=True, channel="web")
