"""PRD security tests: T-API-01 (auth everywhere), T-SEC-01 (project isolation), T-SSE-01."""

import asyncio
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from silp_core.planner import PlanDraft, PlannedTask
from silp_db.models import Project, ProjectMember
from support_app import AppRig
from support_skills import EchoSkill

OPEN = {"/healthz", "/readyz", "/api/v1/healthz", "/api/v1/readyz"}
OPEN_ROUTES = {("GET", "/api/v1/register")}  # says only whether demo registration is on


def plan_of(*keys: str) -> PlanDraft:
    return PlanDraft(
        tasks=[
            PlannedTask(key=k, type="custom_skill", skill="echo", description=f"do {k}")
            for k in keys
        ]
    )


async def test_every_endpoint_requires_a_key_except_the_health_checks(  # T-API-01
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")])
    r.app.sim_mode = True  # include the simulation route in the walk
    async with r.client() as c:
        spec = (await c.get("/openapi.json")).json()
        seen = []
        for path, methods in spec["paths"].items():
            for method in methods:
                url = path.replace("{", "x").replace("}", "")  # fill path parameters
                res = await c.request(method.upper(), url)
                seen.append((method.upper(), path, res.status_code))
        unauthenticated = [
            (m, p)
            for m, p, code in seen
            if code != 401 and p not in OPEN and (m, p) not in OPEN_ROUTES
        ]
    assert unauthenticated == []
    assert len(seen) > 25  # the walk really covered the API
    assert {(m, p) for m, p, code in seen if code != 401 and p not in OPEN} <= OPEN_ROUTES


async def test_a_site_engineer_sees_nothing_of_another_project(  # T-SEC-01
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")], [plan_of("a"), plan_of("b")])
    now = r.rig.clock.now()
    eng_id = await r.auth.create_user("Ravi", "site_engineer")
    async with sessions() as s, s.begin():
        s.add(
            Project(id="01PROJB", name="Secret B", location="Delhi", created_at=now, updated_at=now)
        )
        s.add(
            ProjectMember(
                id="01MEMBER", project_id="01PROJ", user_id=eng_id, created_at=now, updated_at=now
            )
        )
    _, secret = await r.auth.create_api_key("Ravi", "site_engineer", user_id=eng_id)
    eng = {"X-API-Key": secret}
    pm = await r.principal("project_manager")
    job_a = await r.app.start_job(pm, "01PROJ", "Need cement for A")
    job_b = await r.app.start_job(pm, "01PROJB", "Need steel for B")
    doc_b = await r.app.upload_document(pm, "01PROJB", "boq.csv", b"a,b\n1,2\n")

    async with r.client() as c:
        mine = (await c.get("/api/v1/projects", headers=eng)).json()
        assert [p["id"] for p in mine] == ["01PROJ"]
        assert (await c.get("/api/v1/jobs/" + job_a["id"], headers=eng)).status_code == 200
        hidden = [
            await c.get("/api/v1/projects/01PROJB", headers=eng),
            await c.get(f"/api/v1/jobs/{job_b['id']}", headers=eng),
            await c.get(f"/api/v1/jobs/{job_b['id']}/events", headers=eng),
            await c.get("/api/v1/jobs", params={"project_id": "01PROJB"}, headers=eng),
            await c.get(f"/api/v1/artifacts/{doc_b['id']}", headers=eng),
            await c.post("/api/v1/jobs", json={"project_id": "01PROJB", "text": "x"}, headers=eng),
            await c.post(
                "/api/v1/documents",
                data={"project_id": "01PROJB"},
                files={"file": ("a.csv", b"a,b\n", "text/csv")},
                headers=eng,
            ),
        ]
        assert [h.status_code for h in hidden] == [404] * len(hidden)
        # a project that does not exist looks exactly like one the engineer may not see
        nowhere = await c.get("/api/v1/projects/01NOPE", headers=eng)
        assert nowhere.json()["detail"].replace("01NOPE", "01PROJB") == hidden[0].json()["detail"]

    who = await r.auth.authenticate(secret)
    streamed = [e async for e in r.app.stream_events(who, 0, poll_seconds=0.01, max_events=3)]
    assert {e["job_id"] for e in streamed} == {job_a["id"]}  # only A's events reach the engineer
    assert job_b["id"] not in {e["job_id"] for e in streamed}


async def test_streamed_events_arrive_in_order_with_increasing_sequence_numbers(  # T-SSE-01
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")], [plan_of("a", "b"), plan_of("c")])
    pm = await r.principal("project_manager")
    await r.app.start_job(pm, "01PROJ", "go")
    await r.rig.drain()
    got = [e async for e in r.app.stream_events(pm, 0, poll_seconds=0.01, max_events=12)]
    seqs = [e["seq"] for e in got]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs) >= 12
    live = r.app.stream_events(pm, await r.app.latest_seq(), poll_seconds=0.01, max_events=1)
    waiter = asyncio.create_task(anext(live))
    await asyncio.sleep(0.05)
    assert not waiter.done()  # nothing new yet, so it waits instead of replaying history
    await r.app.start_job(pm, "01PROJ", "second")
    assert (await asyncio.wait_for(waiter, timeout=2))["seq"] > seqs[-1]
