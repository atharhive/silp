"""BotService: what the Telegram bot says and does, with no Telegram types in it.

Every action runs as the linked Silp user through SilpApp, so a button press is checked exactly
like an API call. The aiogram layer in bot.py only moves text and buttons back and forth.
Replies are plain text: material and vendor names come from outside and must never be parsed as
formatting.
"""

import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select

from silp_core.errors import AuthError, SilpError
from silp_core.events import StoredEvent
from silp_core.policy import ApprovalStep, Deny
from silp_db.models import Approval, Job, User
from silp_schemas import SilpEnvelope
from silp_services.admin import AdminService
from silp_services.app import SilpApp
from silp_services.auth import Principal

QUESTION_WORDS = ("what", "where", "when", "which", "who", "why", "how", "is ", "are ", "has ",
                  "have ", "did ", "does ", "do ", "status", "any ")  # fmt: skip
APPROVAL_WORDS = {"approve", "approved", "yes", "ok", "okay", "reject", "rejected", "no", "deny"}
HELP = (
    "I help run procurement for your sites.\n\n"
    "/projects  your projects\n"
    "/use <project>  choose the project to work in\n"
    "/request <text>  ask for materials (or just type it)\n"
    "/status [job]  how a job is going\n"
    "/approvals  what is waiting for you\n"
    "/help  this message\n\n"
    "Ask a question about a job by ending it with ?\n"
    "Send a BOQ (CSV, Excel or PDF) and I will offer to read it."
)


@dataclass(frozen=True)
class Button:
    """An inline button; `data` comes back to handle_callback (at most 64 bytes)."""

    label: str
    data: str


@dataclass(frozen=True)
class Reply:
    """Text and optional buttons for one message."""

    text: str
    buttons: tuple[Button, ...] = ()


@dataclass(frozen=True)
class Notification:
    """A message the bot sends on its own."""

    telegram_user_id: int
    reply: Reply


