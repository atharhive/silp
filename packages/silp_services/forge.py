"""The Skill Forge as a service: author -> scan -> sandbox -> admin approval -> registry.

Every state change is an event, so the Inventions gallery and the audit log tell the same story.
"""

import shutil
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from ulid import ULID

from silp_core.clock import Clock
from silp_core.errors import Conflict, InvalidRequest, NotFound, PermissionDenied
from silp_core.events import EventStore, NewEvent
from silp_core.skills import SkillRegistry
from silp_core.skills.base import UnknownSkillError
from silp_db.models import Event, Skill
from silp_forge import ForgePackage, InventedSkill, Sandbox, read_package, scan, write_package
from silp_forge.author import ForgeAuthor
from silp_services.auth import Principal

CAN_INVENT = frozenset({"admin", "project_manager"})


def _row(
    s: Skill, uses: int = 0, files: bool = False, directory: Path | None = None
) -> dict[str, Any]:
    report = s.test_report_json or {}
    out: dict[str, Any] = {
        "id": s.id,
        "name": s.name,
        "version": s.version,
        "status": s.status,
        "origin": s.origin,
        "created_at": s.created_at.isoformat(),
        "approved_by": report.get("approved_by"),
        "decided_at": report.get("decided_at"),
        "decision_reason": report.get("decision_reason"),
        "description": report.get("description", ""),
        "sandbox_level": report.get("sandbox_level"),
        "scan": report.get("scan", []),
        "tests": report.get("tests"),
        "risk_notes": report.get("risk_notes", []),
        "uses": uses,
    }
    if files and directory is not None and directory.exists():
        out["files"] = read_package(directory)
    return out


