"""BotService: linking, commands, intent routing, buttons and notifications, without Telegram."""

from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from test_app import BOM, LEVEL, QUOTE, drafted_job

from silp_adapters.vendor_history import StaticVendorHistory
from silp_bot.service import BotService, inr
from silp_core.planner import PlanDraft, PlannedTask
from silp_db.models import Project
from silp_skills.po_manager import DraftPo, IssuePo
from support import JOB
from support_app import AppRig
from support_skills import CannedSkill, EchoSkill

PM_TG, FIN_TG, ENG_TG, VIEW_TG = 111, 222, 333, 444


def plan_of(*keys: str) -> PlanDraft:
    return PlanDraft(
        tasks=[
            PlannedTask(key=k, type="custom_skill", skill="echo", description=f"do {k}")
            for k in keys
        ]
    )


def skills(*, known_vendor: bool) -> list[Any]:
    return [
        EchoSkill("echo"),
        CannedSkill("bom_extractor", BOM),
        CannedSkill("parse_quote", QUOTE),
        CannedSkill("bid_leveler", LEVEL),
        CannedSkill("status_qa", {"answer": "Two of four steps are done."}),
        DraftPo(StaticVendorHistory({"A"} if known_vendor else set())),
        IssuePo({"A": "orders@acme.example"}),
    ]


async def linked(r: AppRig) -> BotService:
    for name, role, tg in (
        ("Priya", "project_manager", PM_TG),
        ("Meena", "finance", FIN_TG),
        ("Ravi", "site_engineer", ENG_TG),
        ("Vik", "viewer", VIEW_TG),
    ):
        await r.auth.create_user(name, role, telegram_user_id=tg)  # type: ignore[arg-type]
    return BotService(r.app, r.admin)


async def test_a_telegram_account_links_once_with_a_code_from_an_admin(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, skills(known_vendor=True))
    bot = BotService(r.app, r.admin)
    admin = await r.principal("admin")
    user_id = await r.auth.create_user("Priya", "project_manager")
    assert "link code" in (await bot.handle_command(5, "start")).text
    assert "could not link" in (await bot.handle_command(5, "start", "WRONGCODE1")).text
    code = (await r.admin.create_link_code(admin, user_id))["code"]
    assert (
        "Linked. You are Priya (project_manager)"
        in (await bot.handle_command(5, "start", code)).text
    )
    assert "Welcome back, Priya" in (await bot.handle_command(5, "start")).text
    assert "could not link" in (await bot.handle_command(6, "start", code)).text  # used up
    stranger = await bot.handle_text(99, "I need cement")
    assert "do not know you" in stranger.text  # and nothing was created for them


async def test_choosing_a_project_and_requesting_materials(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, skills(known_vendor=True), [plan_of("a", "b"), plan_of("a")])
    bot = await linked(r)
    now = r.rig.clock.now()
    async with sessions() as s, s.begin():
        s.add(
            Project(id="01PROJ2", name="Tower B", location="Mumbai", created_at=now, updated_at=now)
        )
    assert "Block A" in (await bot.handle_command(PM_TG, "projects")).text
    ask_first = await bot.handle_command(PM_TG, "request", "40 MT TMT bars")
    assert "Choose a project first" in ask_first.text  # two projects, none chosen
    assert "No project matches" in (await bot.handle_command(PM_TG, "use", "zzz")).text
    assert "several projects" in (await bot.handle_command(PM_TG, "use", "b")).text
    assert "Working in Block A" in (await bot.handle_command(PM_TG, "use", "block a")).text
    done = await bot.handle_text(PM_TG, "Need 40 MT TMT bars at Baner by 20 Jan")  # free text
    assert done.text.startswith("On it (job ") and "do a, do b" in done.text
    assert "→ Block A" in (await bot.handle_command(PM_TG, "projects")).text
    status = await bot.handle_command(PM_TG, "status")
    assert "(0/2 steps done)" in status.text
    assert "I could not find that job" in (await bot.handle_command(PM_TG, "status", "nope")).text


async def test_roles_apply_to_what_people_ask_for_in_chat(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, skills(known_vendor=True), [plan_of("a")])
    bot = await linked(r)
    viewer = await bot.handle_text(VIEW_TG, "Need 10 bags cement")
    assert "may not raise_material_request" in viewer.text
    engineer = await bot.handle_command(ENG_TG, "request", "Need 10 bags cement")
    assert "not on any project" in engineer.text  # members only; this engineer was never added
    unknown = await bot.handle_command(PM_TG, "frobnicate")
    assert "do not know that command" in unknown.text


async def test_questions_go_to_status_qa_and_approval_words_never_decide(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, skills(known_vendor=True))
    bot = await linked(r)
    await drafted_job(r)
    await r.app.request_action(await r.principal("service"), JOB, "issue_po")
    await bot.handle_command(PM_TG, "use", "block")
    await bot.handle_command(FIN_TG, "use", "block")
    answer = await bot.handle_text(PM_TG, "Where is my order?")
    assert answer.text == "Two of four steps are done."
    for word in ("yes", "Approve!", "ok", "reject"):
        reply = await bot.handle_text(FIN_TG, word)
        assert "use the buttons" in reply.text and [b.label for b in reply.buttons] == [
            "Approve", "Reject", "Details"]  # fmt: skip
    (pending,) = await r.app.list_approvals(await r.principal("finance"))
    assert pending["status"] == "pending"  # a stray "yes" decided nothing
    assert "Nothing is waiting for you" in (await bot.handle_command(VIEW_TG, "approvals")).text


