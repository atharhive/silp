"""SilpApp: every user-facing operation, checked against RBAC and project scope.

The REST API, the MCP server and the Telegram bot are thin shells over this class, so the
rules (who may do what, size limits, what an interface may never execute) live in one place.
"""

import asyncio
import hashlib
import zipfile
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from io import BytesIO
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from ulid import ULID

from silp_adapters.artifacts import ArtifactNotFound, LocalArtifactStore
from silp_adapters.documents import DocumentError, sniff
from silp_core.clock import Clock, SimClock
from silp_core.errors import Conflict, InvalidRequest, NotFound, PermissionDenied
from silp_core.events import EventStore, NewEvent, StoredEvent
from silp_core.executor import ApprovalService
from silp_core.planner import PlanEditError, PlanningService
from silp_core.policy import Actor, ApprovalStep, Deny, PolicyEngine, RequireApproval
from silp_core.skills import (
    ApprovalContextProvider,
    Mail,
    SkillContext,
    SkillRegistry,
    UnknownSkillError,
)
from silp_core.trust import DEFAULT_THRESHOLD, apply_handoff_policy, enforce_citations
from silp_db.models import (
    Approval,
    Document,
    Event,
    Job,
    ModelCall,
    Project,
    ProjectMember,
    Task,
)
from silp_schemas import SilpEnvelope
from silp_services.auth import Authenticator, Principal

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
# Irreversible actions an interface may ask for, and the drafted step each one must follow.
REQUESTABLE = {"send_rfq": "draft_rfq", "issue_po": "draft_po"}
ACTIONS_ON_JOB = {"running": "paused", "paused": "running"}


class _NoMail:
    """Ad hoc skill runs never send mail; sending is only done by approved tasks."""

    async def send(self, mail: Mail, idempotency_key: str) -> bool:
        raise PermissionDenied("ad hoc skill runs cannot send email")


