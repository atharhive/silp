"""MCP tools and resources over SilpApp, for agents such as Amber.

Nothing here executes an irreversible action. `request_action` only opens approvals; a human
decides them in the web app, on Telegram or through the API. Callers are identified by their
Silp API key, sent as `X-API-Key` or `Authorization: Bearer` over HTTP, or given once through
the environment for stdio.
"""

import json
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from silp_core.errors import SilpError
from silp_schemas import SilpEnvelope
from silp_services.app import SilpApp
from silp_services.auth import Principal
from silp_services.ratelimit import RateLimiter

ENVELOPE_SCHEMA = "silp://schemas/envelope"


def secret_from(headers: Any) -> str | None:
    """The API key in request headers (`X-API-Key`, or `Authorization: Bearer`)."""
    if headers is None:
        return None
    key = headers.get("x-api-key")
    if key:
        return str(key)
    auth = headers.get("authorization", "")
    return auth[7:].strip() if auth.lower().startswith("bearer ") else None


def build_mcp(
    app: SilpApp, *, stdio_key: str | None = None, limiter: RateLimiter | None = None
) -> MCPServer:
    """The MCP server. `stdio_key` is the identity used when there are no request headers."""
    mcp = MCPServer(
        "silp",
        instructions=(
            "Silp is an autonomous procurement teammate for construction sites. Tools return "
            "envelopes whose claims cite their sources. Irreversible actions (sending an RFQ, "
            "issuing a PO) can only be requested; a human approves them."
        ),
    )

    async def who(ctx: Context[Any, Any]) -> Principal:
        principal = await app.auth.authenticate(secret_from(ctx.headers) or stdio_key)
        if limiter is not None:
            limiter.check(principal.key_id or principal.user_id)
        return principal

    def guarded[**P, R](fn: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
        """Turn Silp errors into tool errors the model can read; hide anything unexpected."""

        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            try:
                return await fn(*args, **kwargs)
            except SilpError as exc:
                raise ToolError(str(exc)) from exc

        wrapper.__name__ = fn.__name__
        wrapper.__doc__ = fn.__doc__
        wrapper.__annotations__ = fn.__annotations__
        wrapper.__wrapped__ = fn  # type: ignore[attr-defined]  # signature for the tool schema
        return wrapper

    @mcp.tool(name="silp.create_project", description="Create a construction project.")
    @guarded
    async def create_project(name: str, location: str, ctx: Context[Any, Any]) -> dict[str, Any]:
        return await app.create_project(await who(ctx), name, location)

    @mcp.tool(
        name="silp.start_job",
        description="Start a job from plain English; returns the job id and its plan.",
    )
    @guarded
    async def start_job(project_id: str, text: str, ctx: Context[Any, Any]) -> dict[str, Any]:
        return await app.start_job(await who(ctx), project_id, text, channel="mcp")

    @mcp.tool(
        name="silp.get_job", description="A job's status, plan, tasks, approvals and envelopes."
    )
    @guarded
    async def get_job(job_id: str, ctx: Context[Any, Any]) -> dict[str, Any]:
        return await app.get_job(await who(ctx), job_id)

    @mcp.tool(
        name="silp.extract_bom",
        description="Extract a bill of materials from an uploaded document id or pasted text.",
    )
    @guarded
    async def extract_bom(
        project_id: str,
        ctx: Context[Any, Any],
        document_id: str | None = None,
        text: str | None = None,
    ) -> dict[str, Any]:
        payload = {"project_id": project_id, "document_id": document_id, "text": text}
        return await app.run_skill(await who(ctx), "bom_extractor", payload)

    @mcp.tool(
        name="silp.discover_vendors",
        description="Find vendors for a material category near a location, with evidence.",
    )
    @guarded
    async def discover_vendors(
        category: str, location: str, ctx: Context[Any, Any], spec: str = "", max_results: int = 5
    ) -> dict[str, Any]:
        payload = {
            "category": category, "location": location, "spec": spec, "max_results": max_results,
        }  # fmt: skip
        return await app.run_skill(await who(ctx), "vendor_discovery", payload)

    @mcp.tool(
        name="silp.level_bids",
        description="Compare the parsed quotes of a job on landed cost, lead time and scope.",
    )
    @guarded
    async def level_bids(
        job_id: str, ctx: Context[Any, Any], reliability: dict[str, float] | None = None
    ) -> dict[str, Any]:
        payload = {"reliability": reliability or {}}
        return await app.run_skill(await who(ctx), "bid_leveler", payload, job_id)

    @mcp.tool(
        name="silp.assess_leadtime_risk",
        description="Check a job's quoted lead times against the date material is needed on site.",
    )
    @guarded
    async def assess_leadtime_risk(
        job_id: str,
        required_on_site_date: str,
        ctx: Context[Any, Any],
        line_dates: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        payload = {"required_on_site_date": required_on_site_date, "line_dates": line_dates or {}}
        return await app.run_skill(await who(ctx), "leadtime_risk", payload, job_id)

    @mcp.tool(name="silp.ask", description="Ask a question about a job's status.")
    @guarded
    async def ask(job_id: str, question: str, ctx: Context[Any, Any]) -> dict[str, Any]:
        return await app.ask(await who(ctx), job_id, question)

    @mcp.tool(
        name="silp.request_action",
        description=(
            "Request an irreversible action (send_rfq or issue_po) on a job. This never "
            "executes it: it opens approvals and returns their ids for humans to decide."
        ),
    )
    @guarded
    async def request_action(job_id: str, action: str, ctx: Context[Any, Any]) -> dict[str, Any]:
        return await app.request_action(await who(ctx), job_id, action)

    @mcp.tool(name="silp.get_approval", description="The status of one approval.")
    @guarded
    async def get_approval(approval_id: str, ctx: Context[Any, Any]) -> dict[str, Any]:
        return await app.get_approval(await who(ctx), approval_id)

    @mcp.tool(name="silp.list_skills", description="Registered skills with their schemas.")
    @guarded
    async def list_skills(ctx: Context[Any, Any]) -> list[dict[str, Any]]:
        await who(ctx)
        return app.list_skills()

    @mcp.resource("silp://projects/{project_id}", mime_type="application/json")
    @guarded
    async def project(project_id: str, ctx: Context[Any, Any]) -> str:
        return json.dumps(await app.get_project(await who(ctx), project_id))

    @mcp.resource("silp://jobs/{job_id}/events", mime_type="application/json")
    @guarded
    async def job_events(job_id: str, ctx: Context[Any, Any]) -> str:
        return json.dumps(await app.events(await who(ctx), job_id))

    @mcp.resource("silp://artifacts/{artifact_id}", mime_type="application/json")
    @guarded
    async def artifact(artifact_id: str, ctx: Context[Any, Any]) -> str:
        name, mime, data = await app.get_artifact(await who(ctx), artifact_id)
        info = {
            "name": name,
            "mime_type": mime,
            "size": len(data),
            "download": f"/api/v1/artifacts/{artifact_id}",
        }
        return json.dumps(info)  # bytes are fetched over REST, not pushed through the model

    @mcp.resource(ENVELOPE_SCHEMA, mime_type="application/schema+json")
    async def envelope_schema() -> str:
        return json.dumps(SilpEnvelope.model_json_schema())

    @mcp.resource("silp://schemas/skills/{name}", mime_type="application/schema+json")
    @guarded
    async def skill_schema(name: str) -> str:
        return json.dumps(app.get_skill(name))

    return mcp


class ApiKeyGate:
    """ASGI middleware: refuse HTTP requests that do not carry a valid Silp API key."""

    def __init__(self, inner: ASGIApp, app: SilpApp) -> None:
        self._inner = inner
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._inner(scope, receive, send)
            return
        try:
            await self._app.auth.authenticate(secret_from(Request(scope).headers))
        except SilpError as exc:
            response = JSONResponse(
                {"type": "about:blank", "title": "Authentication required", "status": 401,
                 "detail": str(exc)},
                status_code=401, media_type="application/problem+json",
                headers={"WWW-Authenticate": "Bearer"},
            )  # fmt: skip
            await response(scope, receive, send)
            return
        await self._inner(scope, receive, send)


LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]")


def transport_security(extra_hosts: Sequence[str] = ()) -> TransportSecuritySettings:
    """DNS-rebinding protection that accepts local names (with or without a port) plus `extra`.

    Behind a reverse proxy the public name arrives in the Host header, so deployments list it
    in SILP_ALLOWED_HOSTS. Anything else is refused.
    """
    hosts = [h for name in (*LOCAL_HOSTS, *extra_hosts) for h in (name, f"{name}:*")]
    origins = [f"{scheme}://{h}" for h in hosts for scheme in ("http", "https")]
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True, allowed_hosts=hosts, allowed_origins=origins
    )


def create_http_app(
    app: SilpApp,
    *,
    limiter: RateLimiter | None = None,
    path: str = "/mcp",
    allowed_hosts: Sequence[str] = (),
) -> Starlette:
    """Streamable HTTP MCP at `path`, behind the API-key gate."""
    inner = build_mcp(app, limiter=limiter).streamable_http_app(
        streamable_http_path=path, transport_security=transport_security(allowed_hosts)
    )
    inner.add_middleware(ApiKeyGate, app=app)
    return inner
