"""Scripted LLM client for tests: answers from a queue and fails on any unexpected call."""

from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from silp_adapters.llm import LLMResponse
from silp_core.llm import CallContext, Structured
from silp_schemas import Usage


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


@dataclass
class FakeStructuredLLM:
    """StructuredLLM stand-in: each script item is a model instance to return or an exception."""

    script: list[BaseModel | Exception]
    calls: list[list[dict[str, str]]] = field(default_factory=list)

    async def structured(
        self, role: str, messages: list[dict[str, str]], schema: type[Any], ctx: CallContext
    ) -> Structured[Any]:
        self.calls.append(messages)
        if not self.script:
            raise AssertionError(f"unexpected structured call #{len(self.calls)} ({role})")
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        usage = Usage(
            model="fake", prompt_tokens=10, completion_tokens=5, cost_usd=0.01, cost_inr=0.85
        )
        return Structured(item, usage)