@dataclass
class SilpApp:
    """The application: wires storage, policy, planning and approvals behind one API."""

    sessions: async_sessionmaker[AsyncSession]
    store: EventStore
    clock: Clock
    policy: PolicyEngine
    planning: PlanningService
    approvals: ApprovalService
    artifacts: LocalArtifactStore
    skills: SkillRegistry
    auth: Authenticator
    sim_mode: bool = False
    confidence_threshold: float = DEFAULT_THRESHOLD
    public_register: bool = False

    # ---- permission helpers -----------------------------------------------------------------

    def _require(self, who: Principal, action: str, **context: Any) -> None:
        decision = self.policy.check(who.actor, action, context)
        if isinstance(decision, Deny):
            raise PermissionDenied(decision.reason)

    async def _require_project(self, who: Principal, project_id: str, action: str) -> Project:
        async with self.sessions() as session:
            project = await session.get(Project, project_id)
            member = await session.scalar(
                select(ProjectMember).where(
                    ProjectMember.project_id == project_id, ProjectMember.user_id == who.user_id
                )
            )
        # A project the caller may not see looks like one that does not exist, whether the
        # reason is a key scoped elsewhere or a site engineer who is not on the project.
        if project is None or not who.can_see_project(project_id):
            raise NotFound(f"project {project_id} not found")
        decision = self.policy.check(who.actor, action, {"is_project_member": member is not None})
        if isinstance(decision, Deny):
            if action == "view_project":
                raise NotFound(f"project {project_id} not found")
            raise PermissionDenied(decision.reason)
        return project

    async def _job_for(self, who: Principal, job_id: str, action: str = "view_project") -> Job:
        async with self.sessions() as session:
            job = await session.get(Job, job_id)
        if job is None:
            raise NotFound(f"job {job_id} not found")
        await self._require_project(who, job.project_id, action)
        return job

    # ---- projects -----------------------------------------------------------------------------

    async def create_project(
        self, who: Principal, name: str, location: str, start_date: date | None = None
    ) -> dict[str, Any]:
        """Create a project; the creator becomes a member."""
        self._require(who, "create_project")
        if not name.strip() or not location.strip():
            raise InvalidRequest("name and location are required")
        now = self.clock.now()
        project = Project(
            id=str(ULID()),
            name=name.strip(),
            location=location.strip(),
            start_date=datetime.combine(start_date, datetime.min.time(), UTC)
            if start_date
            else None,
            settings_json={},
            created_at=now,
            updated_at=now,
        )
        async with self.sessions() as session, session.begin():
            session.add(project)
            session.add(
                ProjectMember(
                    id=str(ULID()),
                    project_id=project.id,
                    user_id=who.user_id,
                    created_at=now,
                    updated_at=now,
                )
            )
        await self.store.append(
            NewEvent("project_created", who.user_id, str(ULID()), {"project_id": project.id})
        )
        return _project(project)

    async def get_project(self, who: Principal, project_id: str) -> dict[str, Any]:
        """One project the caller may see."""
        return _project(await self._require_project(who, project_id, "view_project"))

    async def list_projects(self, who: Principal) -> list[dict[str, Any]]:
        """Every project the caller may see."""
        async with self.sessions() as session:
            rows = (await session.scalars(select(Project).order_by(Project.created_at))).all()
        out = []
        for p in rows:
            if who.can_see_project(p.id):
                try:
                    await self._require_project(who, p.id, "view_project")
                except (PermissionDenied, NotFound):
                    continue
                out.append(_project(p))
        return out

    # ---- jobs ---------------------------------------------------------------------------------

    async def start_job(
        self, who: Principal, project_id: str, text: str, channel: str = "api"
    ) -> dict[str, Any]:
        """Turn plain English into a planned job. Raising a request only needs the lower role."""
        await self._require_project(who, project_id, "view_project")
        self._require(who, "raise_material_request" if channel != "api" else "start_job")
        if not text.strip():
            raise InvalidRequest("the job text is empty")
        if len(text) > 10_000:
            raise InvalidRequest("the job text is too long (limit 10,000 characters)", status=413)
        job_id, trace = str(ULID()), str(ULID())
        await self.store.append(
            NewEvent(
                "job_created",
                who.user_id,
                trace,
                {
                    "project_id": project_id,
                    "requester_id": who.user_id,
                    "channel": channel,
                    "text": text.strip(),
                },
                job_id=job_id,
            )
        )
        result = await self.planning.plan_job(job_id)
        job = await self.get_job(who, job_id)
        job["plan"] = {
            "status": result.status,
            "attempts": result.attempts,
            "skill_gaps": [g.description for g in result.gaps],
        }
        return job

    async def list_jobs(
        self, who: Principal, project_id: str | None = None, limit: int = 20
    ) -> list[dict[str, Any]]:
        """Jobs, newest first (summary only): one project's, or every project the caller sees."""
        if project_id is not None:
            await self._require_project(who, project_id, "view_project")
            project_ids = [project_id]
        else:
            project_ids = [p["id"] for p in await self.list_projects(who)]
        async with self.sessions() as session:
            rows = (
                await session.scalars(
                    select(Job)
                    .where(Job.project_id.in_(project_ids))
                    .order_by(Job.created_at.desc(), Job.id.desc())
                    .limit(min(max(limit, 1), 100))
                )
            ).all()
            counts = (
                await session.execute(
                    select(Task.job_id, Task.status, func.count())
                    .where(Task.job_id.in_([j.id for j in rows]))
                    .group_by(Task.job_id, Task.status)
                )
            ).all()
        done: dict[str, int] = {}
        total: dict[str, int] = {}
        for job_id, status, n in counts:
            total[job_id] = total.get(job_id, 0) + n
            if status == "done":
                done[job_id] = n
        return [
            {
                "id": j.id,
                "project_id": j.project_id,
                "status": j.status,
                "text": j.text,
                "channel": j.channel,
                "created_at": j.created_at.isoformat(),
                "tasks_done": done.get(j.id, 0),
                "tasks_total": total.get(j.id, 0),
            }
            for j in rows
        ]

    async def get_job(self, who: Principal, job_id: str) -> dict[str, Any]:
        """Status, plan, tasks, pending approvals and each finished task's envelope."""
        job = await self._job_for(who, job_id)
        async with self.sessions() as session:
            tasks = (
                await session.scalars(
                    select(Task).where(Task.job_id == job_id).order_by(Task.created_at, Task.id)
                )
            ).all()
            approvals = (
                await session.scalars(
                    select(Approval).where(Approval.job_id == job_id).order_by(Approval.step_index)
                )
            ).all()
        return {
            "id": job.id,
            "project_id": job.project_id,
            "status": job.status,
            "text": job.text,
            "channel": job.channel,
            "requester_id": job.requester_id,
            "plan_version": job.plan_version,
            "tasks": [_task(t) for t in tasks],
            "approvals": [_approval(a) for a in approvals],
        }

    async def confirm_plan(
        self, who: Principal, job_id: str, remove_task_ids: list[str] | None = None
    ) -> dict[str, Any]:
        """Approve a plan that was held for review, optionally dropping some of its tasks."""
        await self._job_for(who, job_id)
        self._require(who, "start_job")
        try:
            await self.planning.confirm_plan(job_id, remove_task_ids or [])
        except PlanEditError as exc:
            raise Conflict(str(exc)) from exc
        return await self.get_job(who, job_id)

    async def set_job_paused(self, who: Principal, job_id: str, *, paused: bool) -> dict[str, Any]:
        """Pause a running job or resume a paused one."""
        job = await self._job_for(who, job_id, "view_project")
        self._require(who, "pause_resume_agent")
        want = "paused" if paused else "running"
        if ACTIONS_ON_JOB.get(job.status) != want:
            raise Conflict(f"job is {job.status}; cannot {'pause' if paused else 'resume'} it")
        await self.store.append(
            NewEvent(
                "job_status_changed", who.user_id, str(ULID()), {"status": want}, job_id=job_id
            )
        )
        return await self.get_job(who, job_id)

    async def events(
        self, who: Principal, job_id: str, after_seq: int = 0, limit: int = 500
    ) -> list[dict[str, Any]]:
        """A job's events after `after_seq`, oldest first."""
        await self._job_for(who, job_id)
        return [
            _event(e)
            for e in await self.store.read(job_id=job_id, after_seq=after_seq, limit=limit)
        ]

    async def latest_seq(self) -> int:
        """The highest event sequence number so far (0 when there are none)."""
        async with self.sessions() as session:
            return int(await session.scalar(select(func.max(Event.seq))) or 0)

    async def stream_events(
        self,
        who: Principal,
        after_seq: int,
        *,
        poll_seconds: float = 0.5,
        max_events: int | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Events the caller may see, as they happen, starting after `after_seq`.

        Visibility is decided per event, so a job created after the client connected is
        covered and another project's events are never sent. Ends after `max_events` if given;
        otherwise runs until the consumer stops iterating (client disconnect).
        """
        seen: dict[str, bool] = {}
        sent = 0
        cursor = after_seq
        while True:
            for event in await self.store.read(after_seq=cursor, limit=200):
                cursor = event.seq
                if not await self._event_visible(who, event, seen):
                    continue
                yield _event(event)
                sent += 1
                if max_events is not None and sent >= max_events:
                    return
            await asyncio.sleep(poll_seconds)

    async def _event_visible(
        self, who: Principal, event: StoredEvent, seen: dict[str, bool]
    ) -> bool:
        project_id: str | None
        if event.job_id is not None:
            if event.job_id not in seen:
                async with self.sessions() as session:
                    job = await session.get(Job, event.job_id)
                seen[event.job_id] = job is not None and await self._can_view(who, job.project_id)
            return seen[event.job_id]
        project_id = event.payload.get("project_id")
        return project_id is not None and await self._can_view(who, project_id)

    async def _can_view(self, who: Principal, project_id: str) -> bool:
        try:
            await self._require_project(who, project_id, "view_project")
        except (PermissionDenied, NotFound):
            return False
        return True

    # ---- documents ----------------------------------------------------------------------------

    async def upload_document(
        self, who: Principal, project_id: str, filename: str, data: bytes
    ) -> dict[str, Any]:
        """Store a CSV, XLSX or PDF. Size, type and content are checked; names are not trusted."""
        await self._require_project(who, project_id, "view_project")
        self._require(who, "upload_document")
        if len(data) > MAX_UPLOAD_BYTES:
            raise InvalidRequest(f"file is larger than {MAX_UPLOAD_BYTES // 2**20} MB", status=413)
        if not data:
            raise InvalidRequest("the file is empty")
        filename = filename.replace("\\", "/").rsplit("/", 1)[-1].strip() or "upload"
        kind = _sniff_content(filename, data)
        doc_id = await self.artifacts.put(filename, data, _MIME[kind])
        now = self.clock.now()
        async with self.sessions() as session, session.begin():
            session.add(
                Document(
                    id=doc_id,
                    project_id=project_id,
                    kind=kind,
                    filename=filename[:300],
                    sha256=hashlib.sha256(data).hexdigest(),
                    path=f"{doc_id}.bin",
                    uploaded_by=who.user_id,
                    created_at=now,
                    updated_at=now,
                )
            )
        await self.store.append(
            NewEvent(
                "document_uploaded",
                who.user_id,
                str(ULID()),
                {"document_id": doc_id, "project_id": project_id, "kind": kind},
            )
        )
        return {"id": doc_id, "kind": kind, "filename": filename, "size": len(data)}

    async def get_artifact(self, who: Principal, artifact_id: str) -> tuple[str, str, bytes]:
        """(filename, mime type, bytes) of a stored file the caller may read."""
        async with self.sessions() as session:
            doc = await session.get(Document, artifact_id)
        if doc is not None:
            await self._require_project(who, doc.project_id, "view_project")
        else:
            self._require(who, "view_project", is_project_member=True)
        try:
            art = await self.artifacts.get(artifact_id)
        except ArtifactNotFound:
            raise NotFound(f"artifact {artifact_id} not found") from None
        return art.name, art.mime, art.data

    # ---- approvals ----------------------------------------------------------------------------

    async def list_approvals(self, who: Principal, *, mine: bool = False) -> list[dict[str, Any]]:
        """Pending approvals; with `mine`, only those this caller could decide right now."""
        async with self.sessions() as session:
            rows = (
                await session.scalars(
                    select(Approval)
                    .where(Approval.status == "pending")
                    .order_by(Approval.created_at)
                )
            ).all()
            jobs = {j.id: j for j in (await session.scalars(select(Job))).all()}
        out = []
        for a in rows:
            job = jobs.get(a.job_id)
            if job is None or not who.can_see_project(job.project_id):
                continue
            step = ApprovalStep(a.required_role, a.amount_limited)  # type: ignore[arg-type]
            verdict = self.policy.can_decide(
                who.actor, a.action, step, {"amount_inr": a.amount_inr}
            )
            if mine and isinstance(verdict, Deny):
                continue
            out.append({**_approval(a), "can_decide": not isinstance(verdict, Deny)})
        return out

    async def decide_approval(
        self,
        who: Principal,
        approval_id: str,
        *,
        approve: bool,
        reason: str | None = None,
        channel: str = "api",
    ) -> dict[str, Any]:
        """Approve or reject one step. The policy engine re-checks role and amount here."""
        async with self.sessions() as session:
            approval = await session.get(Approval, approval_id)
            job = await session.get(Job, approval.job_id) if approval else None
        if approval is None or job is None or not who.can_see_project(job.project_id):
            raise NotFound(f"approval {approval_id} not found")
        from silp_core.executor import ApprovalError, PolicyDenied

        try:
            await self.approvals.decide(
                approval_id, who.actor, approve=approve, channel=channel, reason=reason
            )
        except PolicyDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        except ApprovalError as exc:
            raise Conflict(str(exc)) from exc
        async with self.sessions() as session:
            fresh = await session.get(Approval, approval_id)
        assert fresh is not None  # noqa: S101 - it existed a moment ago
        return _approval(fresh)

    async def get_approval(self, who: Principal, approval_id: str) -> dict[str, Any]:
        """One approval, if the caller may see the project it belongs to."""
        async with self.sessions() as session:
            approval = await session.get(Approval, approval_id)
            job = await session.get(Job, approval.job_id) if approval else None
        if approval is None or job is None or not await self._can_view(who, job.project_id):
            raise NotFound(f"approval {approval_id} not found")
        return _approval(approval)

    async def request_action(self, who: Principal, job_id: str, action: str) -> dict[str, Any]:
        """Ask for an irreversible action on a job. Opens approvals; never executes anything."""
        job = await self._job_for(who, job_id)
        if action not in REQUESTABLE:
            raise InvalidRequest(f"unknown action {action!r}; choose from {sorted(REQUESTABLE)}")
        self._require(who, action)  # may this role ask? the answer is RequireApproval or Deny
        drafted = REQUESTABLE[action]
        async with self.sessions() as session:
            tasks = (
                await session.scalars(
                    select(Task).where(Task.job_id == job_id).order_by(Task.created_at, Task.id)
                )
            ).all()
        for t in tasks:
            if t.skill != action:
                continue
            if t.status == "done":
                raise Conflict(f"{action} already happened on this job")
            if t.status in ("pending", "awaiting_approval", "running", "waiting"):
                async with self.sessions() as session:  # asked before: hand back the same request
                    open_steps = (
                        await session.scalars(
                            select(Approval)
                            .where(Approval.task_id == t.id)
                            .order_by(Approval.step_index)
                        )
                    ).all()
                return {
                    "task_id": t.id,
                    "approval_ids": [a.id for a in open_steps],
                    "status": t.status,
                }
        draft = next(
            (t for t in reversed(tasks) if t.skill == drafted and t.status == "done"), None
        )
        if draft is None or not draft.output_envelope_json:
            raise Conflict(f"there is no finished {drafted} step to {action} yet")
        skill = self.skills.get(action)
        envelope = SilpEnvelope.model_validate(draft.output_envelope_json)
        context = (
            skill.approval_context({draft.id: envelope})
            if isinstance(skill, ApprovalContextProvider)
            else {}
        )
        verdict = self.policy.check(Actor("executor", "service"), action, context)
        if isinstance(verdict, Deny):
            raise PermissionDenied(verdict.reason)
        if not isinstance(verdict, RequireApproval):  # irreversible actions always need a human
            raise Conflict(f"{action} did not ask for approval; refusing to run it directly")
        task_id, trace = str(ULID()), str(ULID())
        await self.store.append(
            NewEvent(
                "plan_revised",
                who.user_id,
                trace,
                {
                    "reason": f"{action} requested by {who.name}",
                    "cancel": [],
                    "tasks": [
                        {
                            "id": task_id,
                            "type": "custom_skill",
                            "skill": action,
                            "status": "awaiting_approval",
                            "description": f"{action} (requested via {who.name})",
                            "deps": [draft.id],
                            "input": {},
                        }
                    ],
                },
                job_id=job_id,
            )
        )
        approval_ids = await self.approvals.open(task_id, action, context)
        if job.status == "done":  # the new task needs a running job to be picked up later
            await self.store.append(
                NewEvent(
                    "job_status_changed", who.user_id, trace, {"status": "running"}, job_id=job_id
                )
            )
        return {"task_id": task_id, "approval_ids": approval_ids, "status": "awaiting_approval"}

    # ---- skills -------------------------------------------------------------------------------

    def list_skills(self) -> list[dict[str, Any]]:
        """Registered skills with their schemas."""
        return [_skill(s) for s in self.skills]

    def get_skill(self, name: str) -> dict[str, Any]:
        """One skill with its schemas."""
        try:
            return _skill(self.skills.get(name))
        except UnknownSkillError as exc:
            raise NotFound(f"no skill named {name!r}") from exc

    async def run_skill(
        self, who: Principal, name: str, payload: dict[str, Any], job_id: str | None = None
    ) -> dict[str, Any]:
        """Run one skill directly and return its envelope. Irreversible skills are refused."""
        self._require(who, "run_skill")
        try:
            skill = self.skills.get(name)
        except UnknownSkillError as exc:
            raise NotFound(f"no skill named {name!r}") from exc
        if skill.irreversible:
            raise PermissionDenied(
                f"{name} is irreversible: ask for it with request_action so a human approves it"
            )
        upstream: dict[str, SilpEnvelope] = {}
        if job_id is not None:  # skills that compare or check results read the job's finished tasks
            await self._job_for(who, job_id)
            async with self.sessions() as session:
                finished = (
                    await session.scalars(
                        select(Task)
                        .where(Task.job_id == job_id, Task.status == "done")
                        .order_by(Task.created_at, Task.id)
                    )
                ).all()
            upstream = {
                t.id: SilpEnvelope.model_validate(t.output_envelope_json)
                for t in finished
                if t.output_envelope_json
            }
        try:
            inp: BaseModel = skill.input_model.model_validate(payload)
        except ValidationError as exc:
            raise InvalidRequest(f"invalid input for {name}: {exc.errors()[0]['msg']}") from exc
        trace = str(ULID())
        ctx = SkillContext(
            clock=self.clock,
            mail=_NoMail(),
            trace_id=trace,
            job_id=job_id or "adhoc",
            task_id=str(ULID()),
            idempotency_key=trace,
            upstream=upstream,
        )
        env = await skill.run(ctx, inp)
        enforce_citations(env)  # a skill that breaks the trust rules is a server fault
        env = apply_handoff_policy(env, threshold=self.confidence_threshold)
        await self.store.append(
            NewEvent(
                "skill_run_adhoc",
                who.user_id,
                trace,
                {"skill": name, "status": env.status, "confidence": env.confidence},
                job_id=job_id,
            )
        )
        return env.model_dump(mode="json")

    async def ask(self, who: Principal, job_id: str, question: str) -> dict[str, Any]:
        """Answer a question about a job from its events (status_qa)."""
        await self._job_for(who, job_id)
        return await self.run_skill(
            who, "status_qa", {"question": question, "job_id": job_id}, job_id
        )

    # ---- metrics and sim ----------------------------------------------------------------------

    async def costs(self, who: Principal) -> dict[str, Any]:
        """Model spend in USD and INR, in total and per model."""
        self._require(who, "view_project", is_project_member=True)
        async with self.sessions() as session:
            rows = (
                await session.execute(
                    select(
                        ModelCall.model,
                        func.count(),
                        func.sum(ModelCall.cost_usd),
                        func.sum(ModelCall.cost_inr),
                        func.sum(ModelCall.prompt_tokens + ModelCall.completion_tokens),
                    ).group_by(ModelCall.model)
                )
            ).all()
        by_model: list[dict[str, Any]] = [
            {
                "model": m,
                "calls": int(n),
                "cost_usd": round(float(u or 0), 6),
                "cost_inr": round(float(i or 0), 4),
                "tokens": int(t or 0),
            }
            for m, n, u, i, t in rows
        ]
        return {
            "total_usd": round(sum(r["cost_usd"] for r in by_model), 6),
            "total_inr": round(sum(r["cost_inr"] for r in by_model), 4),
            "calls": sum(r["calls"] for r in by_model),
            "by_model": by_model,
        }

    async def set_sim_clock(
        self, who: Principal, *, speed: float | None = None, jump_to: datetime | None = None
    ) -> dict[str, Any]:
        """Change simulated-time speed or jump forward. Only in sim mode, only for admins."""
        if not self.sim_mode or not isinstance(self.clock, SimClock):
            raise NotFound("simulation mode is off")
        if who.role != "admin":
            raise PermissionDenied("only an admin may change the clock")
        try:
            if speed is not None:
                self.clock.set_speed(speed)
            if jump_to is not None:
                self.clock.jump_to(jump_to)
        except ValueError as exc:
            raise InvalidRequest(str(exc)) from exc
        return {"now": self.clock.now().isoformat(), "speed": self.clock.speed}


# ---- shaping --------------------------------------------------------------------------------

_MIME = {
    "csv": "text/csv",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
}


def _sniff_content(filename: str, data: bytes) -> str:
    """The kind implied by the name, accepted only if the bytes really look like that kind."""
    try:
        kind = sniff(filename)
    except DocumentError as exc:
        raise InvalidRequest(str(exc), status=415) from exc
    ok = {
        "pdf": data.startswith(b"%PDF-"),
        "xlsx": data.startswith(b"PK") and _is_xlsx(data),
        "csv": b"\x00" not in data[:4096] and _is_text(data),
    }[kind]
    if not ok:
        raise InvalidRequest(f"the file does not look like a real {kind.upper()}", status=415)
    return kind


def _is_xlsx(data: bytes) -> bool:
    try:
        with zipfile.ZipFile(BytesIO(data)) as z:
            return "xl/workbook.xml" in z.namelist()
    except zipfile.BadZipFile:
        return False


def _is_text(data: bytes) -> bool:
    try:
        data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return False
    return True


def _project(p: Project) -> dict[str, Any]:
    return {
        "id": p.id,
        "name": p.name,
        "location": p.location,
        "start_date": p.start_date.date().isoformat() if p.start_date else None,
    }


def _task(t: Task) -> dict[str, Any]:
    return {
        "id": t.id,
        "skill": t.skill,
        "type": t.type,
        "description": t.description,
        "status": t.status,
        "deps": t.deps_json,
        "attempts": t.attempts,
        "envelope": t.output_envelope_json,
    }


def _approval(a: Approval) -> dict[str, Any]:
    return {
        "id": a.id,
        "job_id": a.job_id,
        "task_id": a.task_id,
        "action": a.action,
        "required_role": a.required_role,
        "amount_inr": a.amount_inr,
        "status": a.status,
        "step_index": a.step_index,
        "decided_by": a.decided_by,
        "amount_limited": a.amount_limited,
    }


def _event(e: StoredEvent) -> dict[str, Any]:
    return {
        "seq": e.seq,
        "id": e.id,
        "type": e.type,
        "actor": e.actor,
        "job_id": e.job_id,
        "task_id": e.task_id,
        "ts": e.ts_sim.isoformat(),
        "payload": e.payload,
    }


def _skill(s: Any) -> dict[str, Any]:
    return {
        "name": s.name,
        "version": s.version,
        "description": s.description,
        "irreversible": s.irreversible,
        "approval_action": s.approval_action,
        "input_schema": s.input_model.model_json_schema(),
        "output_schema": s.output_model.model_json_schema(),
    }
