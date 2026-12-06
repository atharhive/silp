"""A fake Telegram: records what the bot sends and serves files, so no token or network is used."""

from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from typing import Any

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import AnswerCallbackQuery, DeleteWebhook, GetFile, SendMessage, TelegramMethod
from aiogram.types import File, Message, Update

TOKEN = "123456:TEST-TOKEN-NOT-REAL"  # noqa: S105 - a fake, never sent anywhere


class RecordingSession(BaseSession):
    """Answers Bot API calls locally and keeps a log of them."""

    def __init__(self) -> None:
        super().__init__()
        self.sent: list[SendMessage] = []
        self.answered: list[AnswerCallbackQuery] = []
        self.files: dict[str, bytes] = {}

    async def close(self) -> None:
        return None

    async def make_request(
        self,
        bot: Bot,
        method: TelegramMethod[Any],
        timeout: int | None = None,  # noqa: ASYNC109
    ) -> Any:
        if isinstance(method, SendMessage):
            self.sent.append(method)
            chat = {"id": method.chat_id, "type": "private"}
            return Message.model_validate(
                {"message_id": len(self.sent), "date": datetime.now(UTC), "chat": chat,
                 "text": method.text}, context={"bot": bot},
            )  # fmt: skip
        if isinstance(method, AnswerCallbackQuery):
            self.answered.append(method)
            return True
        if isinstance(method, GetFile):
            return File(
                file_id=method.file_id, file_unique_id="u", file_path=f"docs/{method.file_id}"
            )
        if isinstance(method, DeleteWebhook):
            return True
        raise AssertionError(f"unexpected Bot API call: {type(method).__name__}")

    async def stream_content(
        self, url: str, headers: dict[str, Any] | None = None, timeout: int = 30,  # noqa: ASYNC109
        chunk_size: int = 65536, raise_for_status: bool = True,
    ) -> AsyncGenerator[bytes, None]:  # fmt: skip
        yield self.files[url.rsplit("/", 1)[-1]]


def make_bot() -> tuple[Bot, RecordingSession]:
    session = RecordingSession()
    return Bot(TOKEN, session=session), session


def user(uid: int) -> dict[str, Any]:
    return {"id": uid, "is_bot": False, "first_name": "T"}


def message(uid: int, **fields: Any) -> dict[str, Any]:
    return {"message_id": 1, "date": 1_700_000_000, "chat": {"id": uid, "type": "private"},
            "from": user(uid), **fields}  # fmt: skip


def text_update(uid: int, text: str) -> dict[str, Any]:
    fields: dict[str, Any] = {"text": text}
    if text.startswith("/"):
        fields["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
    return {"update_id": 1, "message": message(uid, **fields)}


def press(uid: int, data: str) -> dict[str, Any]:
    query = {"id": "cb1", "from": user(uid), "chat_instance": "c", "data": data,
             "message": message(uid, text="x")}  # fmt: skip
    return {"update_id": 2, "callback_query": query}


def parse(bot: Bot, payload: dict[str, Any]) -> Update:
    return Update.model_validate(payload, context={"bot": bot})
