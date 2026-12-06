"""The Command Center's read models and admin actions, through real HTTP."""

import io
from datetime import timedelta
from pathlib import Path
from typing import Any

import openpyxl
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from test_app import BOM, LEVEL, QUOTE, drafted_job

from silp_adapters.vendor_history import StaticVendorHistory
from silp_core.events import NewEvent, StoredEvent
from silp_core.policy import PolicyEngine
from silp_db.models import ModelCall, Project, Task
from silp_services.console import _alert_for
from silp_skills.po_manager import DraftPo, IssuePo
from support import JOB, START
from support_app import AppRig
from support_skills import CannedSkill, EchoSkill


def skills() -> list[Any]:
    return [
        EchoSkill("echo"),
        CannedSkill("bom_extractor", BOM),
        CannedSkill("parse_quote", QUOTE),
        CannedSkill("bid_leveler", LEVEL),
        DraftPo(StaticVendorHistory({"A"})),
        IssuePo({"A": "orders@acme.example"}),
    ]


async def keys(r: AppRig, *roles: str) -> list[dict[str, str]]:
    return [{"X-API-Key": (await r.auth.create_api_key(x, x))[1]} for x in roles]  # type: ignore[arg-type]


async def second_project(r: AppRig, project_id: str = "01OTHER") -> None:
    now = r.rig.clock.now()
    async with r.rig.sessions() as s, s.begin():
        s.add(
            Project(
                id=project_id, name="Tower B", location="Mumbai", created_at=now, updated_at=now
            )
        )


def stored(type_: str, payload: dict[str, Any], seq: int = 1) -> StoredEvent:
    return StoredEvent(seq, "01E", type_, "u", "01T", payload, "01JOB", None, START, START)


# ---- overview --------------------------------------------------------------------------------


async def test_overview_lists_active_jobs_my_approvals_and_todays_spend(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, skills())
    await drafted_job(r)
    await r.app.request_action(await r.principal("service"), JOB, "issue_po")
    now = r.rig.clock.now()
    async with sessions() as s, s.begin():
        task = (await s.scalars(select(Task.id).limit(1))).one()
        for cost, when in ((2.5, now), (4.0, now - timedelta(days=2))):
            s.add(
                ModelCall(
                    id=f"01CALL{cost}".replace(".", "")[:26], trace_id="01T", job_id=JOB,
                    task_id=task, model="m", provider="openrouter", prompt_tokens=1,
                    completion_tokens=1, cost_usd=0.03, cost_inr=cost, latency_ms=900, ok=True,
                    created_at=when, updated_at=when,
                )
            )  # fmt: skip
    pm, fin = await r.principal("project_manager"), await r.principal("finance")
    pm_view = await r.console.overview(pm)
    assert [j["id"] for j in pm_view["active_jobs"]] == [JOB]
    assert pm_view["active_jobs"][0]["tasks_total"] == 5  # four drafted steps plus the requested PO
    assert pm_view["spend_today_inr"] == 2.5  # yesterday's calls are not today's spend
    assert pm_view["approvals_mine"] == []  # a PM cannot decide a 6 lakh PO
    fin_view = await r.console.overview(fin)
    assert [a["required_role"] for a in fin_view["approvals_mine"]] == ["finance"]
    assert fin_view["approvals_mine"][0]["project_id"] == "01PROJ"  # so the page can filter by it


