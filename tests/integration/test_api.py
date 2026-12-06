"""The REST API over real HTTP semantics: auth, problem+json, limits, uploads, SSE, admin."""

import asyncio
import json
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from silp_core.errors import AuthError
from silp_core.planner import PlanDraft, PlannedTask
from support_app import AppRig
from support_skills import EchoSkill


def plan_of(*keys: str) -> PlanDraft:
    return PlanDraft(
        tasks=[
            PlannedTask(key=k, type="custom_skill", skill="echo", description=f"do {k}")
            for k in keys
        ]
    )


async def headers(r: AppRig, role: str, **kw: object) -> dict[str, str]:
    _, secret = await r.auth.create_api_key(role, role, **kw)  # type: ignore[arg-type]
    return {"X-API-Key": secret}


async def test_requests_without_a_valid_key_get_a_401_problem(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")])
    async with r.client() as c:
        for hdrs in ({}, {"X-API-Key": "silp_wrong"}, {"Authorization": "Bearer nope"}):
            res = await c.get("/api/v1/projects", headers=hdrs)
            assert res.status_code == 401
            assert res.headers["content-type"].startswith("application/problem+json")
            assert res.headers["www-authenticate"] == "Bearer"
            assert res.json()["status"] == 401
        ok = await c.get(
            "/api/v1/me",
            headers={"Authorization": "Bearer " + (await headers(r, "viewer"))["X-API-Key"]},
        )
        assert ok.json()["role"] == "viewer"
        assert (await c.get("/healthz")).json() == {"status": "ok"}  # no key needed
        assert (await c.get("/readyz")).status_code == 200
        assert (await c.get("/openapi.json")).status_code == 200
        assert "/api/v1/jobs" in (await c.get("/openapi.json")).json()["paths"]


async def test_errors_use_problem_json_with_the_right_status(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")], [plan_of("a")])
    pm, viewer = await headers(r, "project_manager"), await headers(r, "viewer")
    async with r.client() as c:
        forbidden = await c.post(
            "/api/v1/projects", json={"name": "X", "location": "Y"}, headers=viewer
        )
        assert (
            forbidden.status_code == 403 and "may not create_project" in forbidden.json()["detail"]
        )
        assert (await c.get("/api/v1/jobs/01NOPE", headers=pm)).status_code == 404
        bad = await c.post("/api/v1/projects", json={"name": "X"}, headers=pm)
        assert bad.status_code == 422 and bad.headers["content-type"].startswith(
            "application/problem+json"
        )
        extra = await c.post(
            "/api/v1/projects", json={"name": "X", "location": "Y", "admin": True}, headers=pm
        )
        assert extra.status_code == 422  # unknown fields are refused, not ignored
        job = (
            await c.post(
                "/api/v1/jobs", json={"project_id": "01PROJ", "text": "Need TMT"}, headers=pm
            )
        ).json()
        assert job["status"] == "running"
        assert (await c.post(f"/api/v1/jobs/{job['id']}/resume", headers=pm)).status_code == 409
        assert (await c.post(f"/api/v1/jobs/{job['id']}/pause", headers=pm)).json()[
            "status"
        ] == "paused"


async def test_the_server_never_leaks_internals_on_unexpected_errors(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")])
    key = await headers(r, "project_manager")

    async def boom(*_: object, **__: object) -> list[dict[str, object]]:
        raise RuntimeError("secret database path /var/silp.sqlite")

    r.app.list_projects = boom  # type: ignore[method-assign]
    async with r.client() as c:
        res = await c.get("/api/v1/projects", headers=key)
    assert res.status_code == 500 and "secret" not in res.text and "sqlite" not in res.text


async def test_the_rate_limit_applies_per_key_and_says_when_to_retry(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")])
    a, b = await headers(r, "viewer"), await headers(r, "viewer")
    async with r.client(rate_limit=3) as c:
        codes = [(await c.get("/api/v1/me", headers=a)).status_code for _ in range(4)]
        assert codes == [200, 200, 200, 429]
        limited = await c.get("/api/v1/me", headers=a)
        assert int(limited.headers["retry-after"]) >= 1
        assert (
            await c.get("/api/v1/me", headers=b)
        ).status_code == 200  # another key is unaffected


async def test_upload_and_download_a_document_safely(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")])
    pm = await headers(r, "project_manager")
    async with r.client() as c:
        up = await c.post(
            "/api/v1/documents", data={"project_id": "01PROJ"},
            files={"file": ("../../etc/boq.csv", b"item,qty\ntmt,40\n", "text/csv")}, headers=pm,
        )  # fmt: skip
        assert up.status_code == 201, up.text
        doc = up.json()
        got = await c.get(f"/api/v1/artifacts/{doc['id']}", headers=pm)
        assert got.content == b"item,qty\ntmt,40\n"
        assert doc["filename"] == "boq.csv"  # path parts from the client are dropped
        assert got.headers["content-disposition"] == "attachment; filename*=UTF-8''boq.csv"
        assert got.headers["x-content-type-options"] == "nosniff"
        fake = await c.post(
            "/api/v1/documents", data={"project_id": "01PROJ"},
            files={"file": ("boq.pdf", b"<html>not a pdf</html>", "application/pdf")}, headers=pm,
        )  # fmt: skip
        assert fake.status_code == 415
        big = await c.post(
            "/api/v1/documents", data={"project_id": "01PROJ"},
            files={"file": ("big.csv", b"a" * (20 * 1024 * 1024 + 5), "text/csv")}, headers=pm,
        )  # fmt: skip
        assert big.status_code == 413
        assert (await c.get("/api/v1/artifacts/01NOPE", headers=pm)).status_code == 404


async def test_events_endpoint_and_sse_frames(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")], [plan_of("a")])
    pm = await headers(r, "project_manager")
    async with r.client() as c:
        job = (
            await c.post("/api/v1/jobs", json={"project_id": "01PROJ", "text": "go"}, headers=pm)
        ).json()
        events = (await c.get(f"/api/v1/jobs/{job['id']}/events", headers=pm)).json()
        assert events and events[0]["type"] == "job_created"
        later = (
            await c.get(f"/api/v1/jobs/{job['id']}/events?after_seq={events[0]['seq']}", headers=pm)
        ).json()
        assert [e["seq"] for e in later] == [e["seq"] for e in events[1:]]

        sse = await c.get("/api/v1/stream/events?after_seq=0&limit=2", headers=pm)
        assert sse.headers["content-type"].startswith("text/event-stream")
        frames = [f for f in sse.text.split("\n\n") if f.startswith("id:")]
        assert len(frames) == 2
        first = json.loads(frames[0].split("data: ", 1)[1])
        assert frames[0].startswith(f"id: {first['seq']}\nevent: {first['type']}\n")
        resumed = await c.get(
            "/api/v1/stream/events?limit=1", headers={**pm, "Last-Event-ID": str(first["seq"])}
        )
        assert f"id: {first['seq'] + 1}\n" in resumed.text  # picks up right after the last id seen


async def test_a_stream_only_carries_events_the_caller_may_see(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")], [plan_of("a")])
    pm = await r.principal("project_manager")
    scoped = await r.principal("service", scope=("01OTHER",))
    await r.app.start_job(pm, "01PROJ", "go")

    async def take(who: object, n: int) -> list[dict[str, object]]:
        return [e async for e in r.app.stream_events(who, 0, poll_seconds=0.02, max_events=n)]  # type: ignore[arg-type]

    assert len(await take(pm, 2)) == 2
    with pytest.raises(TimeoutError):  # nothing visible, so it just keeps waiting
        await asyncio.wait_for(take(scoped, 1), timeout=0.3)


async def test_only_admins_manage_users_and_link_codes_work_once(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")])
    admin, pm = await headers(r, "admin"), await headers(r, "project_manager")
    async with r.client() as c:
        body = {"name": "Meena", "role": "finance", "issue_key": True}
        assert (await c.post("/api/v1/admin/users", json=body, headers=pm)).status_code == 403
        assert (
            await c.post("/api/v1/admin/users", json={**body, "role": "emperor"}, headers=admin)
        ).status_code == 422
        made = (await c.post("/api/v1/admin/users", json=body, headers=admin)).json()
        who = (await c.get("/api/v1/me", headers={"X-API-Key": made["api_key"]})).json()
        assert (who["user_id"], who["role"]) == (made["user_id"], "finance")

        code = (
            await c.post(
                "/api/v1/admin/telegram/link-code", json={"user_id": made["user_id"]}, headers=admin
            )
        ).json()["code"]
        assert (
            await c.post(
                "/api/v1/admin/telegram/link-code", json={"user_id": made["user_id"]}, headers=pm
            )
        ).status_code == 403
    linked = await r.admin.redeem_link_code(code.lower(), 4242)  # codes are not case sensitive
    assert (linked.user_id, linked.role) == (made["user_id"], "finance")
    assert (await r.auth.principal_for_telegram(4242)).user_id == made["user_id"]
    with pytest.raises(AuthError):
        await r.admin.redeem_link_code(code, 9999)  # one-time
    with pytest.raises(AuthError):
        await r.auth.principal_for_telegram(1)  # not linked


async def test_expired_link_codes_are_refused_and_stored_hashed(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    from sqlalchemy import select

    from silp_db.models import LinkCode

    r = AppRig(sessions, tmp_path, [EchoSkill("echo")])
    admin = await r.principal("admin")
    user_id = await r.auth.create_user("Ravi", "site_engineer")
    code = (await r.admin.create_link_code(admin, user_id))["code"]
    async with sessions() as s:
        stored = (await s.scalars(select(LinkCode))).one()
    assert code not in stored.code_hash
    r.rig.clock.advance(timedelta(minutes=16))
    with pytest.raises(AuthError, match="not valid"):
        await r.admin.redeem_link_code(code, 7)


async def test_the_sim_clock_endpoint_exists_only_in_sim_mode(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")])
    admin, pm = await headers(r, "admin"), await headers(r, "project_manager")
    async with r.client() as c:
        assert (
            await c.post("/api/v1/sim/clock", json={"speed": 60}, headers=admin)
        ).status_code == 404
    r.app.sim_mode = True
    async with r.client() as c:
        assert (
            await c.post("/api/v1/sim/clock", json={"speed": 60}, headers=pm)
        ).status_code == 403
        ok = await c.post("/api/v1/sim/clock", json={"speed": 60}, headers=admin)
        assert ok.status_code == 200 and ok.json()["speed"] == 60
        assert (
            await c.post("/api/v1/sim/clock", json={"speed": -1}, headers=admin)
        ).status_code == 422
