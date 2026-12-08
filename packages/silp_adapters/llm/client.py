"""HTTP client for OpenAI-compatible chat APIs (OpenRouter, Ollama)."""

from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from silp_core.errors import OfflineViolation, PermanentLLMError, TransientLLMError


@dataclass(frozen=True)
class LLMResponse:
    """One completion: text plus measured usage. `cost_usd` is None when the provider omits it."""

    text: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float | None


class UnsupportedResponseFormat(PermanentLLMError):
    """The model or provider rejected response_format; the router retries without it."""


class LLMClient(Protocol):
    """One provider. The router owns retries, budgets and recording."""

    async def chat(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        json_schema: dict[str, Any] | None,
        timeout_seconds: float,
    ) -> LLMResponse:
        """Run one chat completion. Raises TransientLLMError or PermanentLLMError."""
        ...


# Without a cap OpenRouter reserves the model's maximum (65,536 tokens) against the account balance
# and refuses with HTTP 402 when credit is low. Plans, extractions and skills fit well inside this.
MAX_OUTPUT_TOKENS = 4000


class OpenAICompatClient:
    """Talks to `{base_url}/chat/completions`. Never puts the API key in an error message."""

    def __init__(
        self,
        base_url: str,
        api_key: str | None,
        http: httpx.AsyncClient,
        *,
        reports_cost: bool = False,
        max_tokens: int = MAX_OUTPUT_TOKENS,
    ) -> None:
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._api_key = api_key
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._http = http
        self._reports_cost = reports_cost
        self._max_tokens = max_tokens

    async def chat(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        json_schema: dict[str, Any] | None,
        timeout_seconds: float,
    ) -> LLMResponse:
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": 0,
            "max_tokens": self._max_tokens,
        }
        if json_schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": json_schema},
            }
        if self._reports_cost:
            body["usage"] = {"include": True}
        try:
            resp = await self._http.post(
                self._url, json=body, headers=self._headers, timeout=timeout_seconds
            )
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise TransientLLMError(f"{type(exc).__name__} calling {self._url}") from exc
        except ExceptionGroup as group:  # anyio wraps errors raised while connecting
            blocked = group.subgroup(OfflineViolation)
            if blocked is not None:
                raise blocked.exceptions[0] from None
            raise
        if resp.status_code == 429 or resp.status_code >= 500:
            raise TransientLLMError(f"HTTP {resp.status_code} from provider")
        if resp.status_code >= 400:
            detail = _error_detail(resp).replace(self._api_key or "\0", "[redacted]")
            if json_schema is not None and resp.status_code == 400:
                raise UnsupportedResponseFormat(f"HTTP 400: {detail}")
            raise PermanentLLMError(f"HTTP {resp.status_code}: {detail}")
        return _parse(resp)


def _error_detail(resp: httpx.Response) -> str:
    try:
        body = resp.json()
        # Handle different error formats
        if isinstance(body, dict):
            err = body.get("error", {})
            return str(err.get("message", resp.text))[:300]
        else:
            # Non-dict response (e.g. list or string)
            return str(body)[:300]
    except ValueError:
        return resp.text[:300]


def _parse(resp: httpx.Response) -> LLMResponse:
    try:
        data = resp.json()
        text = data["choices"][0]["message"]["content"] or ""
        usage = data.get("usage") or {}
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise TransientLLMError("provider returned a malformed response") from exc
    cost = usage.get("cost")
    return LLMResponse(
        text=text,
        prompt_tokens=int(usage.get("prompt_tokens", 0)),
        completion_tokens=int(usage.get("completion_tokens", 0)),
        cost_usd=float(cost) if cost is not None else None,
    )
