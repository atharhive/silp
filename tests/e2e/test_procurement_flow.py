"""M5 acceptance: a full procurement job on the sample data, through the real executor.

BOQ -> vendors -> RFQ (approval) -> quotes -> levelling -> lead-time risk -> PO (approvals).
Only the model, search and the vendors' replies are absent; everything else is the real code.
"""

from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from silp_adapters.artifacts import LocalArtifactStore
from silp_adapters.registry import YamlVendorRegistry
from silp_adapters.vendor_history import StaticVendorHistory
from silp_core.executor import ApprovalService
from silp_core.policy import Actor, PolicyEngine, load_policy
from silp_db.models import Approval
from silp_skills.registry import build_registry
from support import create_job
from support_rig import Rig

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "data/samples"
POLICY = ROOT / "config/policies/default.yaml"
PM, FINANCE = Actor("01USER", "project_manager"), Actor("01USER", "finance")
CITY_TOTAL = 3_142_146.0  # 2,794,240 + 98,816 + 47,790 + 201,300, GST and freight included


def tid(n: int) -> str:
    return f"01E2E{n:021d}"


async def stage(store: LocalArtifactStore) -> dict[str, str]:
    """Upload the sample BOQ and the three vendor replies; return their document ids."""
    docs = {"boq": await store.put("boq.csv", (SAMPLES / "boqs/office_block_boq.csv").read_bytes())}
    for key, name in (
        ("acme", "acme_steel.xlsx"),
        ("budget", "budget_bars.pdf"),
        ("city", "city_supply.xlsx"),
    ):
        docs[key] = await store.put(name, (SAMPLES / "quotes" / name).read_bytes())
    return docs


def plan(docs: dict[str, str]) -> list[dict[str, Any]]:
    def task(n: int, skill: str, deps: list[int], **inp: Any) -> dict[str, Any]:
        return {"id": tid(n), "type": "custom_skill", "skill": skill,
                "deps": [tid(d) for d in deps], "input": inp}  # fmt: skip

    quotes = [(5, "sample-acme-steel", "Sample — Acme Steel Traders", "acme"),
              (6, "sample-budget-bars", "Sample — Budget Bars Co", "budget"),
              (7, "sample-city-supply", "Sample — City Building Supply", "city")]  # fmt: skip
    return [
        task(1, "bom_extractor", [], project_id="01PROJ", document_id=docs["boq"]),
        task(2, "vendor_discovery", [], category="TMT bars", location="Pune"),
        task(3, "draft_rfq", [1, 2], project_name="Block A office",
             delivery_location="Baner, Pune", required_by="2027-01-15"),
        task(4, "send_rfq", [3]),
        *[task(n, "parse_quote", [1, 4], vendor_id=v, vendor_name=name, document_id=docs[k])
          for n, v, name, k in quotes],
        task(8, "bid_leveler", [1, 5, 6, 7]),
        task(9, "leadtime_risk", [5, 6, 7], required_on_site_date="2027-01-15",
             line_dates={"L4": "2026-12-10"}),
        task(10, "draft_po", [8, 1, 5, 6, 7], delivery_address="Baner, Pune"),
        task(11, "issue_po", [10]),
    ]  # fmt: skip


async def settle(rig: Rig) -> None:
    """Run ready tasks until nothing more can run without a human."""
    for _ in range(40):
        if await rig.executor.tick() == 0:
            return
        rig.clock.advance(timedelta(minutes=10))


async def pending(sessions: async_sessionmaker[AsyncSession]) -> list[Approval]:
    async with sessions() as s:
        stmt = select(Approval).where(Approval.status == "pending").order_by(Approval.step_index)
        return list((await s.scalars(stmt)).all())