def test_alerts_are_plain_and_only_for_things_a_person_should_see() -> None:
    risky = {"skill": "leadtime_risk", "data": {"risks": [{"level": "high"}, {"level": "low"}]}}
    done = {"status": "done", "output_envelope": risky}
    assert _alert_for(stored("task_status_changed", done)) == {
        "seq": 1, "ts": START.isoformat(), "job_id": "01JOB",
        "severity": "warning", "title": "1 lead-time risk (high)",
    }  # fmt: skip
    critical = {"skill": "x", "data": {"risks": [{"level": "critical"}, {"level": "high"}]}}
    alert = _alert_for(
        stored("task_status_changed", {"status": "done", "output_envelope": critical})
    )
    assert (
        alert and alert["severity"] == "danger" and alert["title"] == "2 lead-time risks (critical)"
    )
    handoff = _alert_for(stored("handoff_requested", {"question": "Which brand?"}))
    assert handoff and handoff["severity"] == "attention" and handoff["title"] == "Which brand?"
    failed = _alert_for(stored("job_status_changed", {"status": "failed"}))
    assert failed and failed["severity"] == "danger"
    delay = {"skill": "check_delays", "warnings": ["PO-7 is 3 days late"]}
    late = _alert_for(stored("task_status_changed", {"status": "done", "output_envelope": delay}))
    assert late and late["title"] == "PO-7 is 3 days late"
    quiet = {"skill": "leadtime_risk", "data": {"risks": [{"level": "low"}]}}
    assert (
        _alert_for(stored("task_status_changed", {"status": "done", "output_envelope": quiet}))
        is None
    )
    assert _alert_for(stored("job_status_changed", {"status": "running"})) is None


# ---- audit -----------------------------------------------------------------------------------


async def test_the_audit_log_is_newest_first_filterable_and_pageable(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, skills())
    await drafted_job(r)
    admin = await r.principal("admin")
    log = await r.console.audit(admin, limit=1000)
    seqs = [e["seq"] for e in log]
    assert seqs == sorted(seqs, reverse=True) and log[-1]["type"] == "job_created"
    only = await r.console.audit(admin, type="job_created")
    assert [e["type"] for e in only] == ["job_created"]
    assert only[0]["project_id"] == "01PROJ"  # so a page can follow the project switcher
    page1 = await r.console.audit(admin, limit=3)
    page2 = await r.console.audit(admin, limit=3, before_seq=page1[-1]["seq"])
    assert [e["seq"] for e in page1 + page2] == seqs[:6]  # no gap, no repeat
    assert await r.console.audit(admin, job_id="01NOSUCHJOB") == []


async def test_the_audit_log_shows_only_what_the_caller_may_see(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, skills())
    await drafted_job(r)
    await r.rig.store.append(NewEvent("user_created", "root", "01T", {"user_id": "u9"}))  # system
    admin, pm = await r.principal("admin"), await r.principal("project_manager")
    scoped = await r.principal("project_manager", scope=("01OTHER",))
    engineer = await r.principal("site_engineer")  # not a member of 01PROJ
    assert "user_created" in {e["type"] for e in await r.console.audit(admin, limit=1000)}
    assert "user_created" not in {e["type"] for e in await r.console.audit(pm, limit=1000)}
    assert await r.console.audit(scoped, limit=1000) == []
    assert await r.console.audit(engineer, limit=1000) == []
    scoped_admin = await r.principal("admin", scope=("01OTHER",))
    assert (
        await r.console.audit(scoped_admin, limit=1000) == []
    )  # a restricted key stays restricted


async def test_the_audit_log_exports_as_csv(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, skills())
    await drafted_job(r)
    (admin,) = await keys(r, "admin")
    async with r.client() as c:
        res = await c.get("/api/v1/audit.csv", params={"type": "job_created"}, headers=admin)
        assert res.status_code == 200 and res.headers["content-type"].startswith("text/csv")
        assert res.headers["content-disposition"] == "attachment; filename=silp-audit.csv"
        lines = res.text.strip().split("\n")
        assert lines[0] == "seq,time,type,actor,job_id,task_id,payload" and len(lines) == 2
        assert (await c.get("/api/v1/audit.csv")).status_code == 401


# ---- files and bids --------------------------------------------------------------------------


async def test_files_are_versioned_scoped_and_previewable(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, skills())
    await second_project(r)
    pm, eng = await r.principal("project_manager"), await r.principal("site_engineer")
    csv1, csv2 = b"item,qty\ntmt,40\n", b"item,qty\ntmt,45\n"
    first = await r.app.upload_document(pm, "01PROJ", "boq.csv", csv1)
    second = await r.app.upload_document(pm, "01PROJ", "boq.csv", csv2)
    other = await r.app.upload_document(pm, "01OTHER", "boq.csv", csv1)
    docs = await r.console.documents(pm)
    assert [(d["id"], d["version"]) for d in docs] == [
        (other["id"], 1), (second["id"], 2), (first["id"], 1),
    ]  # fmt: skip
    assert [d["id"] for d in await r.console.documents(pm, "01PROJ")] == [second["id"], first["id"]]
    scoped = await r.principal("project_manager", scope=("01OTHER",))
    assert [d["id"] for d in await r.console.documents(scoped)] == [other["id"]]
    assert await r.console.documents(eng) == []  # not on any project
    preview = await r.console.preview(pm, second["id"])
    assert preview["rows"] == [["tmt", "45"]] and preview["columns"] == ["item", "qty"]