async def test_buttons_decide_approvals_and_the_server_still_checks_the_limit(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, skills(known_vendor=True))
    bot = await linked(r)
    await drafted_job(r)
    asked = await r.app.request_action(await r.principal("service"), JOB, "issue_po")
    (approval_id,) = asked["approval_ids"]
    denied = await bot.handle_callback(PM_TG, f"a:{approval_id}")  # 6 lakh is above the PM limit
    assert "limit" in denied.text
    details = await bot.handle_callback(FIN_TG, f"d:{approval_id}")
    assert "₹6,00,000" in details.text and "Approve" in [b.label for b in details.buttons]
    assert "[" in details.text and "•" in details.text  # claims with their citations
    ok = await bot.handle_callback(FIN_TG, f"a:{approval_id}")
    assert ok.text.startswith("Approved: issue_po.")
    again = await bot.handle_callback(FIN_TG, f"a:{approval_id}")
    assert "already approved" in again.text
    for _ in range(3):
        await r.rig.executor.tick()
    assert len(r.rig.mail.sent()) == 1
    assert "out of date" in (await bot.handle_callback(FIN_TG, "zzz:1")).text


async def test_an_uploaded_boq_is_stored_and_read_on_request(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, skills(known_vendor=True))
    bot = await linked(r)
    stored = await bot.handle_document(PM_TG, "boq.csv", b"item,qty\ntmt,40\n")
    assert "Stored boq.csv" in stored.text and stored.buttons[0].label == "Extract BOM"
    assert len(stored.buttons[0].data.encode()) <= 64  # Telegram's callback limit
    bom = await bot.handle_callback(PM_TG, stored.buttons[0].data)
    assert "Found 1 line(s)" in bom.text and "L1: TMT bars - 40 mt" in bom.text
    bad = await bot.handle_document(PM_TG, "boq.pdf", b"nope")
    assert "could not store" in bad.text and not bad.buttons
    viewer = await bot.handle_document(VIEW_TG, "boq.csv", b"a,b\n")
    assert "could not store" in viewer.text


async def test_notifications_reach_only_the_people_who_can_act(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, skills(known_vendor=False), [plan_of("a")])  # first-time vendor
    bot = await linked(r)
    await r.auth.create_user("Root", "admin", telegram_user_id=555)
    await drafted_job(r)
    await r.app.request_action(await r.principal("service"), JOB, "issue_po")
    events = await r.rig.store.read(job_id=JOB)
    needed = [e for e in events if e.type == "approval_requested"]
    assert [e.payload["required_role"] for e in needed] == ["project_manager", "finance"]
    first = await bot.notifications_for(needed[0])
    assert {n.telegram_user_id for n in first} == {
        PM_TG,
        555,
    }  # PM and admin, not finance or viewer
    assert all(n.reply.text.startswith("Approval needed:") and n.reply.buttons for n in first)
    assert await bot.notifications_for(needed[1]) == []  # step 2 waits until step 1 is approved

    approvals = await r.app.list_approvals(await r.principal("admin"))
    step1 = next(a for a in approvals if a["step_index"] == 0)
    await r.app.decide_approval(await r.principal("project_manager"), step1["id"], approve=True)
    decided = [e for e in await r.rig.store.read(job_id=JOB) if e.type == "approval_decided"]
    second = await bot.notifications_for(decided[0])
    assert {n.telegram_user_id for n in second} == {FIN_TG, 555}  # now finance (and admin)


async def test_the_requester_hears_when_a_job_finishes_needs_them_or_is_delayed(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    from dataclasses import replace

    r = AppRig(sessions, tmp_path, skills(known_vendor=True), [plan_of("a")])
    bot = await linked(r)
    pm = await r.auth.principal_for_telegram(PM_TG)
    job = await r.app.start_job(pm, "01PROJ", "go")
    await r.rig.drain()
    events = await r.rig.store.read(job_id=job["id"])
    finished = next(
        e for e in events if e.type == "job_status_changed" and e.payload["status"] == "done"
    )
    note = await bot.notifications_for(finished)
    assert [(n.telegram_user_id, n.reply.text) for n in note] == [
        (PM_TG, f"Job {job['id'][-6:]} is done.")
    ]
    handoff = replace(finished, type="handoff_requested",
                      payload={"question": "Which brand?", "options": ["Tata", "JSW"]})  # fmt: skip
    (ask,) = await bot.notifications_for(handoff)
    assert ask.reply.text.endswith("needs you: Which brand?")
    assert [b.label for b in ask.reply.buttons] == ["Tata", "JSW"]
    assert [b.data for b in ask.reply.buttons] == [
        f"h:{job['id']}:Tata",
        f"h:{job['id']}:JSW",
    ]
    envelope = {"skill": "check_delays", "warnings": ["PO-7 is 3 days late"]}
    delayed = replace(
        finished,
        type="task_status_changed",
        payload={"status": "done", "output_envelope": envelope},
    )
    (late,) = await bot.notifications_for(delayed)
    assert "Delay on job" in late.reply.text and "PO-7 is 3 days late" in late.reply.text
    quiet = replace(
        delayed, payload={"status": "done", "output_envelope": {"skill": "check_delays"}}
    )
    assert await bot.notifications_for(quiet) == []  # nothing late, nothing to say
    unrelated = replace(finished, type="skill_started", payload={})
    assert await bot.notifications_for(unrelated) == []


def test_amounts_use_indian_digit_grouping() -> None:
    assert inr(3142146) == "₹31,42,146" and inr(600000) == "₹6,00,000" and inr(999) == "₹999"
    assert inr(1234.5) == "₹1,234.50" and inr(None) == "an unknown amount"
