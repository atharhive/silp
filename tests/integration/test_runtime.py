"""The composition root, process wiring, admin CLI and worker housekeeping."""

import asyncio
from datetime import timedelta
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from test_app import drafted_job, po_skills

from silp_api.main import create_app
from silp_db.models import Approval
from silp_services.__main__ import create_admin, migrate
from silp_services.auth import Authenticator
from silp_services.runtime import Runtime, Settings, build_runtime, init_schema
from silp_worker.main import housekeeping
from support import JOB
from support_app import AppRig

ROOT = Path(__file__).resolve().parents[2]


def settings(tmp_path: Path, **extra: str) -> Settings:
    env = {
        "SILP_DB_URL": f"sqlite+aiosqlite:///{tmp_path / 'silp.sqlite'}",
        "SILP_ARTIFACT_DIR": str(tmp_path / "art"),
        "SILP_OUTBOX_DIR": str(tmp_path / "out"),
        "SILP_CONFIG_DIR": str(ROOT / "config"),
        "SILP_POLICY_FILE": str(tmp_path / "policy.yaml"),
        "SILP_VENDOR_REGISTRY": str(ROOT / "data/samples/vendors/registry.yaml"),
        **extra,
    }
    return Settings.from_env(env)


async def runtime(tmp_path: Path, **extra: str) -> Runtime:
    rt = build_runtime(settings(tmp_path, **extra))
    await init_schema(rt)
    return rt


async def test_a_limit_edited_in_the_api_process_reaches_the_worker_process(tmp_path: Path) -> None:
    from silp_core.policy import edited

    api, worker = await runtime(tmp_path), await runtime(tmp_path)  # two processes, one policy file
    try:
        assert worker.policy.limits["project_manager"] == 500_000
        api.policy.apply(edited(api.policy.config, project_manager=100_000, finance=3_000_000))
        assert worker.policy.limits == {"project_manager": 100_000, "finance": 3_000_000}
        assert worker.policy.config.escalation_hours == 24
        restarted = await runtime(tmp_path)  # and it survives a restart
        assert restarted.policy.limits["finance"] == 3_000_000
        await restarted.aclose()
    finally:
        await api.aclose()
        await worker.aclose()


def test_settings_read_the_environment_and_keep_only_known_secrets() -> None:
    s = Settings.from_env(
        {
            "SILP_SIM_MODE": "TRUE",
            "SILP_SIM_SPEED": "1440",
            "SILP_SEARCH_PROVIDER": "tavily",
            "OPENROUTER_API_KEY": "k",
            "HOME": "/root",
            "PATH": "/bin",
        }
    )
    assert s.sim_mode and s.sim_speed == 1440 and s.search_provider == "tavily"
    assert s.secrets == {"OPENROUTER_API_KEY": "k"}  # nothing else from the environment is kept
    d = Settings.from_env({})
    assert (d.model_profile, d.sim_mode, d.db_url) == (
        "cloud",
        False,
        "sqlite+aiosqlite:///var/silp.sqlite",
    )


async def test_without_a_key_the_system_runs_and_says_what_is_missing(tmp_path: Path) -> None:
    rt = await runtime(tmp_path)
    assert rt.model_ready is False
    admin = await Authenticator(rt.sessions, rt.clock).create_api_key("root", "admin")
    api = create_app(rt.app, rt.admin, rt.limiter, on_close=rt.aclose)
    transport = ASGITransport(app=api)
    # the lifespan also starts the MCP session manager
    async with (
        api.router.lifespan_context(api),
        AsyncClient(transport=transport, base_url="http://silp.test") as c,
    ):
        key = {"X-API-Key": admin[1]}
        assert (await c.get("/readyz")).status_code == 200
        skills = (await c.get("/api/v1/skills", headers=key)).json()
        assert len(skills) == 12 and "bom_extractor" in {s["name"] for s in skills}
        assert (await c.get("/api/v1/me", headers=key)).json()["role"] == "admin"  # REST wins
        body = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
        hdr = {"Accept": "application/json, text/event-stream"}
        assert (await c.post("/mcp", json=body, headers=hdr)).status_code == 401
        assert (await c.post("/mcp", json=body, headers={**hdr, **key})).status_code != 401
        proj = (
            await c.post("/api/v1/projects", json={"name": "A", "location": "Pune"}, headers=key)
        ).json()
        job = (
            await c.post(
                "/api/v1/jobs",
                json={"project_id": proj["id"], "text": "Need steel"},
                headers=key,
            )
        ).json()
    assert job["status"] == "needs_human"  # it could not plan, and it did not pretend to
    assert job["plan"]["status"] == "needs_human" and job["tasks"] == []


async def test_a_configured_key_makes_the_model_available_without_calling_it(
    tmp_path: Path,
) -> None:
    rt = await runtime(tmp_path, OPENROUTER_API_KEY="sk-or-not-real")
    assert rt.model_ready is True
    await rt.aclose()
    offline = await runtime(tmp_path / "x", SILP_MODEL_PROFILE="offline")
    assert offline.model_ready is True  # local models need no key
    await offline.aclose()


def test_the_admin_command_migrates_and_prints_a_working_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("SILP_DB_URL", f"sqlite+aiosqlite:///{tmp_path / 'cli.sqlite'}")
    monkeypatch.chdir(ROOT)
    migrate()
    asyncio.run(create_admin("Root"))
    printed = capsys.readouterr().out.strip().splitlines()[-1]
    assert printed.startswith("silp_")

    async def check() -> str:
        rt = build_runtime(
            settings(tmp_path, SILP_DB_URL=f"sqlite+aiosqlite:///{tmp_path / 'cli.sqlite'}")
        )
        try:
            return (await rt.app.auth.authenticate(printed)).role
        finally:
            await rt.aclose()

    assert asyncio.run(check()) == "admin"


async def test_unanswered_approvals_are_escalated_to_an_admin_by_the_worker(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, po_skills())
    await drafted_job(r)
    await r.app.request_action(await r.principal("service"), JOB, "issue_po")
    stop = asyncio.Event()
    loop_task = asyncio.create_task(housekeeping(r.app.approvals, lambda: 24, stop, every=0.01))
    await asyncio.sleep(0.05)
    async with sessions() as s:
        assert (await s.scalars(select(Approval))).one().required_role == "finance"  # too soon
    r.rig.clock.advance(timedelta(hours=25))
    await asyncio.sleep(0.1)
    stop.set()
    await asyncio.wait_for(loop_task, timeout=2)
    async with sessions() as s:
        escalated = (await s.scalars(select(Approval))).one()
    assert escalated.required_role == "admin"
