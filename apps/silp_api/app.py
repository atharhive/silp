"""REST API under /api/v1 (PRD 11.2). A thin shell: every rule lives in SilpApp."""

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from datetime import date, datetime
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, FastAPI, File, Form, Header, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from silp_core.errors import (
    AuthError,
    Conflict,
    InvalidRequest,
    NotFound,
    PermissionDenied,
    SilpError,
)
from silp_services.admin import AdminService
from silp_services.app import MAX_UPLOAD_BYTES, SilpApp
from silp_services.auth import Principal
from silp_services.console import ConsoleService
from silp_services.forge import ForgeService
from silp_services.ratelimit import RateLimited, RateLimiter

PROBLEM = "application/problem+json"
STATUS_OF: dict[type[SilpError], tuple[int, str]] = {
    AuthError: (401, "Authentication required"),
    PermissionDenied: (403, "Not allowed"),
    NotFound: (404, "Not found"),
    Conflict: (409, "Conflict"),
    RateLimited: (429, "Too many requests"),
}


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NewProject(_Body):
    name: str = Field(max_length=200)
    location: str = Field(max_length=200)
    start_date: date | None = None


class NewJob(_Body):
    project_id: str
    text: str


class Decision(_Body):
    approve: bool
    reason: str | None = Field(default=None, max_length=1000)


class ConfirmPlan(_Body):
    remove_task_ids: list[str] = Field(default_factory=list)


class ActionRequest(_Body):
    action: str


class Question(_Body):
    question: str = Field(max_length=2000)


class SkillRun(_Body):
    input: dict[str, Any] = Field(default_factory=dict)
    job_id: str | None = None


class NewUser(_Body):
    name: str
    role: str
    email: str | None = None
    issue_key: bool = False


class Register(_Body):
    name: str = Field(default="", max_length=100)


class UserRole(_Body):
    role: str


class LinkCodeRequest(_Body):
    user_id: str


class PolicyEdit(_Body):
    project_manager_limit_inr: int = Field(gt=0)
    finance_limit_inr: int = Field(gt=0)
    escalation_hours: int = Field(ge=1, le=720)
    first_time_vendor_role: str = "project_manager"


class InventionRequest(_Body):
    description: str = Field(min_length=5, max_length=2000)
    example_input: dict[str, Any] = Field(default_factory=dict)
    expected_output: str = Field(default="", max_length=2000)


class InventionDecision(_Body):
    approve: bool
    reason: str | None = Field(default=None, max_length=1000)


class SimClock(_Body):
    speed: float | None = Field(default=None, gt=0)
    jump_to: datetime | None = None


def problem(status: int, title: str, detail: str, request: Request) -> JSONResponse:
    """An RFC 7807 problem+json response."""
    body = {"type": "about:blank", "title": title, "status": status, "detail": detail,
            "instance": request.url.path}  # fmt: skip
    return JSONResponse(body, status_code=status, media_type=PROBLEM)


