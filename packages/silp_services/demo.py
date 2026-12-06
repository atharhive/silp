"""A ready-made demo: the sample bill of quantities taken through the real pipeline.

No model is involved. The plan is scripted; every step runs the real skill on the sample files in
`data/samples`, the real policy decides who approves, and the outbox receives the real RFQ mails.
It stops where a person has to act: the purchase order waits for approval.
"""

import asyncio
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from ulid import ULID

from silp_core.clock import SimClock
from silp_core.events import NewEvent
from silp_core.policy import Actor
from silp_db.models import Approval, Project
from silp_forge.reference import REFERENCE
from silp_services.runtime import Runtime

PROJECT_NAME = "Block A office (demo)"
SAMPLES = Path("data/samples")
REQUEST = "Need 40 MT TMT bars and the rest of the office-block BOQ delivered to Baner by 15 Jan"
QUOTES = (
    ("sample-acme-steel", "Sample — Acme Steel Traders", "acme_steel.xlsx"),
    ("sample-budget-bars", "Sample — Budget Bars Co", "budget_bars.pdf"),
    ("sample-city-supply", "Sample — City Building Supply", "city_supply.xlsx"),
)


WORDS = {
    "bom_extractor": "Read the bill of quantities",
    "vendor_discovery": "Find TMT vendors near Pune",
    "draft_rfq": "Draft the request for quotation",
    "send_rfq": "Send the RFQ to vendors",
    "bid_leveler": "Compare the bids",
    "leadtime_risk": "Check lead times against the site date",
    "draft_po": "Draft the purchase order",
    "issue_po": "Issue the purchase order",
}


def _plan(project_id: str, boq: str, quote_docs: list[str]) -> list[dict[str, Any]]:
    ids = [str(ULID()) for _ in range(11)]

    def task(n: int, skill: str, deps: list[int], **inp: Any) -> dict[str, Any]:
        return {
            "id": ids[n - 1], "type": "custom_skill", "skill": skill,
            "description": WORDS[skill] if skill != "parse_quote" else f"Read {inp['vendor_name']}",
            "deps": [ids[d - 1] for d in deps], "input": inp,
        }  # fmt: skip

    return [
        task(1, "bom_extractor", [], project_id=project_id, document_id=boq),
        task(2, "vendor_discovery", [], category="TMT bars", location="Pune"),
        task(3, "draft_rfq", [1, 2], project_name="Block A office",
             delivery_location="Baner, Pune", required_by="2027-01-15"),
        task(4, "send_rfq", [3]),
        *[
            task(5 + i, "parse_quote", [1, 4], vendor_id=v, vendor_name=name,
                 document_id=quote_docs[i])
            for i, (v, name, _) in enumerate(QUOTES)
        ],
        task(8, "bid_leveler", [1, 5, 6, 7]),
        task(9, "leadtime_risk", [5, 6, 7], required_on_site_date="2027-01-15",
             line_dates={"L4": "2026-12-10"}),
        task(10, "draft_po", [8, 1, 5, 6, 7], delivery_address="Baner, Pune"),
        task(11, "issue_po", [10]),
    ]  # fmt: skip


async def _settle(rt: Runtime) -> None:
    for _ in range(40):
        if await rt.executor.tick() == 0:
            return
        if isinstance(rt.clock, SimClock):
            rt.clock.jump_to(rt.clock.now() + timedelta(minutes=10))


async def seed_demo(rt: Runtime) -> dict[str, str]:
    """Create the demo project and job, run it to the purchase-order approval, return the ids."""
    async with rt.sessions() as s:
        if await s.scalar(select(Project.id).where(Project.name == PROJECT_NAME)):
            raise RuntimeError("the demo data is already there; use a fresh database")
    _, secret = await rt.app.auth.create_api_key("Demo admin", "admin")
    admin = await rt.app.auth.authenticate(secret)
    project = await rt.app.create_project(admin, PROJECT_NAME, "Baner, Pune")

    async def upload(name: str, path: Path) -> str:
        data = await asyncio.to_thread(path.read_bytes)
        doc = await rt.app.upload_document(admin, project["id"], name, data)
        return str(doc["id"])

    boq = await upload("boq.csv", SAMPLES / "boqs/office_block_boq.csv")
    quote_docs = [await upload(f, SAMPLES / "quotes" / f) for *_, f in QUOTES]
    job_id, trace = str(ULID()), str(ULID())
    for event in (
        NewEvent("job_created", admin.user_id, trace, {
            "project_id": project["id"], "requester_id": admin.user_id,
            "channel": "web", "text": REQUEST}, job_id=job_id),
        NewEvent("plan_created", "demo", trace,
                 {"tasks": _plan(project["id"], boq, quote_docs)}, job_id=job_id),
        NewEvent("job_status_changed", "demo", trace, {"status": "running"}, job_id=job_id),
    ):  # fmt: skip
        await rt.store.append(event)

    await _settle(rt)  # up to the RFQ, which needs a project manager
    pm = Actor(admin.user_id, "project_manager")
    async with rt.sessions() as s:
        rfq = (
            await s.scalars(
                select(Approval).where(Approval.job_id == job_id, Approval.status == "pending")
            )
        ).first()
    if rfq is not None:
        await rt.approvals.decide(rfq.id, pm, approve=True, channel="web")
    await rt.forge.submit(admin, REFERENCE)  # one invented skill waiting in the gallery
    await _settle(rt)  # quotes, levelling, lead-time risk, PO draft: then the PO waits for people
    return {"project_id": project["id"], "job_id": job_id, "admin_key": secret}
