"""The aiogram layer: moves Telegram messages to BotService and its replies back.

Polling is for development; in production Telegram posts updates to the webhook route, which
rejects any request that does not carry the secret token we registered.
"""

import asyncio
import contextlib
import hmac
import logging
from collections.abc import Awaitable, Callable
from io import BytesIO

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    Update,
)
from fastapi import APIRouter, Header, HTTPException, Request

from silp_bot.service import BotService, Notification, Reply
from silp_core.events import EventStore

log = logging.getLogger("silp.bot")
COMMANDS = ("start", "help", "projects", "use", "request", "status", "approvals")
MAX_FILE_BYTES = 20 * 1024 * 1024
POLL_SECONDS = 1.0


def markup(reply: Reply) -> InlineKeyboardMarkup | None:
    """Inline keyboard for a reply: one row of buttons."""
    if not reply.buttons:
        return None
    row = [InlineKeyboardButton(text=b.label, callback_data=b.data) for b in reply.buttons]
    return InlineKeyboardMarkup(inline_keyboard=[row])


def build_dispatcher(service: BotService) -> Dispatcher:
    """Wire commands, free text, documents and button presses to the service."""
    router = Router()

    async def send(message: Message, reply: Reply) -> None:
        await message.answer(reply.text, reply_markup=markup(reply))

    @router.message(Command(*COMMANDS))
    async def command(message: Message, command: CommandObject) -> None:
        if message.from_user is None:
            return
        await send(
            message,
            await service.handle_command(message.from_user.id, command.command, command.args or ""),
        )

    @router.message(F.document)
    async def document(message: Message, bot: Bot) -> None:
        if message.from_user is None or message.document is None:
            return
        doc = message.document
        if (doc.file_size or 0) > MAX_FILE_BYTES:
            await message.answer("That file is larger than 20 MB, which is more than I can take.")
            return
        buffer = BytesIO()
        await bot.download(doc, destination=buffer)
        name = doc.file_name or "upload"
        await send(
            message, await service.handle_document(message.from_user.id, name, buffer.getvalue())
        )

    @router.message(F.text)
    async def text(message: Message) -> None:
        if message.from_user is None or message.text is None:
            return
        await send(message, await service.handle_text(message.from_user.id, message.text))

    @router.callback_query()
    async def button(query: CallbackQuery, bot: Bot) -> None:
        reply = await service.handle_callback(query.from_user.id, query.data or "")
        await query.answer()  # stop the spinner on the button
        # Reply to the person, not to the old message: Telegram hides messages older than 48h.
        await bot.send_message(query.from_user.id, reply.text, reply_markup=markup(reply))

    dp = Dispatcher()
    dp.include_router(router)
    return dp


def create_webhook_router(dp: Dispatcher, bot: Bot, secret: str) -> APIRouter:
    """POST /telegram/webhook. Every update must carry the secret token set at registration."""
    if not secret:
        raise ValueError("a webhook secret is required")
    router = APIRouter()

    @router.post("/telegram/webhook", include_in_schema=False)
    async def webhook(
        request: Request,
        x_telegram_bot_api_secret_token: str | None = Header(default=None),
    ) -> dict[str, bool]:
        given = (x_telegram_bot_api_secret_token or "").encode()
        if not hmac.compare_digest(given, secret.encode()):
            raise HTTPException(status_code=403, detail="bad secret token")
        update = Update.model_validate(await request.json(), context={"bot": bot})
        await dp.feed_update(bot, update)
        return {"ok": True}

    return router


async def run_notifier(
    service: BotService,
    store: EventStore,
    send: Callable[[Notification], Awaitable[None]],
    stop: asyncio.Event,
    *,
    after_seq: int,
    poll_seconds: float = POLL_SECONDS,
) -> None:
    """Push proactive messages for new events until `stop` is set. A failed send never stops it."""
    cursor = after_seq
    while not stop.is_set():
        for event in await store.read(after_seq=cursor, limit=200):
            cursor = event.seq
            try:
                for note in await service.notifications_for(event):
                    await send(note)
            except Exception:
                log.exception("could not notify for event %s", event.seq)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=poll_seconds)


def sender_for(bot: Bot) -> Callable[[Notification], Awaitable[None]]:
    """A `send` callback that delivers notifications through `bot`."""

    async def send(note: Notification) -> None:
        await bot.send_message(
            note.telegram_user_id, note.reply.text, reply_markup=markup(note.reply)
        )

    return send


async def run_polling(bot: Bot, dp: Dispatcher) -> None:
    """Development mode: long-poll Telegram. Webhook mode needs no polling."""
    await bot.delete_webhook(drop_pending_updates=False)
    await dp.start_polling(bot)
