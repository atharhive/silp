"""Bot process: long polling in development, a secret-checked webhook in production."""

import asyncio
import contextlib
import logging
import os
import signal
from collections.abc import AsyncIterator
from types import FrameType

import uvicorn
from aiogram import Bot
from fastapi import FastAPI

from silp_bot.bot import (
    build_dispatcher,
    create_webhook_router,
    run_notifier,
    run_polling,
    sender_for,
)
from silp_bot.service import BotService
from silp_services.runtime import Runtime, Settings, build_runtime

log = logging.getLogger("silp.bot")


class BotConfigError(Exception):
    """The bot cannot start because something it needs is not set."""


def require(name: str) -> str:
    """An environment variable that must be set."""
    value = os.environ.get(name, "").strip()
    if not value:
        raise BotConfigError(f"{name} is not set; see .env.example")
    return value


async def serve_polling(rt: Runtime, bot: Bot, service: BotService, stop: asyncio.Event) -> None:
    """Development: ask Telegram for updates; no public URL needed."""
    notifier = asyncio.create_task(
        run_notifier(service, rt.store, sender_for(bot), stop, after_seq=await rt.app.latest_seq())
    )
    poller = asyncio.create_task(run_polling(bot, build_dispatcher(service)))
    await stop.wait()
    poller.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await poller
    await notifier


async def serve_webhook(rt: Runtime, bot: Bot, service: BotService, stop: asyncio.Event) -> None:
    """Production: Telegram posts to `<TELEGRAM_WEBHOOK_URL>/telegram/webhook`."""
    secret = require("TELEGRAM_WEBHOOK_SECRET")
    url = require("TELEGRAM_WEBHOOK_URL").rstrip("/") + "/telegram/webhook"
    start = await rt.app.latest_seq()

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        await bot.set_webhook(
            url, secret_token=secret, allowed_updates=["message", "callback_query"]
        )
        notifier = asyncio.create_task(
            run_notifier(service, rt.store, sender_for(bot), stop, after_seq=start)
        )
        try:
            yield
        finally:
            stop.set()
            await notifier

    web = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    web.include_router(create_webhook_router(build_dispatcher(service), bot, secret))
    config = uvicorn.Config(
        web, host=os.environ.get("SILP_HOST", "127.0.0.1"),
        port=int(os.environ.get("SILP_BOT_PORT", "8081")),
    )  # fmt: skip
    server = uvicorn.Server(config)
    runner = asyncio.create_task(server.serve())
    await stop.wait()
    server.should_exit = True
    await runner


async def main() -> None:
    """Entry point: `python -m silp_bot` (SILP_TELEGRAM_MODE=polling|webhook)."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    token = require("TELEGRAM_BOT_TOKEN")
    rt = build_runtime(Settings.from_env())
    bot = Bot(token)
    service = BotService(rt.app, rt.admin)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()

    # Signal handling: Unix uses add_signal_handler, Windows uses signal.signal
    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
    except NotImplementedError:
        # Windows: signal handlers must be synchronous
        def handle_signal(signum: int, frame: FrameType | None) -> None:
            stop.set()

        signal.signal(signal.SIGINT, handle_signal)
        signal.signal(signal.SIGTERM, handle_signal)

    mode = os.environ.get("SILP_TELEGRAM_MODE", "polling")
    try:
        if mode == "webhook":
            await serve_webhook(rt, bot, service, stop)
        elif mode == "polling":
            await serve_polling(rt, bot, service, stop)
        else:
            raise BotConfigError("SILP_TELEGRAM_MODE must be polling or webhook")
    finally:
        await bot.session.close()
        await rt.aclose()