@dataclass
class BotService:
    """Commands, intent routing, button handling and proactive notifications."""

    app: SilpApp
    admin: AdminService
    selected: dict[int, str] = field(default_factory=dict)  # telegram user -> project id

    # ---- identity ----------

    async def _who(self, telegram_user_id: int) -> Principal:
        return await self.app.auth.principal_for_telegram(telegram_user_id)

    async def handle_start(self, telegram_user_id: int, code: str | None) -> Reply:
        """`/start <code>` links this Telegram account to a Silp user."""
        if not code:
            try:
                who = await self._who(telegram_user_id)
            except AuthError:
                return Reply(
                    "Hello! To start, ask your Silp admin for a link code and send /start <code>."
                )
            return Reply(f"Welcome back, {who.name}. Send /help to see what I can do.")
        try:
            who = await self.admin.redeem_link_code(code, telegram_user_id)
        except SilpError as exc:
            return Reply(f"I could not link this account: {exc}")
        return Reply(f"Linked. You are {who.name} ({who.role}). Send /projects to begin.")

    # ---- commands ----------

    async def handle_command(self, telegram_user_id: int, command: str, arg: str = "") -> Reply:
        """Run a slash command (without the slash)."""
        if command == "start":
            return await self.handle_start(telegram_user_id, arg.strip() or None)
        if command == "help":
            return Reply(HELP)
        try:
            who = await self._who(telegram_user_id)
            match command:
                case "projects":
                    return await self._projects(telegram_user_id, who)
                case "use":
                    return await self._use(telegram_user_id, who, arg)
                case "request":
                    return await self._request(telegram_user_id, who, arg)
                case "status":
                    return await self._status(telegram_user_id, who, arg.strip())
                case "approvals":
                    return await self._approvals(who)
                case _:
                    return Reply("I do not know that command. Send /help.")
        except SilpError as exc:
            return Reply(str(exc))

    async def _projects(self, tg: int, who: Principal) -> Reply:
        projects = await self.app.list_projects(who)
        if not projects:
            return Reply("You have no projects yet.")
        current = self.selected.get(tg)
        lines = [
            f"{'→ ' if p['id'] == current else '  '}{p['name']} ({p['location']})" for p in projects
        ]
        return Reply("Your projects:\n" + "\n".join(lines) + "\n\nChoose one with /use <name>.")

    async def _use(self, tg: int, who: Principal, arg: str) -> Reply:
        wanted = arg.strip().lower()
        if not wanted:
            return Reply("Say which project: /use <name>. See /projects.")
        projects = await self.app.list_projects(who)
        hits = [
            p for p in projects if wanted in p["name"].lower() or p["id"].lower().startswith(wanted)
        ]
        exact = [p for p in hits if p["name"].lower() == wanted]
        hits = exact or hits
        if not hits:
            return Reply(f"No project matches {arg.strip()!r}. See /projects.")
        if len(hits) > 1:
            names = ", ".join(p["name"] for p in hits)
            return Reply(f"That matches several projects ({names}). Be more specific.")
        self.selected[tg] = hits[0]["id"]
        return Reply(f"Working in {hits[0]['name']} now.")

    async def _project_id(self, tg: int, who: Principal) -> str | None:
        """The chosen project, or the only one this user can see."""
        if tg in self.selected:
            return self.selected[tg]
        projects = await self.app.list_projects(who)
        if len(projects) == 1:
            only = str(projects[0]["id"])
            self.selected[tg] = only
            return only
        return None

    async def _choose_project_reply(self, who: Principal) -> Reply:
        if not await self.app.list_projects(who):
            return Reply("You are not on any project yet. Ask your project manager to add you.")
        return Reply("Choose a project first with /use <name>. See /projects.")

    async def _request(self, tg: int, who: Principal, text: str) -> Reply:
        if not text.strip():
            return Reply("Tell me what you need, e.g. /request 40 MT TMT bars at Baner by 20 Jan.")
        project_id = await self._project_id(tg, who)
        if project_id is None:
            return await self._choose_project_reply(who)
        job = await self.app.start_job(who, project_id, text, channel="telegram")
        plan = job.get("plan", {})
        if job["status"] != "running":
            return Reply(
                f"I noted it (job {job['id'][-6:]}) but the plan needs a person to look at it: "
                f"it is {job['status']}."
            )
        steps = ", ".join(t["description"] or t["skill"] for t in job["tasks"][:6])
        gaps = plan.get("skill_gaps") or []
        extra = f"\nI cannot do yet: {'; '.join(gaps)}." if gaps else ""
        return Reply(
            f"On it (job {job['id'][-6:]}). Plan: {steps}.{extra}\nCheck /status any time."
        )

    async def _status(self, tg: int, who: Principal, arg: str) -> Reply:
        job_id = await self._resolve_job(tg, who, arg)
        if job_id is None:
            return Reply("I could not find that job. Start one with /request.")
        return Reply(format_job(await self.app.get_job(who, job_id)))

    async def _resolve_job(self, tg: int, who: Principal, arg: str) -> str | None:
        project_id = await self._project_id(tg, who)
        if project_id is None:
            return None
        jobs = await self.app.list_jobs(who, project_id)
        if not arg:
            return str(jobs[0]["id"]) if jobs else None
        return next(
            (str(j["id"]) for j in jobs if str(j["id"]).endswith(arg) or j["id"] == arg), None
        )

    async def _approvals(self, who: Principal) -> Reply:
        mine = [a for a in await self.app.list_approvals(who, mine=True) if a["can_decide"]]
        if not mine:
            return Reply("Nothing is waiting for you.")
        first = mine[0]
        more = f"\n({len(mine) - 1} more after this one.)" if len(mine) > 1 else ""
        return approval_prompt(first, more)

    # ---- free text, documents ----------

    async def handle_text(self, telegram_user_id: int, text: str) -> Reply:
        """Route free text: an approval word, a question, or a request."""
        text = text.strip()
        if not text:
            return Reply("Send /help to see what I can do.")
        try:
            who = await self._who(telegram_user_id)
        except AuthError:
            return Reply(
                "I do not know you yet. Ask your admin for a link code and send /start <code>."
            )
        try:
            lowered = text.lower().rstrip("!. ")
            if lowered in APPROVAL_WORDS:
                # Approvals need a deliberate button press, never a stray "yes" in free text.
                reply = await self._approvals(who)
                return Reply("Please use the buttons to decide.\n\n" + reply.text, reply.buttons)
            if text.endswith("?") or lowered.startswith(QUESTION_WORDS):
                return await self._question(telegram_user_id, who, text)
            return await self._request(telegram_user_id, who, text)
        except SilpError as exc:
            return Reply(str(exc))

    async def _question(self, tg: int, who: Principal, text: str) -> Reply:
        job_id = await self._resolve_job(tg, who, "")
        if job_id is None:
            return Reply("I have no job to answer about yet. Start one with /request.")
        env = await self.app.ask(who, job_id, text)
        return Reply(format_answer(env))

    async def handle_document(self, telegram_user_id: int, filename: str, data: bytes) -> Reply:
        """Store an uploaded file in the current project and offer to read it."""
        try:
            who = await self._who(telegram_user_id)
            project_id = await self._project_id(telegram_user_id, who)
            if project_id is None:
                return await self._choose_project_reply(who)
            doc = await self.app.upload_document(who, project_id, filename, data)
        except SilpError as exc:
            return Reply(f"I could not store that file: {exc}")
        return Reply(
            f"Stored {doc['filename']} ({doc['size']} bytes). Extract the bill of materials?",
            (Button("Extract BOM", f"bom:{doc['id']}"),),
        )

    # ---- buttons ----------

    async def handle_callback(self, telegram_user_id: int, data: str) -> Reply:
        """A button press. Approvals are re-checked by the policy engine on every press."""
        kind, _, ident = data.partition(":")
        try:
            who = await self._who(telegram_user_id)
            if kind in ("a", "r"):
                approved = kind == "a"
                done = await self.app.decide_approval(
                    who, ident, approve=approved, channel="telegram"
                )
                verb = "Approved" if approved else "Rejected"
                nxt = await self._approvals(who)
                tail = "" if nxt.text == "Nothing is waiting for you." else "\n\n" + nxt.text
                return Reply(f"{verb}: {done['action']}.{tail}", nxt.buttons if tail else ())
            if kind == "h":
                # handoff option: ident is "job_id:option text"
                job_id, _, action = ident.partition(":")
                await self.app.request_action(who, job_id, action)
                return Reply(f"Got it: '{action}'. I'll continue the job.")
            if kind == "d":
                return await self._details(who, ident)
            if kind == "bom":
                project_id = await self._project_id(telegram_user_id, who)
                if project_id is None:
                    return await self._choose_project_reply(who)
                env = await self.app.run_skill(
                    who, "bom_extractor", {"project_id": project_id, "document_id": ident}
                )
                return Reply(format_bom(env))
            return Reply("That button is out of date.")
        except SilpError as exc:
            return Reply(str(exc))

    async def _details(self, who: Principal, approval_id: str) -> Reply:
        approval = await self.app.get_approval(who, approval_id)
        job = await self.app.get_job(who, approval["job_id"])
        task = next((t for t in job["tasks"] if t["id"] == approval["task_id"]), None)
        lines = [format_approval(approval)]
        deps = [t for t in job["tasks"] if task and t["id"] in task["deps"] and t["envelope"]]
        for dep in deps:
            env = SilpEnvelope.model_validate(dep["envelope"])
            sources = {c.id: c.ref for c in env.citations}
            for claim in env.claims[:5]:
                refs = ", ".join(sources.get(i, i) for i in claim.citation_ids)
                lines.append(f"• {claim.text} [{refs}]")
            lines.extend(f"⚠ {w}" for w in env.warnings[:3])
        return Reply("\n".join(lines), approval_buttons(approval))

    # ---- proactive notifications ----------

    async def notifications_for(self, event: StoredEvent) -> list[Notification]:
        """Messages to send because of `event` (approval needed, finished, handoff, delay)."""
        match event.type:
            case "approval_requested":
                return await self._approval_needed(event.payload["approval_id"])
            case "approval_decided" if event.payload.get("decision") == "approved":
                return await self._next_step(event.payload["approval_id"])
            case "job_status_changed" if event.payload.get("status") in ("done", "failed"):
                return await self._to_requester(
                    event.job_id, f"Job {{job}} is {event.payload['status']}."
                )
            case "handoff_requested":
                return await self._handoff_needed(event.job_id, event.payload)
            case "task_status_changed" if _is_delay(event):
                warnings = "; ".join(event.payload["output_envelope"].get("warnings", []))
                return await self._to_requester(event.job_id, f"Delay on job {{job}}: {warnings}")
        return []

    async def _linked_users(self) -> list[User]:
        async with self.app.sessions() as session:
            return list(
                (
                    await session.scalars(
                        select(User).where(User.telegram_user_id.is_not(None), User.is_active)
                    )
                ).all()
            )

    async def _approval_needed(self, approval_id: str) -> list[Notification]:
        async with self.app.sessions() as session:
            approval = await session.get(Approval, approval_id)
        if approval is None or approval.status != "pending" or approval.step_index != 0:
            return []
        return await self._notify_deciders(approval)

    async def _next_step(self, approval_id: str) -> list[Notification]:
        """After one step is approved, tell whoever decides the next one."""
        async with self.app.sessions() as session:
            done = await session.get(Approval, approval_id)
            if done is None:
                return []
            nxt = await session.scalar(
                select(Approval)
                .where(
                    Approval.task_id == done.task_id,
                    Approval.action == done.action,
                    Approval.status == "pending",
                    Approval.step_index > done.step_index,
                )
                .order_by(Approval.step_index)
            )
        return await self._notify_deciders(nxt) if nxt else []

    async def _handoff_needed(
        self, job_id: str | None, payload: dict[str, Any]
    ) -> list[Notification]:
        """Send handoff question with inline buttons so users can tap an option."""
        if job_id is None:
            return []
        question = payload.get("question", "How should Silp proceed?")
        options = payload.get("options") or []
        buttons = tuple(Button(opt, f"h:{job_id}:{opt}") for opt in options[:3])
        text = f"Job {job_id[-6:]} needs you: {question}"
        return await self._to_requester_reply(job_id, Reply(text, buttons))

    async def _to_requester_reply(self, job_id: str, reply: Reply) -> list[Notification]:
        async with self.app.sessions() as session:
            job = await session.get(Job, job_id)
            requester = await session.get(User, job.requester_id) if job else None
        if requester is None or requester.telegram_user_id is None:
            return []
        return [Notification(requester.telegram_user_id, reply)]

    async def _notify_deciders(self, approval: Approval) -> list[Notification]:
        step = ApprovalStep(approval.required_role, approval.amount_limited)  # type: ignore[arg-type]
        view = {"id": approval.id, "action": approval.action, "amount_inr": approval.amount_inr,
                "required_role": approval.required_role, "status": approval.status}  # fmt: skip
        out = []
        for user in await self._linked_users():
            verdict = self.app.policy.can_decide(
                Principal(user.id, user.role, user.name).actor,  # type: ignore[arg-type]
                approval.action, step, {"amount_inr": approval.amount_inr},
            )  # fmt: skip
            if not isinstance(verdict, Deny) and user.telegram_user_id is not None:
                out.append(
                    Notification(
                        user.telegram_user_id, approval_prompt(view, "", lead="Approval needed")
                    )
                )
        return out

    async def _to_requester(self, job_id: str | None, template: str) -> list[Notification]:
        if job_id is None:
            return []
        async with self.app.sessions() as session:
            job = await session.get(Job, job_id)
            requester = await session.get(User, job.requester_id) if job else None
        if requester is None or requester.telegram_user_id is None:
            return []
        text = template.replace("{job}", job_id[-6:])
        return [Notification(requester.telegram_user_id, Reply(text))]