async def test_full_procurement_job_on_the_sample_data(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    store = LocalArtifactStore(tmp_path / "art")
    registry_file = YamlVendorRegistry(SAMPLES / "vendors/registry.yaml")
    emails = {
        v.id: v.email
        for v in await registry_file.find("tmt") + await registry_file.find("cement")
        if v.email
    }
    skills = build_registry(
        artifacts=store, vendors=registry_file, history=StaticVendorHistory(),
        events=_Deferred(), vendor_emails=emails,
    )  # fmt: skip
    rig = Rig(sessions, tmp_path, list(skills))
    approvals = ApprovalService(
        rig.store, rig.sessions, PolicyEngine(load_policy(POLICY)), rig.clock
    )
    docs = await stage(store)
    await create_job(rig.store, plan(docs))

    # 1. Everything up to sending the RFQ runs on its own, then waits for a project manager.
    await settle(rig)
    assert [(await rig.task(tid(n))).status for n in (1, 2, 3)] == ["done", "done", "done"]
    assert (await rig.task(tid(4))).status == "awaiting_approval"
    assert rig.mail.sent() == []  # nothing leaves before a human says so
    (rfq_approval,) = await pending(sessions)
    assert rfq_approval.required_role == "project_manager" and rfq_approval.action == "send_rfq"
    await approvals.decide(rfq_approval.id, PM, approve=True, channel="web")

    # 2. The RFQ goes out, quotes are parsed, compared and checked; the PO waits for approvals.
    await settle(rig)
    sent = rig.mail.sent()
    assert len(sent) == 3 and all(m["subject"].startswith("Request for quotation") for m in sent)
    assert {m["to"] for m in sent} == {
        "sales@acme-steel.example",
        "orders@city-supply.example",
        "quotes@budget-bars.example",
    }

    level = (await rig.task(tid(8))).output_envelope_json
    assert level is not None and level["status"] == "ok"
    cmp = level["data"]["comparison"]
    assert cmp["recommendation"]["vendor_id"] == "sample-city-supply"  # the only complete bid
    assert cmp["totals"]["sample-city-supply"] == CITY_TOTAL
    assert cmp["scope_gaps"] == {
        "sample-acme-steel": ["L4"],
        "sample-budget-bars": ["L2", "L4"],
        "sample-city-supply": [],
    }
    assert level["data"]["artifact_document_id"]

    risks = (await rig.task(tid(9))).output_envelope_json
    assert risks is not None
    sand = next(r for r in risks["data"]["risks"] if r["line_id"] == "L4")
    assert (sand["level"], sand["slack_days"]) == ("critical", -1)  # needed 10 Dec, 5-day lead
    assert any("critical" in w for w in risks["warnings"])

    draft = (await rig.task(tid(10))).output_envelope_json
    assert draft is not None and draft["data"]["amount_inr"] == CITY_TOTAL
    assert draft["data"]["first_time_vendor"] is True

    # 3. A first PO to this vendor above the PM limit needs the PM, then finance, in that order.
    assert (await rig.task(tid(11))).status == "awaiting_approval"
    steps = await pending(sessions)
    assert [(a.required_role, a.amount_inr) for a in steps] == [
        ("project_manager", CITY_TOTAL),
        ("finance", CITY_TOTAL),
    ]
    await approvals.decide(steps[0].id, PM, approve=True, channel="web")
    await settle(rig)
    assert (await rig.task(tid(11))).status == "awaiting_approval"  # still waiting for finance
    await approvals.decide(steps[1].id, FINANCE, approve=True, channel="web")
    await settle(rig)

    assert await rig.job_status() == "done"
    po = (await rig.task(tid(11))).output_envelope_json
    assert po is not None and po["data"]["status"] == "issued" and po["data"]["emailed"] is True
    assert len(rig.mail.sent()) == 4  # three RFQs and the PO, each exactly once
    assert not await rig.events("task_failed")


class _Deferred:
    """status_qa is not part of this flow; it needs an event reader only when it runs."""

    async def read(self, **_: Any) -> list[Any]:
        return []
