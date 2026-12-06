"""The aiogram layer end to end against a fake Telegram: commands, buttons, files, webhook."""

import asyncio
from pathlib import Path

from aiogram.types import InlineKeyboardMarkup
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from test_app import drafted_job
from test_bot_service import FIN_TG, PM_TG, linked, skills

from silp_bot.bot import build_dispatcher, create_webhook_router, markup, run_notifier, sender_for
from silp_bot.service import BotService, Button, Reply
from silp_core.planner import PlanDraft, PlannedTask
from support import JOB
from support_app import AppRig
from support_telegram import make_bot, message, parse, press, text_update


async def test_commands_text_and_buttons_travel_through_the_dispatcher(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, skills(known_vendor=True))
    service = await linked(r)
    bot, tg = make_bot()
    dp = build_dispatcher(service)
    await drafted_job(r)
    asked = await r.app.request_action(await r.principal("service"), JOB, "issue_po")
    (approval_id,) = asked["approval_ids"]

    await dp.feed_update(bot, parse(bot, text_update(FIN_TG, "/approvals")))
    prompt = tg.sent[-1]
    assert prompt.chat_id == FIN_TG and "issue_po for ₹6,00,000" in prompt.text
    assert isinstance(prompt.reply_markup, InlineKeyboardMarkup)
    data = [b.callback_data for b in prompt.reply_markup.inline_keyboard[0]]
    assert data == [f"a:{approval_id}", f"r:{approval_id}", f"d:{approval_id}"]

    await dp.feed_update(bot, parse(bot, text_update(FIN_TG, "yes")))
    assert "use the buttons" in tg.sent[-1].text  # words never approve

    await dp.feed_update(bot, parse(bot, press(PM_TG, data[0])))  # a PM presses finance's button
    assert "limit" in tg.sent[-1].text and len(tg.answered) == 1
    await dp.feed_update(bot, parse(bot, press(FIN_TG, data[0])))
    assert tg.sent[-1].text.startswith("Approved: issue_po.") and len(tg.answered) == 2
    for _ in range(3):
        await r.rig.executor.tick()
    assert len(r.rig.mail.sent()) == 1


async def test_a_document_is_downloaded_stored_and_offered_for_extraction(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, skills(known_vendor=True))
    service = await linked(r)
    bot, tg = make_bot()
    dp = build_dispatcher(service)
    tg.files["file1"] = b"item,qty\ntmt,40\n"
    doc = {"file_id": "file1", "file_unique_id": "u", "file_name": "boq.csv", "file_size": 16}
    await dp.feed_update(bot, parse(bot, {"update_id": 3, "message": message(PM_TG, document=doc)}))
    assert "Stored boq.csv" in tg.sent[-1].text
    assert tg.sent[-1].reply_markup is not None
    big = {**doc, "file_size": 21 * 1024 * 1024}
    await dp.feed_update(bot, parse(bot, {"update_id": 4, "message": message(PM_TG, document=big)}))
    assert "larger than 20 MB" in tg.sent[-1].text
    assert len(tg.sent) == 2  # the oversized file was never downloaded or stored


async def test_the_webhook_demands_the_secret_token_on_every_update(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, skills(known_vendor=True))
    service = await linked(r)
    bot, tg = make_bot()
    web = FastAPI()
    web.include_router(create_webhook_router(build_dispatcher(service), bot, "s3cret-token"))
    body = text_update(PM_TG, "/help")
    async with AsyncClient(transport=ASGITransport(app=web), base_url="http://silp.test") as c:
        for headers in ({}, {"X-Telegram-Bot-Api-Secret-Token": "wrong"},
                        {"X-Telegram-Bot-Api-Secret-Token": "s3cret-token "}):  # fmt: skip
            assert (
                await c.post("/telegram/webhook", json=body, headers=headers)
            ).status_code == 403
        assert tg.sent == []  # forged updates never reached the bot
        ok = await c.post(
            "/telegram/webhook",
            json=body,
            headers={"X-Telegram-Bot-Api-Secret-Token": "s3cret-token"},
        )
        assert ok.status_code == 200
    assert "/projects" in tg.sent[-1].text


def test_a_webhook_without_a_secret_cannot_be_created() -> None:
    import pytest

    bot, _ = make_bot()
    with pytest.raises(ValueError, match="secret"):
        create_webhook_router(build_dispatcher(None), bot, "")  # type: ignore[arg-type]


async def test_the_notifier_pushes_new_events_and_survives_a_failed_send(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    plan = PlanDraft(
        tasks=[PlannedTask(key="a", type="custom_skill", skill="echo", description="do a")]
    )
    r = AppRig(sessions, tmp_path, skills(known_vendor=True), [plan])
    service = BotService(r.app, r.admin)
    await linked(r)
    bot, tg = make_bot()
    pm = await r.auth.principal_for_telegram(PM_TG)
    start = await r.app.latest_seq()
    stop = asyncio.Event()
    calls = 0

    real = sender_for(bot)

    async def flaky(note: object) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("Telegram is down")
        await real(note)  # type: ignore[arg-type]

    job = await r.app.start_job(pm, "01PROJ", "go")
    await r.rig.drain()  # job done -> one notification; the first send fails
    runner = asyncio.create_task(
        run_notifier(service, r.rig.store, flaky, stop, after_seq=start, poll_seconds=0.02)
    )
    await asyncio.sleep(0.2)
    stop.set()
    await asyncio.wait_for(runner, timeout=2)
    assert (
        calls == 1 and tg.sent == []
    )  # the failure was logged, not fatal, and not retried forever
    assert job["id"]


def test_buttons_become_one_inline_row() -> None:
    assert markup(Reply("hi")) is None
    kb = markup(Reply("hi", (Button("A", "a:1"), Button("B", "b:2"))))
    assert kb is not None and [b.text for b in kb.inline_keyboard[0]] == ["A", "B"]
