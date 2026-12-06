"""The MCP server: tool list, identity, errors, and that irreversible actions are only requested."""

import json
from pathlib import Path
from typing import Any

from httpx import ASGITransport, AsyncClient
from mcp import Client
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from test_app import drafted_job, po_skills

from silp_core.planner import PlanDraft, PlannedTask
from silp_mcp import build_mcp, create_http_app
from silp_mcp.server import secret_from
from support import JOB
from support_app import AppRig
from support_skills import EchoSkill

TOOLS = {
    "silp.create_project", "silp.start_job", "silp.get_job", "silp.extract_bom",
    "silp.discover_vendors", "silp.level_bids", "silp.assess_leadtime_risk", "silp.ask",
    "silp.request_action", "silp.get_approval", "silp.list_skills",
}  # fmt: skip


def plan_of(*keys: str) -> PlanDraft:
    return PlanDraft(
        tasks=[
            PlannedTask(key=k, type="custom_skill", skill="echo", description=f"do {k}")
            for k in keys
        ]
    )


async def server_for(r: AppRig, role: str | None) -> Any:
    key = None
    if role is not None:
        _, key = await r.auth.create_api_key(role, role)  # type: ignore[arg-type]
    return build_mcp(r.app, stdio_key=key)


async def call(client: Client, name: str, args: dict[str, Any]) -> tuple[bool, Any]:
    """(is_error, payload): the error text, or the tool's structured result."""
    result = await client.call_tool(name, args)
    if result.is_error:
        return True, result.content[0].text  # type: ignore[union-attr]
    data = result.structured_content
    return False, data["result"] if data is not None and set(data) == {"result"} else data


async def test_exposes_exactly_the_documented_tools_and_no_way_to_act_directly(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")])
    async with Client(await server_for(r, "project_manager")) as client:
        tools = (await client.list_tools()).tools
        assert {t.name for t in tools} == TOOLS
        by_name = {t.name: t for t in tools}
        assert "never" in (by_name["silp.request_action"].description or "")
        assert not any("send_rfq" in t.name or "issue_po" in t.name for t in tools)
        assert "job_id" in by_name["silp.get_job"].input_schema["properties"]
        assert "ctx" not in by_name["silp.get_job"].input_schema["properties"]


async def test_tools_run_as_the_caller_and_report_errors_the_model_can_read(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")], [plan_of("a")])
    async with Client(await server_for(r, "project_manager")) as client:
        bad, text = await call(client, "silp.create_project", {"name": " ", "location": "Pune"})
        assert bad and "required" in text
        ok, project = await call(
            client, "silp.create_project", {"name": "Tower", "location": "Pune"}
        )
        assert not ok and project["name"] == "Tower"
        ok, job = await call(client, "silp.start_job", {"project_id": project["id"], "text": "go"})
        assert not ok and job["status"] == "running" and len(job["tasks"]) == 1
        ok, again = await call(client, "silp.get_job", {"job_id": job["id"]})
        assert not ok and again["id"] == job["id"]
        missing, text = await call(client, "silp.get_job", {"job_id": "01NOPE"})
        assert missing and "not found" in text
        both, text = await call(client, "silp.extract_bom", {"project_id": "01PROJ"})
        assert both and "bom_extractor" in text  # not registered here; the error names the skill
        listed = await call(client, "silp.list_skills", {})
        assert not listed[0] and [s["name"] for s in listed[1]] == ["echo"]


async def test_the_callers_role_limits_what_tools_can_do(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")])
    async with Client(await server_for(r, "viewer")) as client:
        bad, text = await call(client, "silp.create_project", {"name": "X", "location": "Y"})
        assert bad and "may not create_project" in text
    async with Client(await server_for(r, None)) as client:
        bad, text = await call(client, "silp.list_skills", {})
        assert bad and "missing API key" in text
    async with Client(build_mcp(r.app, stdio_key="silp_forged")) as client:
        bad, text = await call(client, "silp.list_skills", {})
        assert bad and "unknown API key" in text


async def test_requesting_an_action_opens_approvals_and_sends_nothing(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, po_skills())
    await drafted_job(r)
    async with Client(await server_for(r, "service")) as client:
        bad, text = await call(client, "silp.request_action", {"job_id": JOB, "action": "wipe_db"})
        assert bad and "unknown action" in text
        ok, asked = await call(client, "silp.request_action", {"job_id": JOB, "action": "issue_po"})
        assert not ok and len(asked["approval_ids"]) == 1
        ok, approval = await call(
            client, "silp.get_approval", {"approval_id": asked["approval_ids"][0]}
        )
        assert not ok and approval["status"] == "pending" and approval["required_role"] == "finance"
    for _ in range(3):
        await r.rig.executor.tick()
    assert r.rig.mail.sent() == []  # nobody approved, so nothing left the building
    finance = await r.principal("finance")
    await r.app.decide_approval(finance, asked["approval_ids"][0], approve=True, channel="web")
    for _ in range(3):
        await r.rig.executor.tick()
    assert len(r.rig.mail.sent()) == 1


async def test_resources_and_schemas_are_readable(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")], [plan_of("a")])
    pm = await r.principal("project_manager")
    job = await r.app.start_job(pm, "01PROJ", "go")
    doc = await r.app.upload_document(pm, "01PROJ", "boq.csv", b"a,b\n1,2\n")
    async with Client(await server_for(r, "project_manager")) as client:
        templates = {
            t.uri_template for t in (await client.list_resource_templates()).resource_templates
        }
        assert {"silp://projects/{project_id}", "silp://jobs/{job_id}/events",
                "silp://artifacts/{artifact_id}"} <= templates  # fmt: skip

        async def read(uri: str) -> Any:
            return json.loads((await client.read_resource(uri)).contents[0].text)  # type: ignore[union-attr]

        assert (await read("silp://projects/01PROJ"))["name"] == "Block A"
        assert (await read(f"silp://jobs/{job['id']}/events"))[0]["type"] == "job_created"
        assert (await read(f"silp://artifacts/{doc['id']}"))["name"] == "boq.csv"
        assert "claims" in (await read("silp://schemas/envelope"))["properties"]
        assert (await read("silp://schemas/skills/echo"))["name"] == "echo"


def test_keys_are_read_from_either_header() -> None:
    assert secret_from({"x-api-key": "k1"}) == "k1"
    assert secret_from({"authorization": "Bearer k2"}) == "k2"
    assert secret_from({"authorization": "Basic abc"}) is None
    assert secret_from(None) is None


async def test_the_http_endpoint_rejects_requests_without_a_valid_key(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")])
    _, key = await r.auth.create_api_key("agent", "service")
    web = create_http_app(r.app)
    body = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    async with AsyncClient(transport=ASGITransport(app=web), base_url="http://silp.test") as c:
        for extra in ({}, {"X-API-Key": "silp_wrong"}):
            res = await c.post("/mcp", json=body, headers={**headers, **extra})
            assert res.status_code == 401 and res.headers["www-authenticate"] == "Bearer"
        async with web.router.lifespan_context(web):
            passed = await c.post("/mcp", json=body, headers={**headers, "X-API-Key": key})
        assert passed.status_code != 401  # got past the gate; the transport then answers itself
