"""Google fallback: overload moves to the next model; a retired fallback is skipped, not fatal."""

from typing import Any

import pytest

from silp_adapters.llm import google_client
from silp_adapters.llm.client import LLMResponse
from silp_adapters.llm.google_client import GoogleGenAIClient
from silp_core.errors import PermanentLLMError, TransientLLMError


def client_with(
    outcomes: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> tuple[GoogleGenAIClient, list[str]]:
    monkeypatch.setattr(google_client.asyncio, "sleep", _no_sleep)
    c = object.__new__(GoogleGenAIClient)  # no SDK client needed: _call is replaced
    tried: list[str] = []

    async def call(model: str, *_: Any) -> Any:
        tried.append(model)
        result = outcomes.get(model, PermanentLLMError("404 retired"))
        if isinstance(result, Exception):
            raise result
        return result

    c._call = call  # type: ignore[method-assign,assignment]
    return c, tried


async def _no_sleep(_: float) -> None:
    return None


async def ask(c: GoogleGenAIClient) -> Any:
    return await c.chat(model="primary", messages=[], json_schema=None, timeout_seconds=5)


async def test_overloaded_primary_skips_a_retired_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    ok = object.__new__(LLMResponse)
    fallbacks = google_client._FALLBACK_MODELS
    c, tried = client_with(
        {
            "primary": TransientLLMError("503"),
            fallbacks[0]: PermanentLLMError("404"),
            fallbacks[1]: ok,
        },
        monkeypatch,
    )
    assert await ask(c) is ok
    assert tried == ["primary", fallbacks[0], fallbacks[1]]


async def test_a_wrong_primary_model_is_reported_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    c, tried = client_with({"primary": PermanentLLMError("404")}, monkeypatch)
    with pytest.raises(PermanentLLMError):
        await ask(c)
    assert tried == ["primary"]


async def test_all_unusable_still_reads_as_overload(monkeypatch: pytest.MonkeyPatch) -> None:
    c, _ = client_with({"primary": TransientLLMError("503")}, monkeypatch)
    with pytest.raises(TransientLLMError):
        await ask(c)