# ---- formatting ---------------------------------------------------------------------------------


def _is_delay(event: StoredEvent) -> bool:
    env = event.payload.get("output_envelope") or {}
    return (
        event.payload.get("status") == "done"
        and env.get("skill") == "check_delays"
        and bool(env.get("warnings"))
    )


def inr(amount: float | None) -> str:
    """₹ with Indian digit grouping, e.g. 3142146 -> ₹31,42,146."""
    if amount is None:
        return "an unknown amount"
    whole, _, frac = f"{amount:.2f}".partition(".")
    head, tail = whole[:-3], whole[-3:]
    head = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", head)
    text = f"{head},{tail}" if head else tail
    return f"₹{text}" + ("" if frac == "00" else f".{frac}")


def format_approval(a: dict[str, Any]) -> str:
    amount = f" for {inr(a['amount_inr'])}" if a.get("amount_inr") is not None else ""
    return f"{a['action']}{amount}: needs {a['required_role']} approval (now {a['status']})."


def approval_buttons(a: dict[str, Any]) -> tuple[Button, ...]:
    return (Button("Approve", f"a:{a['id']}"), Button("Reject", f"r:{a['id']}"),
            Button("Details", f"d:{a['id']}"))  # fmt: skip


def approval_prompt(a: dict[str, Any], more: str, lead: str = "Waiting for you") -> Reply:
    return Reply(f"{lead}: {format_approval(a)}{more}", approval_buttons(a))


