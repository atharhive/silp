"""Scripted LLM client for tests: answers from a queue and fails on any unexpected call."""

from dataclasses import dataclass, field
from typing import Any

from silp_adapters.llm import LLMResponse


@dataclass
class Call:
    model: str
    messages: list[dict[str, str]]
    json_schema: dict[str, Any] | None


@dataclass
class FakeClient:
    """Each script item is an LLMResponse to return or an Exception to raise."""

    script: list[LLMResponse | Exception]
    calls: list[Call] = field(default_factory=list)

    async def chat(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        json_schema: dict[str, Any] | None,
        timeout_seconds: float,
    ) -> LLMResponse:
        self.calls.append(Call(model, messages, json_schema))
        if not self.script:
            raise AssertionError(f"unexpected LLM call #{len(self.calls)} to {model}")
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def reply(
    text: str, cost: float | None = 0.01, prompt: int = 100, completion: int = 50
) -> LLMResponse:
    return LLMResponse(text=text, prompt_tokens=prompt, completion_tokens=completion, cost_usd=cost)
