"""Read models and admin actions for the web console.

Everything here goes through SilpApp's permission helpers, so a page can never show more than
the REST API already allows for the same key.
"""

from collections import defaultdict
from typing import Any

from sqlalchemy import func, select
from ulid import ULID

from silp_adapters.artifacts import ArtifactNotFound
from silp_core.clock import SimClock
from silp_core.errors import InvalidRequest, NotFound, PermissionDenied
from silp_core.events import NewEvent, StoredEvent
from silp_core.policy import Deny, edited
from silp_db.models import ApiKey, Document, Job, ModelCall, Task, User
from silp_services.app import SilpApp, _event
from silp_services.auth import Principal
from silp_services.reports import audit_csv, percentile, preview_rows

FINISHED = ("done", "failed", "cancelled")
RISK_LEVELS = ("high", "critical")
ALERT_SCAN = 400  # how many recent events the overview looks through for alerts
APPROVER_ROLES = ("project_manager", "finance", "admin")


class ConsoleService:
    """What the Command Center shows beyond plain jobs and approvals."""

    def __init__(self, app: SilpApp) -> None:
        self._app = app

    # ---- overview -----------------------------------------------------------------------------

    async def overview(self, who: Principal) -> dict[str, Any]:
        """Active jobs, my approvals, today's spend and recent alerts."""
        app = self._app
        jobs = await app.list_jobs(who, None, 100)
        active = [j for j in jobs if j["status"] not in FINISHED]
        mine = await app.list_approvals(who, mine=True)
        project_of = {j["id"]: j["project_id"] for j in jobs}
        alerts = await self._alerts(who, set(project_of))
        return {
            "now": app.clock.now().isoformat(),
            "active_jobs": active,
            "jobs_total": len(jobs),
            # Each carries its project so the page can follow the project switcher.
            "approvals_mine": [{**a, "project_id": project_of.get(a["job_id"])} for a in mine],
            "spend_today_inr": await self._spend_today(who),
            "alerts": [{**a, "project_id": project_of.get(a["job_id"])} for a in alerts],
        }

    async def _spend_today(self, who: Principal) -> float:
        now = self._app.clock.now()
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        allowed = await self._allowed_job_ids(who)
        async with self._app.sessions() as session:
            rows = (
                await session.execute(
                    select(ModelCall.job_id, func.sum(ModelCall.cost_inr))
                    .where(ModelCall.created_at >= start)
                    .group_by(ModelCall.job_id)
                )
            ).all()
        return round(
            sum(float(v or 0) for job_id, v in rows if self._call_visible(who, job_id, allowed)), 4
        )

    async def _alerts(self, who: Principal, visible_jobs: set[str]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for e in await self._app.store.recent(limit=ALERT_SCAN):
            if e.job_id is None or e.job_id not in visible_jobs:
                continue
            alert = _alert_for(e)
            if alert:
                out.append(alert)
            if len(out) >= 10:
                break
        return out

    # ---- audit log ----------------------------------------------------------------------------

    async def audit(
        self,
        who: Principal,
        *,
        before_seq: int | None = None,
        limit: int = 100,
        type: str | None = None,
        actor: str | None = None,
        job_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Events the caller may see, newest first. Admins also see system events."""
        limit = min(max(limit, 1), 1000)
        project_of: dict[str, str | None] = {}
        may_view: dict[str, bool] = {}
        out: list[dict[str, Any]] = []
        cursor = before_seq
        for _ in range(20):  # looks through at most 20 pages, so a rare filter cannot run forever
            page = await self._app.store.recent(
                before_seq=cursor, limit=500, type=type, actor=actor, job_id=job_id
            )
            if not page:
                break
            for e in page:
                cursor = e.seq
                project_id = await self._project_for(e, project_of)
                if project_id is None:  # system events: admins with an unrestricted key only
                    visible = who.role == "admin" and not who.project_scope
                else:
                    if project_id not in may_view:
                        may_view[project_id] = await self._app._can_view(who, project_id)
                    visible = may_view[project_id]
                if visible:
                    out.append({**_event(e), "project_id": project_id})
                    if len(out) >= limit:
                        return out
        return out

    async def _project_for(self, e: StoredEvent, cache: dict[str, str | None]) -> str | None:
        """The project an event belongs to: its job's, or the one named in its payload."""
        if e.job_id is None:
            value = e.payload.get("project_id")
            return value if isinstance(value, str) else None
        if e.job_id not in cache:
            async with self._app.sessions() as session:
                job = await session.get(Job, e.job_id)
            cache[e.job_id] = job.project_id if job else None
        return cache[e.job_id]

    async def audit_csv(self, who: Principal, **filters: Any) -> str:
        """The audit log for export."""
        return audit_csv(await self.audit(who, **{"limit": 1000, **filters}))

    # ---- files --------------------------------------------------------------------------------

    async def documents(
        self, who: Principal, project_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Uploaded documents the caller may see, newest first, with a version per file name."""
        if project_id is not None:
            await self._app._require_project(who, project_id, "view_project")
            allowed = {project_id}
        else:
            allowed = {p["id"] for p in await self._app.list_projects(who)}
        async with self._app.sessions() as session:
            rows = (
                await session.scalars(
                    select(Document)
                    .where(Document.project_id.in_(allowed))
                    .order_by(Document.created_at, Document.id)
                )
            ).all()
        versions: dict[tuple[str, str], int] = defaultdict(int)
        out = []
        for d in rows:  # oldest first, so version numbers count up
            versions[(d.project_id, d.filename)] += 1
            out.append(
                {
                    "id": d.id,
                    "project_id": d.project_id,
                    "filename": d.filename,
                    "kind": d.kind,
                    "sha256": d.sha256,
                    "uploaded_by": d.uploaded_by,
                    "created_at": d.created_at.isoformat(),
                    "version": versions[(d.project_id, d.filename)],
                }
            )
        return out[::-1]

    async def preview(self, who: Principal, artifact_id: str) -> dict[str, Any]:
        """The first rows of a CSV or XLSX the caller may read."""
        name, _, data = await self._app.get_artifact(who, artifact_id)
        return {"filename": name, **preview_rows(name, data)}

    # ---- bid comparison -----------------------------------------------------------------------

    async def bids(self, who: Principal, job_id: str) -> dict[str, Any]:
        """The job's latest bid comparison, shaped for a table, or NotFound if none yet."""
        await self._app._job_for(who, job_id)
        done = await self._done_envelopes(job_id)
        levelled = [(tid, env) for tid, skill, env in done if skill == "bid_leveler"]
        if not levelled:
            raise NotFound(f"job {job_id} has no bid comparison yet")
        task_id, env = levelled[-1]
        data = env.get("data", {})
        comparison = data.get("comparison", {})
        names: dict[str, str] = {}
        lead: dict[str, int] = {}
        lines: dict[str, dict[str, Any]] = {}
        for _, skill, e in done:
            body = e.get("data", {})
            if skill == "parse_quote" and "quote" in body:
                q = body["quote"]
                names[q["vendor_id"]] = q["vendor_name"]
                lead[q["vendor_id"]] = max(
                    (i.get("lead_time_days", 0) for i in q["items"]), default=0
                )
            if skill == "bom_extractor":
                for i in body.get("items", []):
                    lines[i["line_id"]] = {
                        "line_id": i["line_id"],
                        "description": i["description"],
                        "quantity": i["quantity"],
                        "unit": i["unit"],
                    }
        ranking = {r["vendor_id"]: (n + 1, r) for n, r in enumerate(comparison.get("ranking", []))}
        totals = comparison.get("totals", {})
        gaps = comparison.get("scope_gaps", {})
        vendors = [
            {
                "id": v,
                "name": names.get(v, v),
                "total_inr": totals.get(v),
                "lead_time_days": lead.get(v),
                "gaps": gaps.get(v, []),
                "rank": ranking[v][0] if v in ranking else None,
                "complete": ranking[v][1]["complete"] if v in ranking else not gaps.get(v),
                "reasons": ranking[v][1]["reasons"] if v in ranking else [],
            }
            for v in sorted(names or totals, key=lambda v: ranking.get(v, (99,))[0])
        ]
        return {
            "job_id": job_id,
            "task_id": task_id,
            "status": env.get("status"),
            "confidence": env.get("confidence"),
            "recommendation": comparison.get("recommendation"),
            "basis": comparison.get("basis"),
            "vendors": vendors,
            "lines": [
                lines.get(r["line_id"], {"line_id": r["line_id"]})
                for r in comparison.get("rows", [])
            ],
            "rows": comparison.get("rows", []),
            "claims": env.get("claims", []),
            "citations": env.get("citations", []),
            "warnings": env.get("warnings", []),
            "artifact_id": data.get("artifact_document_id"),
        }

    async def job_file(
        self, who: Principal, job_id: str, artifact_id: str
    ) -> tuple[str, str, bytes]:
        """A file a job's skills generated (such as the comparison spreadsheet)."""
        await self._app._job_for(who, job_id)
        generated = {
            e.get("data", {}).get("artifact_document_id")
            for _, _, e in await self._done_envelopes(job_id)
        }
        if artifact_id not in generated:
            raise NotFound(f"job {job_id} has no file {artifact_id}")
        try:
            art = await self._app.artifacts.get(artifact_id)
        except ArtifactNotFound:
            raise NotFound(f"file {artifact_id} not found") from None
        return art.name, art.mime, art.data

    async def _done_envelopes(self, job_id: str) -> list[tuple[str, str, dict[str, Any]]]:
        async with self._app.sessions() as session:
            tasks = (
                await session.scalars(
                    select(Task)
                    .where(Task.job_id == job_id, Task.status == "done")
                    .order_by(Task.created_at, Task.id)
                )
            ).all()
        return [(t.id, t.skill, t.output_envelope_json) for t in tasks if t.output_envelope_json]

    # ---- team and policy ----------------------------------------------------------------------

    async def users(self, who: Principal) -> list[dict[str, Any]]:
        """Everyone with an account. Admin only."""
        self._require_admin(who)
        async with self._app.sessions() as session:
            users = (await session.scalars(select(User).order_by(User.created_at, User.id))).all()
            key_rows = await session.execute(
                select(ApiKey.user_id, func.count())
                .where(ApiKey.revoked_at.is_(None))
                .group_by(ApiKey.user_id)
            )
            keys = {user_id: n for user_id, n in key_rows.all()}
        return [
            {
                "id": u.id,
                "name": u.name,
                "email": u.email,
                "role": u.role,
                "is_active": u.is_active,
                "telegram_linked": u.telegram_user_id is not None,
                "active_keys": keys.get(u.id, 0),
            }
            for u in users
        ]

    async def policy(self, who: Principal) -> dict[str, Any]:
        """The current approval policy. Visible to anyone who can approve."""
        if who.role not in APPROVER_ROLES:
            raise PermissionDenied("only approvers can see the approval policy")
        cfg = self._app.policy.config
        return {
            "limits_inr": cfg.limits_inr.model_dump(),
            "escalation_hours": cfg.escalation_hours,
            "first_time_vendor_role": cfg.first_time_vendor_role,
            "always_human": list(cfg.always_human),
            "rules": [r.model_dump(exclude_none=True) for r in cfg.rules],
            "load_error": self._app.policy.load_error,
            "can_edit": who.role == "admin",
        }

    async def set_policy(
        self,
        who: Principal,
        *,
        project_manager: int,
        finance: int,
        escalation_hours: int,
        first_time_vendor_role: str,
    ) -> dict[str, Any]:
        """Change the PO limits and escalation time. Admin only; recorded in the audit log."""
        self._require_admin(who)
        if first_time_vendor_role not in APPROVER_ROLES:
            raise InvalidRequest(f"first-time vendor approval must be one of {APPROVER_ROLES}")
        before = self._app.policy.config
        try:
            new = edited(
                before,
                project_manager=project_manager,
                finance=finance,
                escalation_hours=escalation_hours,
                first_time_vendor_role=first_time_vendor_role,  # type: ignore[arg-type]
            )
        except ValueError as exc:
            raise InvalidRequest(str(exc)) from exc
        self._app.policy.apply(new)
        await self._app.store.append(
            NewEvent(
                "policy_updated",
                who.user_id,
                str(ULID()),
                {
                    "before": {
                        "limits_inr": before.limits_inr.model_dump(),
                        "escalation_hours": before.escalation_hours,
                        "first_time_vendor_role": before.first_time_vendor_role,
                    },
                    "after": {
                        "limits_inr": new.limits_inr.model_dump(),
                        "escalation_hours": new.escalation_hours,
                        "first_time_vendor_role": new.first_time_vendor_role,
                    },
                },
            )
        )
        return await self.policy(who)

    def _require_admin(self, who: Principal) -> None:
        if isinstance(self._app.policy.check(who.actor, "manage_users"), Deny):
            raise PermissionDenied("only an admin may do this")

    # ---- costs and clock ----------------------------------------------------------------------

    async def costs(self, who: Principal) -> dict[str, Any]:
        """Spend per model, provider, job and skill; latency percentiles; spend per day."""
        base = await self._app.costs(who)  # also checks the caller may see costs at all
        allowed = await self._allowed_job_ids(who)
        async with self._app.sessions() as session:
            calls = (
                await session.scalars(
                    select(ModelCall).order_by(ModelCall.created_at.desc()).limit(20000)
                )
            ).all()
            skill_rows = await session.execute(
                select(Task.id, Task.skill).where(
                    Task.id.in_([c.task_id for c in calls if c.task_id])
                )
            )
            skills = {task_id: skill for task_id, skill in skill_rows.all()}
        calls = [c for c in calls if self._call_visible(who, c.job_id, allowed)]
        by_provider: dict[str, dict[str, Any]] = {}
        by_job: dict[str, float] = defaultdict(float)
        by_skill: dict[str, float] = defaultdict(float)
        by_day: dict[str, float] = defaultdict(float)
        latency: dict[str, list[int]] = defaultdict(list)
        for c in calls:
            mode = "offline" if c.provider == "ollama" else "cloud"
            row = by_provider.setdefault(
                c.provider, {"provider": c.provider, "mode": mode, "calls": 0, "cost_inr": 0.0}
            )
            row["calls"] += 1
            row["cost_inr"] += c.cost_inr
            if c.job_id:
                by_job[c.job_id] += c.cost_inr
            by_skill[skills.get(c.task_id or "", "(planner and other)")] += c.cost_inr
            by_day[c.created_at.date().isoformat()] += c.cost_inr
            latency[c.model].append(c.latency_ms)
        everything = [ms for v in latency.values() for ms in v]
        return {
            **base,
            "failed_calls": sum(1 for c in calls if not c.ok),
            "by_provider": [
                {**r, "cost_inr": round(r["cost_inr"], 4)} for r in by_provider.values()
            ],
            "by_job": _top(by_job),
            "by_skill": _top(by_skill),
            "by_day": [{"day": d, "cost_inr": round(v, 4)} for d, v in sorted(by_day.items())][
                -30:
            ],
            "latency_ms": {
                "p50": percentile(everything, 50),
                "p95": percentile(everything, 95),
                "by_model": [
                    {
                        "model": m,
                        "p50": percentile(v, 50),
                        "p95": percentile(v, 95),
                        "calls": len(v),
                    }
                    for m, v in sorted(latency.items())
                ],
            },
        }

    async def _allowed_job_ids(self, who: Principal) -> set[str] | None:
        """Jobs whose spend the caller may see, or None when the caller sees everything."""
        if not who.project_scope and who.role == "admin":
            return None
        projects = {p["id"] for p in await self._app.list_projects(who)}
        async with self._app.sessions() as session:
            ids = (await session.scalars(select(Job.id).where(Job.project_id.in_(projects)))).all()
        return set(ids)

    @staticmethod
    def _call_visible(who: Principal, job_id: str | None, allowed: set[str] | None) -> bool:
        if allowed is None:
            return True
        return job_id in allowed if job_id else False

    def clock(self) -> dict[str, Any]:
        """The clock the system is running on."""
        clock = self._app.clock
        return {
            "sim_mode": self._app.sim_mode,
            "now": clock.now().isoformat(),
            "speed": clock.speed if isinstance(clock, SimClock) else 1.0,
        }


def _top(values: dict[str, float], n: int = 10) -> list[dict[str, Any]]:
    ranked = sorted(values.items(), key=lambda kv: kv[1], reverse=True)[:n]
    return [{"key": k, "cost_inr": round(v, 4)} for k, v in ranked]


def _alert_for(e: StoredEvent) -> dict[str, Any] | None:
    """A short, plain alert for events a person should look at, else None."""
    base = {"seq": e.seq, "ts": e.ts_sim.isoformat(), "job_id": e.job_id}
    if e.type == "handoff_requested":
        question = str(e.payload.get("question", "A step needs a person"))
        return {**base, "severity": "attention", "title": question}
    if e.type == "job_status_changed" and e.payload.get("status") == "failed":
        return {**base, "severity": "danger", "title": "A job failed"}
    if e.type == "task_status_changed" and e.payload.get("status") == "done":
        env = e.payload.get("output_envelope") or {}
        risks = [
            r for r in (env.get("data") or {}).get("risks", []) if r.get("level") in RISK_LEVELS
        ]
        if risks:
            worst = "critical" if any(r["level"] == "critical" for r in risks) else "high"
            n = len(risks)
            return {
                **base,
                "severity": "danger" if worst == "critical" else "warning",
                "title": f"{n} lead-time risk{'s' if n != 1 else ''} ({worst})",
            }
        if env.get("skill") == "check_delays" and env.get("warnings"):
            return {**base, "severity": "warning", "title": str(env["warnings"][0])}
    return None