def create_api(
    app: SilpApp,
    admin: AdminService,
    limiter: RateLimiter,
    *,
    ready: Callable[[], Awaitable[bool]] | None = None,
    lifespan: Callable[[FastAPI], AbstractAsyncContextManager[None]] | None = None,
    forge: ForgeService | None = None,
) -> FastAPI:
    """Build the FastAPI application around a SilpApp."""
    console = ConsoleService(app)
    api = FastAPI(title="Silp API", version="0.1.0", lifespan=lifespan)

    @api.exception_handler(SilpError)
    async def silp_error(request: Request, exc: SilpError) -> JSONResponse:
        if isinstance(exc, InvalidRequest):
            return problem(exc.status, "Invalid request", str(exc), request)
        for kind, (status, title) in STATUS_OF.items():
            if isinstance(exc, kind):
                response = problem(status, title, str(exc), request)
                if isinstance(exc, RateLimited):
                    response.headers["Retry-After"] = str(exc.retry_after)
                if isinstance(exc, AuthError):
                    response.headers["WWW-Authenticate"] = "Bearer"
                return response
        return problem(500, "Internal error", "something went wrong", request)

    @api.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"] if p != "body")
        return problem(422, "Invalid request", f"{where}: {first['msg']}".strip(": "), request)

    @api.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception) -> JSONResponse:
        return problem(500, "Internal error", "something went wrong", request)  # no internals

    @api.middleware("http")
    async def no_sniffing(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    async def who(
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ) -> Principal:
        secret = x_api_key
        if secret is None and authorization and authorization.lower().startswith("bearer "):
            secret = authorization[7:].strip()
        principal = await app.auth.authenticate(secret)
        limiter.check(principal.key_id or principal.user_id)
        return principal

    Me = Annotated[Principal, Depends(who)]
    v1 = APIRouter(prefix="/api/v1")

    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    async def readyz() -> JSONResponse:
        ok = await ready() if ready else True
        return JSONResponse(
            {"status": "ready" if ok else "not ready"}, status_code=200 if ok else 503
        )

    for path, handler in (("/healthz", healthz), ("/readyz", readyz)):
        api.add_api_route(path, handler, methods=["GET"], include_in_schema=False)
        v1.add_api_route(path, handler, methods=["GET"])

    @v1.get("/register", summary="Whether public demo registration is open")
    async def register_open() -> dict[str, bool]:
        return {"enabled": app.public_register}

    @v1.post(
        "/register",
        status_code=201,
        summary="Create a read-only demo account (when enabled)",
    )
    async def register(request: Request, body: Register | None = None) -> dict[str, str]:
        """Public only in explicitly enabled demo mode; creates `viewer`, never privileged roles.

        API keys remain required. An admin can change roles through `/admin/users/{id}/role`.
        """
        if not app.public_register:
            raise AuthError("public registration is disabled; ask an admin for an API key")
        caller = request.client.host if request.client else "unknown"
        limiter.check(f"register:{caller}")
        name = body.name.strip() if body else ""
        if len(name) < 2:
            raise InvalidRequest("name is required")
        _, secret = await app.auth.create_api_key(name, "viewer")
        return {
            "api_key": secret,
            "name": name,
            "role": "viewer",
            "message": "Save this read-only key; shown once. An admin can change your role.",
        }

    @v1.get("/me")
    async def me(p: Me) -> dict[str, str]:
        return {"user_id": p.user_id, "role": p.role, "name": p.name}

    @v1.post("/projects", status_code=201)
    async def create_project(body: NewProject, p: Me) -> dict[str, Any]:
        return await app.create_project(p, body.name, body.location, body.start_date)

    @v1.get("/projects")
    async def list_projects(p: Me) -> list[dict[str, Any]]:
        return await app.list_projects(p)

    @v1.get("/projects/{project_id}")
    async def get_project(project_id: str, p: Me) -> dict[str, Any]:
        return await app.get_project(p, project_id)

    @v1.post("/jobs", status_code=201)
    async def start_job(body: NewJob, p: Me) -> dict[str, Any]:
        return await app.start_job(p, body.project_id, body.text)

    @v1.get("/jobs")
    async def list_jobs(
        p: Me, project_id: str | None = None, limit: int = 20
    ) -> list[dict[str, Any]]:
        return await app.list_jobs(p, project_id, limit)

    @v1.get("/jobs/{job_id}")
    async def get_job(job_id: str, p: Me) -> dict[str, Any]:
        return await app.get_job(p, job_id)

    @v1.post("/jobs/{job_id}/confirm-plan")
    async def confirm_plan(job_id: str, body: ConfirmPlan, p: Me) -> dict[str, Any]:
        return await app.confirm_plan(p, job_id, body.remove_task_ids)

    @v1.post("/jobs/{job_id}/pause")
    async def pause(job_id: str, p: Me) -> dict[str, Any]:
        return await app.set_job_paused(p, job_id, paused=True)

    @v1.post("/jobs/{job_id}/resume")
    async def resume(job_id: str, p: Me) -> dict[str, Any]:
        return await app.set_job_paused(p, job_id, paused=False)

    @v1.post("/jobs/{job_id}/actions", status_code=202)
    async def request_action(job_id: str, body: ActionRequest, p: Me) -> dict[str, Any]:
        return await app.request_action(p, job_id, body.action)

    @v1.post("/jobs/{job_id}/ask")
    async def ask(job_id: str, body: Question, p: Me) -> dict[str, Any]:
        return await app.ask(p, job_id, body.question)

    @v1.get("/jobs/{job_id}/events")
    async def job_events(
        job_id: str, p: Me, after_seq: int = 0, limit: int = 500
    ) -> list[dict[str, Any]]:
        return await app.events(p, job_id, after_seq, min(max(limit, 1), 1000))

    @v1.get("/stream/events")
    async def stream(
        request: Request,
        p: Me,
        after_seq: int | None = None,
        limit: int | None = None,
        last_event_id: Annotated[str | None, Header()] = None,
    ) -> StreamingResponse:
        """Server-sent events. Starts after `after_seq` (or Last-Event-ID); default is 'now'."""
        if after_seq is None and last_event_id and last_event_id.isdigit():
            after_seq = int(last_event_id)
        start = after_seq if after_seq is not None else await app.latest_seq()

        async def frames() -> AsyncIterator[str]:
            yield ": connected\n\n"
            async for event in app.stream_events(p, start, max_events=limit):
                if await request.is_disconnected():
                    return
                yield f"id: {event['seq']}\nevent: {event['type']}\ndata: {json.dumps(event)}\n\n"

        headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
        return StreamingResponse(frames(), media_type="text/event-stream", headers=headers)

    @v1.post("/documents", status_code=201)
    async def upload(
        p: Me, project_id: Annotated[str, Form()], file: Annotated[UploadFile, File()]
    ) -> dict[str, Any]:
        data = await file.read(MAX_UPLOAD_BYTES + 1)  # never buffer more than the limit allows
        return await app.upload_document(p, project_id, file.filename or "upload", data)

    @v1.get("/artifacts/{artifact_id}")
    async def artifact(artifact_id: str, p: Me) -> Response:
        name, mime, data = await app.get_artifact(p, artifact_id)
        disposition = f"attachment; filename*=UTF-8''{quote(name)}"
        return Response(data, media_type=mime, headers={"Content-Disposition": disposition})

    @v1.get("/approvals")
    async def approvals(p: Me, mine: bool = False) -> list[dict[str, Any]]:
        return await app.list_approvals(p, mine=mine)

    @v1.post("/approvals/{approval_id}/decide")
    async def decide(approval_id: str, body: Decision, p: Me) -> dict[str, Any]:
        return await app.decide_approval(p, approval_id, approve=body.approve, reason=body.reason)

    @v1.get("/skills")
    async def skills(p: Me) -> list[dict[str, Any]]:
        return app.list_skills()

    def _forge() -> ForgeService:
        if forge is None:
            raise InvalidRequest("the Skill Forge is not available in this process", status=503)
        return forge

    @v1.get("/inventions")
    async def inventions(p: Me) -> list[dict[str, Any]]:
        return await _forge().list(p)

    @v1.post("/inventions", status_code=201)
    async def invent(body: InventionRequest, p: Me) -> dict[str, Any]:
        return await _forge().invent(p, body.description, body.example_input, body.expected_output)

    @v1.get("/inventions/{skill_id}")
    async def invention(skill_id: str, p: Me) -> dict[str, Any]:
        return await _forge().get(p, skill_id)

    @v1.post("/inventions/{skill_id}/decide")
    async def decide_invention(skill_id: str, body: InventionDecision, p: Me) -> dict[str, Any]:
        return await _forge().decide(p, skill_id, body.approve, body.reason)

    @v1.get("/skills/{name}")
    async def skill(name: str, p: Me) -> dict[str, Any]:
        return app.get_skill(name)

    @v1.post("/skills/{name}/run")
    async def run_skill(name: str, body: SkillRun, p: Me) -> dict[str, Any]:
        return await app.run_skill(p, name, body.input, body.job_id)

    @v1.get("/metrics/costs")
    async def costs(p: Me) -> dict[str, Any]:
        return await console.costs(p)

    @v1.get("/overview")
    async def overview(p: Me) -> dict[str, Any]:
        return await console.overview(p)

    @v1.get("/audit")
    async def audit(
        p: Me,
        before_seq: int | None = None,
        limit: int = 100,
        type: str | None = None,
        actor: str | None = None,
        job_id: str | None = None,
    ) -> list[dict[str, Any]]:
        return await console.audit(
            p, before_seq=before_seq, limit=limit, type=type, actor=actor, job_id=job_id
        )

    @v1.get("/audit.csv")
    async def audit_export(
        p: Me,
        type: str | None = None,
        actor: str | None = None,
        job_id: str | None = None,
    ) -> Response:
        body = await console.audit_csv(p, type=type, actor=actor, job_id=job_id)
        return Response(
            body,
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=silp-audit.csv"},
        )

    @v1.get("/documents")
    async def documents(p: Me, project_id: str | None = None) -> list[dict[str, Any]]:
        return await console.documents(p, project_id)

    @v1.get("/artifacts/{artifact_id}/preview")
    async def artifact_preview(artifact_id: str, p: Me) -> dict[str, Any]:
        return await console.preview(p, artifact_id)

    @v1.get("/jobs/{job_id}/bids")
    async def bids(job_id: str, p: Me) -> dict[str, Any]:
        return await console.bids(p, job_id)

    @v1.get("/jobs/{job_id}/files/{artifact_id}")
    async def job_file(job_id: str, artifact_id: str, p: Me) -> Response:
        name, mime, data = await console.job_file(p, job_id, artifact_id)
        disposition = f"attachment; filename*=UTF-8''{quote(name)}"
        return Response(data, media_type=mime, headers={"Content-Disposition": disposition})

    @v1.get("/admin/users")
    async def users(p: Me) -> list[dict[str, Any]]:
        return await console.users(p)

    @v1.get("/admin/policies")
    async def get_policy(p: Me) -> dict[str, Any]:
        return await console.policy(p)

    @v1.put("/admin/policies")
    async def put_policy(body: PolicyEdit, p: Me) -> dict[str, Any]:
        return await console.set_policy(
            p,
            project_manager=body.project_manager_limit_inr,
            finance=body.finance_limit_inr,
            escalation_hours=body.escalation_hours,
            first_time_vendor_role=body.first_time_vendor_role,
        )

    @v1.get("/clock")
    async def clock(p: Me) -> dict[str, Any]:
        return console.clock()

    @v1.post("/admin/users", status_code=201)
    async def create_user(body: NewUser, p: Me) -> dict[str, str | None]:
        return await admin.create_user(
            p, body.name, body.role, email=body.email, issue_key=body.issue_key
        )

    @v1.post("/admin/users/{user_id}/role")
    async def set_user_role(user_id: str, body: UserRole, p: Me) -> dict[str, str]:
        return await admin.set_role(p, user_id, body.role)

    @v1.post("/admin/telegram/link-code", status_code=201)
    async def link_code(body: LinkCodeRequest, p: Me) -> dict[str, str]:
        return await admin.create_link_code(p, body.user_id)

    if app.sim_mode:

        @v1.post("/sim/clock")
        async def sim_clock(body: SimClock, p: Me) -> dict[str, Any]:
            return await app.set_sim_clock(p, speed=body.speed, jump_to=body.jump_to)

    api.include_router(v1)
    return api