class ForgeService:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        store: EventStore,
        clock: Clock,
        registry: SkillRegistry,
        root: Path,
        author: ForgeAuthor | None,
        sandbox: Sandbox | None = None,
    ) -> None:
        self._sessions, self._store, self._clock = sessions, store, clock
        self._registry, self._root, self._author = registry, root, author
        self._sandbox = sandbox or Sandbox()

    # ---- reading ------------------------------------------------------------------------------

    async def _uses(self, session: AsyncSession) -> dict[str, int]:
        rows = (
            await session.execute(select(Event.payload_json).where(Event.type == "skill_finished"))
        ).all()
        counts: dict[str, int] = {}
        for (payload,) in rows:
            name = (payload or {}).get("skill")
            if name:
                counts[name] = counts.get(name, 0) + 1
        return counts

    async def list(self, who: Principal) -> list[dict[str, Any]]:
        if who.role == "service":
            raise PermissionDenied("a service key may not browse inventions")
        async with self._sessions() as session:
            rows = (
                await session.scalars(
                    select(Skill)
                    .where(Skill.origin == "invented")
                    .order_by(Skill.created_at.desc())
                )
            ).all()
            uses = await self._uses(session)
        return [_row(r, uses.get(r.name, 0)) for r in rows]

    async def get(self, who: Principal, skill_id: str) -> dict[str, Any]:
        async with self._sessions() as session:
            row = await session.get(Skill, skill_id)
            uses = await self._uses(session) if row else {}
        if row is None or row.origin != "invented":
            raise NotFound(f"invention {skill_id} not found")
        return _row(row, uses.get(row.name, 0), files=True, directory=Path(row.path))

    # ---- authoring ----------------------------------------------------------------------------

    async def invent(
        self,
        who: Principal,
        description: str,
        example_input: dict[str, Any] | None = None,
        expected_output: str = "",
    ) -> dict[str, Any]:
        """Ask the author for a package for this gap, then run it through `submit`."""
        if who.role not in CAN_INVENT:
            raise PermissionDenied(f"role {who.role} may not ask for a new skill")
        if not description.strip():
            raise InvalidRequest("describe what the skill should do")
        if self._author is None:
            raise InvalidRequest(
                "no model is configured to write skills: set OPENROUTER_API_KEY", status=503
            )
        await self._log("skill_gap_detected", who.user_id, {"description": description.strip()})
        pkg = await self._author.write(description.strip(), example_input or {}, expected_output)
        return await self.submit(who, pkg)

    async def submit(self, who: Principal, pkg: ForgePackage) -> dict[str, Any]:
        """Scan, test in the sandbox (one repair attempt), then queue for the admin if it passes."""
        if who.role not in CAN_INVENT and who.role != "service":
            raise PermissionDenied(f"role {who.role} may not submit skills")
        try:
            builtin = self._registry.get(pkg.name)
        except UnknownSkillError:
            builtin = None
        if builtin is not None and not isinstance(builtin, InventedSkill):
            raise Conflict(f"{pkg.name!r} is a built-in skill and cannot be replaced")
        report, status = await self._check(pkg)
        if status != "pending_approval" and self._author is not None:
            await self._log(
                "skill_repair_attempted",
                who.user_id,
                {"name": pkg.name, "problem": _problem(report)},
            )
            pkg = await self._author.repair(pkg, _problem(report))
            if pkg.name == (builtin.name if builtin else pkg.name):
                report, status = await self._check(pkg)
        async with self._sessions() as session:
            count = (
                await session.scalar(
                    select(func.count()).select_from(Skill).where(Skill.name == pkg.name)
                )
                or 0
            )
        version = f"1.{count}.0"
        directory = write_package(self._root, pkg, version)
        now = self._clock.now()
        report |= {"description": pkg.description, "risk_notes": pkg.risk_notes}
        row = Skill(
            id=str(ULID()),
            name=pkg.name,
            version=version,
            origin="invented",
            status=status,
            path=str(directory),
            test_report_json=report,
            approved_by=None,
            created_at=now,
            updated_at=now,
        )
        async with self._sessions() as session, session.begin():
            session.add(row)
        await self._log(
            "skill_invented" if status == "pending_approval" else "skill_rejected_by_checks",
            who.user_id,
            {"skill_id": row.id, "name": pkg.name, "version": version, "status": status},
        )
        return _row(row, 0, files=True, directory=directory)

    async def _check(self, pkg: ForgePackage) -> tuple[dict[str, Any], str]:
        findings = scan(pkg.skill_py, pkg.test_py)
        report: dict[str, Any] = {
            "scan": [
                {"severity": f.severity, "rule": f.rule, "line": f.line, "message": f.message}
                for f in findings
            ],
            "tests": None,
            "sandbox_level": await self._sandbox.level(),
        }
        if any(f.severity == "error" for f in findings):
            return report, "rejected_by_scan"
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            staged = write_package(Path(tmp), pkg)
            done = await self._sandbox.run("test", staged)
        report["tests"] = {
            "ok": done.ok,
            "output": done.output,
            "detail": done.detail,
            "duration_ms": done.duration_ms,
            "timed_out": done.timed_out,
        }
        report["sandbox_level"] = done.level
        return report, "pending_approval" if done.ok else "tests_failed"

    # ---- approval -----------------------------------------------------------------------------

    async def decide(
        self, who: Principal, skill_id: str, approve: bool, reason: str | None = None
    ) -> dict[str, Any]:
        """Only an admin, and only for a skill whose checks passed (FR-29)."""
        if who.role != "admin":
            raise PermissionDenied("only an admin may activate or reject a skill")
        if not approve and not (reason or "").strip():
            raise InvalidRequest("say why you are rejecting it")
        async with self._sessions() as session, session.begin():
            row = await session.get(Skill, skill_id)
            if row is None or row.origin != "invented":
                raise NotFound(f"invention {skill_id} not found")
            if row.status != "pending_approval":
                raise Conflict(f"this skill is {row.status}, not waiting for approval")
            report = dict(row.test_report_json or {})
            report |= {
                "approved_by": who.user_id,
                "decided_at": self._clock.now().isoformat(),
                "decision_reason": reason,
            }
            row.test_report_json = report
            row.status = "active" if approve else "rejected"
            row.updated_at = self._clock.now()
            name, version, path = row.name, row.version, row.path
        if approve:
            self._activate(name, version, report.get("description", ""), Path(path))
        await self._log(
            "skill_activated" if approve else "skill_rejected",
            who.user_id,
            {"skill_id": skill_id, "name": name, "version": version, "reason": reason},
        )
        return await self.get(who, skill_id)

    def _activate(self, name: str, version: str, description: str, directory: Path) -> None:
        self._registry.register(InventedSkill(name, version, description, directory, self._sandbox))

    async def load_active(self) -> int:
        """Register every approved skill (newest version per name), at start and from the worker."""
        async with self._sessions() as session:
            rows = (
                await session.scalars(
                    select(Skill)
                    .where(Skill.origin == "invented", Skill.status == "active")
                    .order_by(Skill.created_at)
                )
            ).all()
        loaded = 0
        for r in rows:
            try:
                current = self._registry.get(r.name)
            except UnknownSkillError:
                current = None
            if isinstance(current, InventedSkill) and current.version == r.version:
                continue
            if current is not None and not isinstance(current, InventedSkill):
                continue  # never shadow a built-in
            self._activate(
                r.name, r.version, (r.test_report_json or {}).get("description", ""), Path(r.path)
            )
            loaded += 1
        return loaded

    async def _log(self, type_: str, actor: str, payload: dict[str, Any]) -> None:
        await self._store.append(NewEvent(type_, actor, str(ULID()), payload))

    def remove_files(self, name: str) -> None:  # for tests and cleanup only
        shutil.rmtree(self._root / name, ignore_errors=True)


def _problem(report: dict[str, Any]) -> str:
    errors = [f["message"] for f in report.get("scan", []) if f["severity"] == "error"]
    if errors:
        return "static scan: " + "; ".join(errors)
    tests = report.get("tests") or {}
    return f"tests failed: {tests.get('output')} {tests.get('detail')}"
