"""SilpApp: permissions, project scope, uploads, ad hoc skills and requested actions."""

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from silp_adapters.vendor_history import StaticVendorHistory
from silp_core.errors import (
    AuthError,
    Conflict,
    InvalidRequest,
    NotFound,
    PermissionDenied,
)
from silp_core.planner import PlanDraft, PlannedTask
from silp_db.models import ApiKey
from silp_services.auth import hash_secret
from silp_skills.po_manager import DraftPo, IssuePo
from support import JOB, create_job
from support_app import AppRig
from support_skills import CannedSkill, EchoSkill, Payload


def plan_of(*keys: str) -> PlanDraft:
    return PlanDraft(
        tasks=[
            PlannedTask(key=k, type="custom_skill", skill="echo", description=f"do {k}")
            for k in keys
        ]
    )


async def test_secrets_are_stored_hashed_and_revocation_works(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")])
    key_id, secret = await r.secret_for("project_manager")
    async with sessions() as s:
        key = (await s.scalars(select(ApiKey).where(ApiKey.id == key_id))).one()
    assert key.hash == hash_secret(secret) and secret not in key.hash
    assert (await r.auth.authenticate(secret)).role == "project_manager"
    await r.auth.revoke(key_id)
    with pytest.raises(AuthError, match="revoked"):
        await r.auth.authenticate(secret)
    for bad in (None, "", "silp_nope"):
        with pytest.raises(AuthError):
            await r.auth.authenticate(bad)


async def test_only_permitted_roles_create_projects_and_creators_can_see_them(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")])
    pm, viewer = await r.principal("project_manager"), await r.principal("viewer")
    with pytest.raises(PermissionDenied):
        await r.app.create_project(viewer, "X", "Pune")
    with pytest.raises(InvalidRequest):
        await r.app.create_project(pm, "  ", "Pune")
    made = await r.app.create_project(pm, "Tower B", "Mumbai")
    assert (await r.app.get_project(pm, made["id"]))["name"] == "Tower B"
    assert made["id"] in {p["id"] for p in await r.app.list_projects(pm)}


async def test_a_site_engineer_only_sees_projects_they_belong_to(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")])
    eng = await r.principal("site_engineer")
    with pytest.raises(NotFound):  # not "forbidden": that would confirm the project exists
        await r.app.get_project(eng, "01PROJ")
    assert await r.app.list_projects(eng) == []


async def test_a_key_scoped_to_another_project_cannot_even_tell_this_one_exists(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")])
    scoped = await r.principal("service", scope=("01OTHER",))
    with pytest.raises(NotFound):
        await r.app.get_project(scoped, "01PROJ")
    open_key = await r.principal("service")
    assert (await r.app.get_project(open_key, "01PROJ"))["id"] == "01PROJ"


async def test_starting_a_job_plans_it_and_returns_the_tasks(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")], [plan_of("a", "b")])
    pm = await r.principal("project_manager")
    job = await r.app.start_job(pm, "01PROJ", "Need 40 MT TMT bars")
    assert job["status"] == "running" and len(job["tasks"]) == 2
    assert job["plan"]["status"] == "ok"
    with pytest.raises(InvalidRequest):
        await r.app.start_job(pm, "01PROJ", "   ")
    with pytest.raises(InvalidRequest) as big:
        await r.app.start_job(pm, "01PROJ", "x" * 10_001)
    assert big.value.status == 413
    viewer = await r.principal("viewer")
    with pytest.raises(PermissionDenied):
        await r.app.start_job(viewer, "01PROJ", "hello")


async def test_pausing_needs_permission_and_the_right_state(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")], [plan_of("a")])
    pm, viewer = await r.principal("project_manager"), await r.principal("viewer")
    job = await r.app.start_job(pm, "01PROJ", "go")
    with pytest.raises(PermissionDenied):
        await r.app.set_job_paused(viewer, job["id"], paused=True)
    assert (await r.app.set_job_paused(pm, job["id"], paused=True))["status"] == "paused"
    with pytest.raises(Conflict):
        await r.app.set_job_paused(pm, job["id"], paused=True)
    assert await r.rig.executor.tick() == 0  # paused jobs are not run
    assert (await r.app.set_job_paused(pm, job["id"], paused=False))["status"] == "running"
    assert await r.rig.executor.tick() == 1


async def test_uploads_check_size_type_and_content(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")])
    pm, viewer = await r.principal("project_manager"), await r.principal("viewer")
    doc = await r.app.upload_document(pm, "01PROJ", "boq.csv", b"item,qty\ntmt,40\n")
    assert doc["kind"] == "csv"
    name, mime, data = await r.app.get_artifact(pm, doc["id"])
    assert (name, mime, data) == ("boq.csv", "text/csv", b"item,qty\ntmt,40\n")
    with pytest.raises(PermissionDenied):
        await r.app.upload_document(viewer, "01PROJ", "boq.csv", b"a,b\n")
    cases: list[tuple[str, bytes, int]] = [
        ("boq.pdf", b"not a pdf", 415),  # extension lies about the content
        ("boq.xlsx", b"PK\x03\x04junk", 415),
        ("virus.exe", b"MZ", 415),
        ("empty.csv", b"", 422),
        ("big.csv", b"a" * (20 * 1024 * 1024 + 1), 413),
    ]
    for filename, content, status in cases:
        with pytest.raises(InvalidRequest) as exc:
            await r.app.upload_document(pm, "01PROJ", filename, content)
        assert exc.value.status == status, filename


class Irreversible(EchoSkill):
    irreversible = True
    approval_action = "send_rfq"


async def test_a_skill_run_directly_returns_a_checked_envelope_but_never_acts(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo"), Irreversible("send_rfq")])
    pm = await r.principal("project_manager")
    env = await r.app.run_skill(pm, "echo", {"value": "hi"})
    assert env["data"]["value"] == "hi" and env["claims"] and env["citations"]
    with pytest.raises(PermissionDenied, match="irreversible"):
        await r.app.run_skill(pm, "send_rfq", {})
    with pytest.raises(InvalidRequest):
        await r.app.run_skill(pm, "echo", {"value": 3, "bogus": 1})
    with pytest.raises(NotFound):
        await r.app.run_skill(pm, "ghost", {})
    assert Payload().value == "x"


BOM = {"items": [{"line_id": "L1", "description": "TMT bars", "quantity": 40.0, "unit": "mt"}]}
QUOTE = {
    "quote": {
        "vendor_id": "A",
        "vendor_name": "Sample — Acme Steel",
        "items": [{"line_id": "L1", "unit_price": 1, "unit": "mt", "lead_time_days": 7}],
    }
}
LEVEL = {
    "comparison": {
        "rows": [
            {
                "line_id": "L1",
                "per_vendor": {
                    "A": {"landed_unit_cost": 15000.0, "landed_total": 600000.0, "gaps": []}
                },
            }
        ],
        "recommendation": {"vendor_id": "A", "rationale": "x"},
        "totals": {"A": 600000.0},
    }
}


async def drafted_job(r: AppRig) -> None:
    ids = {"b": "01TASKBOM", "q": "01TASKQUO", "l": "01TASKLEV", "d": "01TASKDRA"}

    def task(k: str, skill: str, deps: list[str], **inp: Any) -> dict[str, Any]:
        return {"id": ids[k], "type": "custom_skill", "skill": skill,
                "deps": [ids[d] for d in deps], "input": inp}  # fmt: skip

    await create_job(
        r.rig.store,
        [
            task("b", "bom_extractor", []),
            task("q", "parse_quote", []),
            task("l", "bid_leveler", ["b", "q"]),
            task("d", "draft_po", ["l", "b", "q"], delivery_address="Baner, Pune"),
        ],
    )
    await r.rig.drain()


def po_skills() -> list[Any]:
    return [
        CannedSkill("bom_extractor", BOM),
        CannedSkill("parse_quote", QUOTE),
        CannedSkill("bid_leveler", LEVEL),
        DraftPo(StaticVendorHistory({"A"})),
        IssuePo({"A": "orders@acme.example"}),
    ]


async def test_a_requested_po_waits_for_the_right_human_and_then_goes_out_once(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, po_skills())
    pm = await r.principal("project_manager")
    finance = await r.principal("finance")
    viewer = await r.principal("viewer")
    svc = await r.principal("service")
    with pytest.raises(NotFound):
        await r.app.request_action(svc, JOB, "issue_po")  # no such job yet
    await drafted_job(r)
    with pytest.raises(PermissionDenied):
        await r.app.request_action(viewer, JOB, "issue_po")
    with pytest.raises(InvalidRequest):
        await r.app.request_action(svc, JOB, "delete_everything")

    asked = await r.app.request_action(svc, JOB, "issue_po")
    assert asked["status"] == "awaiting_approval" and len(asked["approval_ids"]) == 1
    again = await r.app.request_action(svc, JOB, "issue_po")  # asking twice must not duplicate
    assert again["task_id"] == asked["task_id"] and again["approval_ids"] == asked["approval_ids"]
    for _ in range(3):
        await r.rig.executor.tick()
    assert r.rig.mail.sent() == []  # asking never executes

    (approval_id,) = asked["approval_ids"]
    with pytest.raises(PermissionDenied):  # 6 lakh is above the project manager's limit
        await r.app.decide_approval(pm, approval_id, approve=True)
    mine = await r.app.list_approvals(finance, mine=True)
    assert approval_id in {a["id"] for a in mine}
    assert approval_id not in {a["id"] for a in await r.app.list_approvals(pm, mine=True)}
    done = await r.app.decide_approval(finance, approval_id, approve=True)
    assert done["status"] == "approved"
    with pytest.raises(Conflict):
        await r.app.decide_approval(finance, approval_id, approve=True)
    for _ in range(3):
        await r.rig.executor.tick()
    assert len(r.rig.mail.sent()) == 1
    with pytest.raises(Conflict, match="already happened"):
        await r.app.request_action(svc, JOB, "issue_po")


async def test_a_skill_run_on_a_job_sees_that_jobs_finished_results(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    from support import T1
    from support_rig import tasks_of
    from support_skills import ReadsUpstreamSkill

    r = AppRig(sessions, tmp_path, [EchoSkill("producer"), ReadsUpstreamSkill("consumer")])
    await create_job(r.rig.store, tasks_of((T1, "producer", [])))
    await r.rig.drain()
    pm = await r.principal("project_manager")
    seen = await r.app.run_skill(pm, "consumer", {}, JOB)
    assert seen["data"]["value"] == "x"  # the producer's value reached it
    alone = await r.app.run_skill(pm, "consumer", {})
    assert alone["data"]["value"] == "none"  # without a job there is nothing upstream
    scoped = await r.principal("service", scope=("01OTHER",))
    with pytest.raises(NotFound):
        await r.app.run_skill(scoped, "consumer", {}, JOB)