def format_job(job: dict[str, Any]) -> str:
    done = sum(t["status"] == "done" for t in job["tasks"])
    lines = [f"Job {job['id'][-6:]}: {job['status']} ({done}/{len(job['tasks'])} steps done)"]
    lines += [
        f"  {_mark(t['status'])} {t['description'] or t['skill']} - {t['status']}"
        for t in job["tasks"]
    ]
    waiting = [a for a in job["approvals"] if a["status"] == "pending"]
    lines += [f"  Waiting: {format_approval(a)}" for a in waiting]
    return "\n".join(lines)


def _mark(status: str) -> str:
    return {"done": "✓", "failed": "✗", "running": "…"}.get(status, "·")


def format_answer(env: dict[str, Any]) -> str:
    data = env.get("data", {})
    answer = data.get("answer") or data.get("summary") or "I have nothing to report yet."
    if env.get("status") == "needs_human" and env.get("handoff"):
        return f"{answer}\n\nI am not sure: {env['handoff']['question']}"
    return str(answer)


def format_bom(env: dict[str, Any]) -> str:
    items = env["data"].get("items", [])
    if env.get("status") == "needs_human" and env.get("handoff"):
        return f"I could not read that confidently. {env['handoff']['question']}"
    lines = [f"{i['line_id']}: {i['description']} - {i['quantity']:g} {i['unit']}" for i in items]
    head = f"Found {len(items)} line(s) (confidence {env['confidence']:.0%}):"
    warn = [f"⚠ {w}" for w in env.get("warnings", [])[:3]]
    return "\n".join([head, *lines, *warn])
