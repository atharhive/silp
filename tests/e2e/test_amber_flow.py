"""T-E2E-02: a mock Amber runs a whole procurement job over MCP while humans act through REST.

Real pieces: the skills, policy, executor running as a worker, the REST API and the MCP server
over HTTP with API-key auth. Only the model (scripted plan), and the vendors' replies (sample
files uploaded up front) are stand-ins.
"""

import asyncio
import contextlib
from pathlib import Path
from typing import Any

import httpx2
from httpx import ASGITransport, AsyncClient
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from amber_client import AmberReport, run_job
from silp_adapters.artifacts import LocalArtifactStore
from silp_adapters.registry import YamlVendorRegistry
from silp_adapters.vendor_history import StaticVendorHistory
from silp_api.main import create_app
from silp_core.planner import PlanDraft, PlannedTask
from silp_core.skills import SkillRegistry
from silp_db.models import Approval, Event, Job
from silp_services.ratelimit import RateLimiter
from silp_skills.registry import build_registry
from silp_skills.status_qa import StatusQa
from support_app import AppRig

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "data/samples"
HOST = "http://localhost"  # the MCP transport only accepts local host names
MCP_TOOLS = {
    "silp.create_project", "silp.start_job", "silp.get_job", "silp.extract_bom",
    "silp.discover_vendors", "silp.level_bids", "silp.assess_leadtime_risk", "silp.ask",
    "silp.request_action", "silp.get_approval", "silp.list_skills",
}  # fmt: skip


def task(key: str, type_: Any, skill: str, deps: list[str], **inp: Any) -> PlannedTask:
    return PlannedTask(
        key=key, type=type_, skill=skill, description=f"{skill} ({key})", deps=deps, input=inp
    )


QUOTES = (
    ("q_acme", "sample-acme-steel", "Sample — Acme Steel Traders", "acme"),
    ("q_budget", "sample-budget-bars", "Sample — Budget Bars Co", "budget"),
    ("q_city", "sample-city-supply", "Sample — City Building Supply", "city"),
)


def plan(docs: dict[str, str]) -> PlanDraft:
    boq = task(
        "bom", "extract_bom", "bom_extractor", [], project_id="01PROJ", document_id=docs["boq"]
    )
    vendors = task("vendors", "discover_vendors", "vendor_discovery", [],
                   category="TMT bars", location="Pune")  # fmt: skip
    rfq = task("rfq", "custom_skill", "draft_rfq", ["bom", "vendors"],
               project_name="Block A office", delivery_location="Baner, Pune",
               required_by="2027-01-15")  # fmt: skip
    quotes = [
        task(
            key,
            "collect_quotes",
            "parse_quote",
            ["bom", "send"],
            vendor_id=vendor,
            vendor_name=name,
            document_id=docs[doc],
        )
        for key, vendor, name, doc in QUOTES
    ]
    all_quotes = [q[0] for q in QUOTES]
    return PlanDraft(
        tasks=[
            boq,
            vendors,
            rfq,
            task("send", "send_rfq", "send_rfq", ["rfq"]),
            *quotes,
            task("level", "level_bids", "bid_leveler", ["bom", *all_quotes]),
            task(
                "risk",
                "assess_lead_time",
                "leadtime_risk",
                all_quotes,
                required_on_site_date="2027-01-15",
                line_dates={"L4": "2026-12-10"},
            ),
            task(
                "po",
                "create_po",
                "draft_po",
                ["level", "bom", *all_quotes],
                delivery_address="Baner, Pune",
            ),
        ]
    )


