"""Offline mode: Ollama detection without installing anything, and the socket guard (T-OFF-01)."""

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from silp_adapters.llm import (
    DbUsageRecorder,
    ModelRouter,
    OpenAICompatClient,
    detect_ollama,
    load_models_config,
    missing_models,
    pull_hints,
    socket_guard,
)
from silp_core.errors import OfflineViolation
from silp_core.llm import CallContext
from support import StepClock

CONFIG = load_models_config(Path(__file__).resolve().parents[2] / "config/models.yaml")


class Answer(BaseModel):
    name: str


async def test_detects_a_running_ollama_and_what_it_lacks() -> None:
    tags = {"models": [{"name": "qwen2.5:7b-instruct"}, {"name": "qwen2.5:14b-instruct"}]}
    http = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json=tags))
    )
    status = await detect_ollama("http://localhost:11434/v1", http)
    assert status.running and "qwen2.5:7b-instruct" in status.models
    wanted = [ref.model for ref in CONFIG.profiles["offline"].values()]
    missing = missing_models(status, wanted)
    assert missing == ["qwen2.5-coder:14b"]
    assert pull_hints(missing) == ["ollama pull qwen2.5-coder:14b"]  # a hint, never executed


async def test_a_closed_port_is_just_not_running() -> None:
    def refuse(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=req)

    http = httpx.AsyncClient(transport=httpx.MockTransport(refuse))
    status = await detect_ollama("http://localhost:11434/v1", http)
    assert (status.running, status.models) == (False, ())


@pytest.fixture
async def fake_ollama() -> AsyncIterator[int]:
    """A tiny local HTTP server that answers /v1/chat/completions like Ollama would."""

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = await reader.readuntil(b"\r\n\r\n")
        length = int(
            next(
                line.split(b":")[1]
                for line in head.split(b"\r\n")
                if line.lower().startswith(b"content-length")
            )
        )
        await reader.readexactly(length)
        body = json.dumps(
            {
                "choices": [{"message": {"content": '{"name": "local"}'}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 2},
            }
        ).encode()
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
            + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
            + body
        )
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    yield server.sockets[0].getsockname()[1]
    server.close()
    await server.wait_closed()


async def test_offline_profile_only_talks_to_the_allowlisted_local_host(  # T-OFF-01
    sessions: async_sessionmaker[AsyncSession], fake_ollama: int
) -> None:
    async with httpx.AsyncClient() as http:
        local = OpenAICompatClient(f"http://127.0.0.1:{fake_ollama}/v1", None, http)
        router = ModelRouter(
            config=CONFIG,
            profile="offline",
            clients={"ollama": local},
            recorder=DbUsageRecorder(sessions, StepClock()),
            clock=StepClock(),
        )
        with socket_guard(["127.0.0.1"]):
            out = await router.structured(
                "planner", [{"role": "user", "content": "hi"}], Answer, CallContext("01TRACE")
            )
            assert out.value.name == "local" and out.usage.cost_usd == 0.0
            outside = OpenAICompatClient("http://93.184.216.34/v1", None, http)
            with pytest.raises(OfflineViolation, match=r"93\.184\.216\.34"):
                await outside.chat(
                    model="m",
                    messages=[{"role": "user", "content": "hi"}],
                    json_schema=None,
                    timeout_seconds=5,
                )  # an outside address is refused, and the error is not wrapped


async def test_guard_is_removed_afterwards(fake_ollama: int) -> None:
    with socket_guard(["127.0.0.1"]):
        pass
    reader, writer = await asyncio.open_connection("127.0.0.1", fake_ollama)  # still fine
    writer.close()
    await writer.wait_closed()
    del reader
    import socket

    assert socket.socket.connect.__name__ == "connect"  # original restored, not our wrapper
