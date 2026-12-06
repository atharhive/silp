"""draft_po and issue_po through the real executor: approvals use the drafted amount."""

from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from silp_adapters.vendor_history import StaticVendorHistory
from silp_core.executor import ApprovalService, PolicyDenied
from silp_core.policy import Actor, PolicyEngine, load_policy
from silp_db.models import Approval
from silp_skills.po_manager import DraftPo, IssuePo
from support import create_job
from support_rig import Rig
from support_skills import CannedSkill


class LooseInput(BaseModel):
    """Accepts any fields, as a sloppy skill might: the executor must still ignore the claim."""

    model_config = ConfigDict(extra="allow")


class LooseIssuePo(IssuePo):
    input_model = LooseInput


POLICY = Path(__file__).resolve().parents[2] / "config/policies/default.yaml"
BOM = {"items": [{"line_id": "L1", "description": "TMT bars", "quantity": 40.0, "unit": "mt"}]}
QUOTE = {"quote": {"vendor_id": "A", "vendor_name": "Sample — Acme Steel", "items": [
    {"line_id": "L1", "unit_price": 1, "unit": "mt", "lead_time_days": 7}]}}  # fmt: skip
IDS = {
    "bom": "01TASKBOM",
    "quote": "01TASKQUO",
    "level": "01TASKLEV",
    "draft": "01TASKDRA",
    "issue": "01TASKISS",
}


def leveler(amount: float) -> dict[str, Any]:
    cost = {"landed_unit_cost": amount / 40, "landed_total": amount, "gaps": []}
    return {"comparison": {"rows": [{"line_id": "L1", "per_vendor": {"A": cost}}],
                           "recommendation": {"vendor_id": "A", "rationale": "x"},
                           "totals": {"A": amount}}}  # fmt: skip


async def seed(
    sessions: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    amount: float,
    *,
    known_vendor: bool,
    claimed_context: dict[str, Any] | None = None,
    issuer: IssuePo | None = None,
) -> Rig:
    skills = [
        CannedSkill("bom_extractor", BOM),
        CannedSkill("parse_quote", QUOTE),
        CannedSkill("bid_leveler", leveler(amount)),
        DraftPo(StaticVendorHistory({"A"} if known_vendor else set())),
        issuer or IssuePo({"A": "orders@acme.example"}),
    ]
    rig = Rig(sessions, tmp_path, skills)
    issue_input: dict[str, Any] = {"approval_context": claimed_context} if claimed_context else {}

    def task(key: str, skill: str, deps: list[str], **inp: Any) -> dict[str, Any]:
        return {"id": IDS[key], "type": "custom_skill", "skill": skill,
                "deps": [IDS[d] for d in deps], "input": inp}  # fmt: skip

    tasks = [
        task("bom", "bom_extractor", []),
        task("quote", "parse_quote", []),
        task("level", "bid_leveler", ["bom", "quote"]),
        task("draft", "draft_po", ["level", "bom", "quote"], delivery_address="Baner, Pune"),
        task("issue", "issue_po", ["draft"], **issue_input),
    ]
    await create_job(rig.store, tasks)
    for _ in range(6):
        await rig.executor.tick()
    return rig


async def roles(rig: Rig) -> list[str]:
    return [e.payload["required_role"] for e in await rig.events("approval_requested")]


async def test_a_pm_level_po_asks_only_for_a_project_manager(  # T-POL-01
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = await seed(sessions, tmp_path, 400_000, known_vendor=True)
    assert await roles(rig) == ["project_manager"]
    assert (await rig.task(IDS["issue"])).status == "awaiting_approval"
    (requested,) = await rig.events("approval_requested")
    assert requested.payload["amount_inr"] == 400_000.0  # taken from the draft


async def test_a_larger_po_needs_finance(  # T-POL-01
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = await seed(sessions, tmp_path, 600_000, known_vendor=True)
    assert await roles(rig) == ["finance"]  # above the PM limit; finance covers the PM level


async def test_a_planner_written_amount_cannot_lower_the_approval_needed(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    sneaky = {"amount_inr": 1, "first_time_vendor": False}
    rig = await seed(
        sessions, tmp_path, 600_000, known_vendor=True, claimed_context=sneaky,
        issuer=LooseIssuePo({"A": "orders@acme.example"}),
    )  # fmt: skip
    assert await roles(rig) == ["finance"]  # the drafted amount decides, not the planted one
    (requested,) = await rig.events("approval_requested")
    assert requested.payload["amount_inr"] == 600_000.0


async def test_a_strict_skill_rejects_a_planted_approval_context_outright(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    sneaky = {"amount_inr": 1}
    rig = await seed(sessions, tmp_path, 600_000, known_vendor=True, claimed_context=sneaky)
    assert (await rig.task(IDS["issue"])).status == "failed"  # fails closed, never approved lower
    assert await roles(rig) == []


async def test_a_first_time_vendor_needs_a_pm_even_for_a_small_order(  # T-POL-04
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = await seed(sessions, tmp_path, 600_000, known_vendor=False)
    assert await roles(rig) == ["project_manager", "finance"]  # first PM, then the amount
    draft = (await rig.task(IDS["draft"])).output_envelope_json
    assert draft is not None and draft["data"]["first_time_vendor"] is True
    assert any("first PO to this vendor" in w for w in draft["warnings"])


async def test_nothing_is_mailed_before_approval(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:  # T-POL-03
    rig = await seed(sessions, tmp_path, 400_000, known_vendor=True)
    assert rig.mail.sent() == []
    assert (await rig.task(IDS["issue"])).status == "awaiting_approval"
    assert await rig.job_status() == "running"  # parked for a human, not failed


async def test_finance_can_approve_an_amount_the_skill_derived_and_the_po_goes_out(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = await seed(sessions, tmp_path, 600_000, known_vendor=True)
    service = ApprovalService(rig.store, rig.sessions, PolicyEngine(load_policy(POLICY)), rig.clock)
    async with sessions() as s:
        (approval,) = (await s.scalars(select(Approval))).all()
    with pytest.raises(PolicyDenied):  # a project manager's limit is below the drafted amount
        await service.decide(
            approval.id, Actor("01USER", "project_manager"), approve=True, channel="web"
        )
    await service.decide(approval.id, Actor("01USER", "finance"), approve=True, channel="web")
    for _ in range(3):
        await rig.executor.tick()
    assert (await rig.task(IDS["issue"])).status == "done"
    assert len(rig.mail.sent()) == 1
