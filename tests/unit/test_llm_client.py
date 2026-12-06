"""OpenAICompatClient: request shape, error mapping, and that the key never leaks."""

import json

import httpx
import pytest

from silp_adapters.llm import OpenAICompatClient
from silp_adapters.llm.client import UnsupportedResponseFormat
from silp_core.errors import PermanentLLMError, TransientLLMError

API_KEY = "sk-or-test-key-1234"
SCHEMA = {"type": "object", "properties": {"x": {"type": "string"}}}
OK_BODY = {
    "choices": [{"message": {"content": '{"x": "1"}'}}],
    "usage": {"prompt_tokens": 12, "completion_tokens": 3, "cost": 0.0042},
}


def client_for(handler: httpx.MockTransport, *, key: str | None = API_KEY, cost: bool = True):
    http = httpx.AsyncClient(transport=handler)
    return OpenAICompatClient("https://example.test/api/v1/", key, http, reports_cost=cost)


async def chat(c: OpenAICompatClient, schema: dict | None = SCHEMA):
    return await c.chat(
        model="m",
        messages=[{"role": "user", "content": "hi"}],
        json_schema=schema,
        timeout_seconds=5,
    )


async def test_success_parses_text_tokens_and_cost_and_sends_expected_request() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json=OK_BODY)

    resp = await chat(client_for(httpx.MockTransport(handler)))
    assert (resp.text, resp.prompt_tokens, resp.completion_tokens, resp.cost_usd) == (
        '{"x": "1"}',
        12,
        3,
        0.0042,
    )
    req = seen[0]
    assert str(req.url) == "https://example.test/api/v1/chat/completions"
    assert req.headers["authorization"] == f"Bearer {API_KEY}"
    body = json.loads(req.content)
    assert body["temperature"] == 0 and body["usage"] == {"include": True}
    assert body["max_tokens"] == 4000  # OpenRouter otherwise reserves 65,536 tokens of credit
    assert body["response_format"]["json_schema"]["schema"] == SCHEMA


async def test_no_key_no_cost_flag_no_schema_means_plain_request() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    resp = await chat(client_for(httpx.MockTransport(handler), key=None, cost=False), schema=None)
    assert resp.cost_usd is None and resp.prompt_tokens == 0
    body = json.loads(seen[0].content)
    assert "authorization" not in seen[0].headers
    assert "response_format" not in body and "usage" not in body


@pytest.mark.parametrize("status", [429, 500, 503])
async def test_rate_limits_and_server_errors_are_transient(status: int) -> None:
    c = client_for(httpx.MockTransport(lambda r: httpx.Response(status, text="busy")))
    with pytest.raises(TransientLLMError):
        await chat(c)


async def test_network_failures_and_malformed_bodies_are_transient() -> None:
    def boom(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow", request=req)

    with pytest.raises(TransientLLMError):
        await chat(client_for(httpx.MockTransport(boom)))
    with pytest.raises(TransientLLMError, match="malformed"):
        await chat(client_for(httpx.MockTransport(lambda r: httpx.Response(200, json={"nope": 1}))))


async def test_auth_errors_are_permanent_and_never_echo_the_key() -> None:
    body = {"error": {"message": f"bad key {API_KEY}invalid"}}
    c = client_for(httpx.MockTransport(lambda r: httpx.Response(401, json=body)))
    with pytest.raises(PermanentLLMError) as info:
        await chat(c)
    assert API_KEY not in str(info.value)


async def test_400_with_schema_means_unsupported_format_but_without_schema_is_permanent() -> None:
    c = client_for(
        httpx.MockTransport(lambda r: httpx.Response(400, json={"error": {"message": "no"}}))
    )
    with pytest.raises(UnsupportedResponseFormat):
        await chat(c, schema=SCHEMA)
    with pytest.raises(PermanentLLMError) as info:
        await chat(c, schema=None)
    assert not isinstance(info.value, UnsupportedResponseFormat)