async def test_the_bid_comparison_is_shaped_for_a_table_and_its_file_is_downloadable(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    sheet = io.BytesIO()
    book = openpyxl.Workbook()
    book.active.append(["vendor", "total"])  # type: ignore[union-attr]
    book.save(sheet)
    r = AppRig(sessions, tmp_path, [s for s in skills() if s.name != "bid_leveler"])
    doc_id = await r.app.artifacts.put("bid-comparison.xlsx", sheet.getvalue())
    comparison = {**LEVEL["comparison"], "ranking": [
        {"vendor_id": "A", "score": 0.9, "complete": True, "reasons": ["lowest landed cost"]}
    ], "scope_gaps": {"A": []}}  # fmt: skip
    r.rig.registry.register(
        CannedSkill("bid_leveler", {"comparison": comparison, "artifact_document_id": doc_id})
    )
    await drafted_job(r)
    pm, fin = await keys(r, "project_manager", "finance")
    async with r.client() as c:
        res = await c.get(f"/api/v1/jobs/{JOB}/bids", headers=pm)
        assert res.status_code == 200, res.text
        bids = res.json()
        assert bids["recommendation"]["vendor_id"] == "A" and bids["artifact_id"] == doc_id
        assert bids["vendors"][0]["total_inr"] == 600000.0 and bids["vendors"][0]["rank"] == 1
        assert bids["claims"] and bids["citations"]  # the evidence travels with the table
        got = await c.get(f"/api/v1/jobs/{JOB}/files/{doc_id}", headers=fin)
        assert got.status_code == 200
        assert openpyxl.load_workbook(io.BytesIO(got.content)).active["A1"].value == "vendor"
        assert got.headers["content-disposition"].endswith("bid-comparison.xlsx")
        stray = await r.app.artifacts.put("secret.txt", b"x")
        assert (await c.get(f"/api/v1/jobs/{JOB}/files/{stray}", headers=pm)).status_code == 404
        assert (await c.get("/api/v1/jobs/01NOPE/bids", headers=pm)).status_code == 404


async def test_a_job_without_a_comparison_says_so(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, skills())
    from support import create_job

    await create_job(
        r.rig.store,
        [
            {
                "id": "01TASKBOM",
                "type": "custom_skill",
                "skill": "bom_extractor",
                "deps": [],
                "input": {},
            }
        ],
    )
    (pm,) = await keys(r, "project_manager")
    async with r.client() as c:
        res = await c.get(f"/api/v1/jobs/{JOB}/bids", headers=pm)
    assert res.status_code == 404 and "no bid comparison" in res.json()["detail"]


# ---- team, policy, costs, clock --------------------------------------------------------------


async def test_only_admins_list_users(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, skills())
    admin, pm = await keys(r, "admin", "project_manager")
    await r.auth.create_user("Ravi", "site_engineer", email="ravi@example.test")
    async with r.client() as c:
        assert (await c.get("/api/v1/admin/users", headers=pm)).status_code == 403
        users = (await c.get("/api/v1/admin/users", headers=admin)).json()
    by_name = {u["name"]: u for u in users}
    assert by_name["Ravi"]["role"] == "site_engineer" and by_name["Ravi"]["active_keys"] == 0
    assert by_name["admin"]["active_keys"] == 1 and by_name["admin"]["telegram_linked"] is False
    assert "hash" not in str(users) and "api_key" not in str(users)


async def test_an_admin_edits_the_limits_and_the_change_is_audited_and_enforced(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, skills())
    await drafted_job(r)
    admin, pm, fin, viewer = await keys(r, "admin", "project_manager", "finance", "viewer")
    body = {"project_manager_limit_inr": 100_000, "finance_limit_inr": 3_000_000,
            "escalation_hours": 12, "first_time_vendor_role": "project_manager"}  # fmt: skip
    async with r.client() as c:
        shown = (await c.get("/api/v1/admin/policies", headers=pm)).json()
        assert shown["limits_inr"]["project_manager"] == 500_000 and shown["can_edit"] is False
        assert (await c.get("/api/v1/admin/policies", headers=viewer)).status_code == 403
        assert (await c.put("/api/v1/admin/policies", json=body, headers=fin)).status_code == 403
        bad = {**body, "project_manager_limit_inr": 4_000_000}
        res = await c.put("/api/v1/admin/policies", json=bad, headers=admin)
        assert res.status_code == 422 and "below the finance limit" in res.json()["detail"]
        low = {**body, "first_time_vendor_role": "viewer"}
        assert (await c.put("/api/v1/admin/policies", json=low, headers=admin)).status_code == 422
        ok = await c.put("/api/v1/admin/policies", json=body, headers=admin)
        assert (
            ok.status_code == 200 and ok.json()["escalation_hours"] == 12 and ok.json()["can_edit"]
        )
        assert "send_rfq" in ok.json()["always_human"]
        asked = await r.app.request_action(await r.principal("service"), JOB, "issue_po")
    assert asked["approvals"] if "approvals" in asked else asked["approval_ids"]
    log = await r.console.audit(await r.principal("admin"), type="policy_updated")
    assert log[0]["payload"]["before"]["limits_inr"]["project_manager"] == 500_000
    assert log[0]["payload"]["after"]["limits_inr"]["project_manager"] == 100_000
    assert isinstance(r.app.policy, PolicyEngine) and r.app.policy.limits["finance"] == 3_000_000


async def test_costs_break_down_by_provider_job_skill_and_latency(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, skills())
    await drafted_job(r)
    now = r.rig.clock.now()
    async with sessions() as s, s.begin():
        task = (await s.scalars(select(Task).where(Task.skill == "bom_extractor"))).one()
        for n, (provider, inr, ms, job_id, task_id) in enumerate(
            [("openrouter", 3.0, 800, JOB, task.id), ("openrouter", 1.0, 1200, JOB, None),
             ("ollama", 0.0, 3000, JOB, task.id), ("openrouter", 9.0, 500, None, None)]
        ):  # fmt: skip
            s.add(
                ModelCall(
                    id=f"01CALL{n:020d}", trace_id="01T", job_id=job_id, task_id=task_id,
                    model=f"{provider}/m", provider=provider, prompt_tokens=10,
                    completion_tokens=5, cost_usd=inr / 85, cost_inr=inr, latency_ms=ms,
                    ok=n != 1, created_at=now, updated_at=now,
                )
            )  # fmt: skip
    admin, pm = await r.principal("admin"), await r.principal("project_manager")
    costs = await r.console.costs(admin)
    modes = {p["provider"]: (p["mode"], p["calls"]) for p in costs["by_provider"]}
    assert modes == {"openrouter": ("cloud", 3), "ollama": ("offline", 1)}
    assert costs["by_job"][0] == {"key": JOB, "cost_inr": 4.0}
    assert {"key": "bom_extractor", "cost_inr": 3.0} in costs["by_skill"]
    assert costs["failed_calls"] == 1 and costs["latency_ms"]["p50"] == 1000.0
    assert costs["total_inr"] == 13.0 and costs["calls"] == 4  # the original totals still hold
    pm_costs = await r.console.costs(pm)
    assert pm_costs["total_inr"] == 13.0  # the base total is global, the breakdown is not
    scoped = await r.principal("project_manager", scope=("01OTHER",))
    assert (await r.console.costs(scoped))["by_job"] == []  # another project's spend stays hidden


async def test_the_clock_endpoint_reports_the_mode(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, skills())
    (viewer,) = await keys(r, "viewer")
    async with r.client() as c:
        body = (await c.get("/api/v1/clock", headers=viewer)).json()
    assert body["sim_mode"] is False and body["speed"] == 1.0 and body["now"]