async def test_amber_runs_a_job_over_mcp_and_cannot_approve_its_own_requests(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    store = LocalArtifactStore(tmp_path / "art")
    registry_file = YamlVendorRegistry(SAMPLES / "vendors/registry.yaml")
    built = build_registry(
        artifacts=store,
        vendors=registry_file,
        history=StaticVendorHistory(),
        events=_NoEvents(),
        vendor_emails=registry_file.emails(),
    )
    docs = {"boq": await store.put("boq.csv", (SAMPLES / "boqs/office_block_boq.csv").read_bytes())}
    for key, name in (
        ("acme", "acme_steel.xlsx"),
        ("budget", "budget_bars.pdf"),
        ("city", "city_supply.xlsx"),
    ):
        docs[key] = await store.put(name, (SAMPLES / "quotes" / name).read_bytes())

    r = AppRig(sessions, tmp_path, list(built), [plan(docs)])
    r.app.artifacts = store  # the plan refers to the documents staged in this store
    reregister_status_qa(r.rig.registry, r)
    pm_key = (await r.auth.create_api_key("Priya", "project_manager"))[1]
    fin_key = (await r.auth.create_api_key("Meena", "finance"))[1]
    amber_id, amber_key = await r.auth.create_api_key("Amber", "service")

    web = create_app(r.app, r.admin, RateLimiter(r.rig.clock, limit=100_000))
    stop = asyncio.Event()
    async with (
        web.router.lifespan_context(web),
        AsyncClient(transport=ASGITransport(app=web), base_url=HOST) as rest,
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=web), base_url=HOST, headers={"X-API-Key": amber_key}
        ) as amber_http,
    ):
        worker = asyncio.create_task(r.rig.executor.run(stop, poll_seconds=0.02))
        humans = asyncio.create_task(act_as_humans(rest, pm_key, fin_key, stop))
        refusals: list[int] = []

        async def waiting(report: AmberReport) -> None:
            for approval_id in report.approval_ids:  # Amber tries to approve for itself
                res = await rest.post(
                    f"/api/v1/approvals/{approval_id}/decide",
                    json={"approve": True},
                    headers={"X-API-Key": amber_key},
                )
                refusals.append(res.status_code)
            await asyncio.sleep(0.05)

        try:
            async with Client(streamable_http_client(f"{HOST}/mcp", http_client=amber_http)) as mcp:
                report = await asyncio.wait_for(
                    run_job(
                        mcp,
                        "01PROJ",
                        "Procure TMT bars, cement, wire and sand for Block A",
                        waiting_on_humans=waiting,
                        poll_seconds=0.05,
                    ),
                    timeout=60,
                )
        finally:
            stop.set()
            await asyncio.gather(worker, humans)

    assert set(report.tools) == MCP_TOOLS
    assert report.status == "done"
    assert report.recommendation is not None
    assert report.recommendation["vendor_id"] == "sample-city-supply"
    assert report.po_amount_inr == 3_142_146.0
    assert refusals and set(refusals) == {403}  # the service role can never approve
    assert report.answer  # status_qa answered from the job's own events

    mails = r.rig.mail.sent()
    assert (
        len(mails) == 4
        and sum(m["subject"].startswith("Request for quotation") for m in mails) == 3
    )
    async with sessions() as s:
        approvals = (await s.scalars(select(Approval).order_by(Approval.created_at))).all()
        decided = (await s.scalars(select(Event).where(Event.type == "approval_decided"))).all()
        job = (await s.scalars(select(Job))).one()
    assert [(a.action, a.required_role, a.status) for a in approvals] == [
        ("send_rfq", "project_manager", "approved"),
        ("issue_po", "project_manager", "approved"),  # a first-time vendor needs the PM,
        ("issue_po", "finance", "approved"),  # then finance for the amount
    ]
    assert amber_id not in {a.decided_by for a in approvals}
    assert all(e.actor != amber_id for e in decided) and len(decided) == 3
    assert job.status == "done"


async def act_as_humans(rest: AsyncClient, pm_key: str, fin_key: str, stop: asyncio.Event) -> None:
    """Project manager and finance doing their jobs: confirm plans, decide what they may."""
    while not stop.is_set():
        pm = {"X-API-Key": pm_key}
        for job in (
            await rest.get("/api/v1/jobs", params={"project_id": "01PROJ"}, headers=pm)
        ).json():
            if job["status"] == "plan_review":
                await rest.post(f"/api/v1/jobs/{job['id']}/confirm-plan", json={}, headers=pm)
        for key in (pm_key, fin_key):  # whoever can decide a step does; the server enforces order
            hdr = {"X-API-Key": key}
            for a in (
                await rest.get("/api/v1/approvals", params={"mine": "true"}, headers=hdr)
            ).json():
                await rest.post(
                    f"/api/v1/approvals/{a['id']}/decide", json={"approve": True}, headers=hdr
                )
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=0.05)


def reregister_status_qa(registry: SkillRegistry, r: AppRig) -> None:
    registry.register(StatusQa(r.rig.store, None))


class _NoEvents:
    async def read(self, **_: Any) -> list[Any]:
        return []
