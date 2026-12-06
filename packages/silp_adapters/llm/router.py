"""ModelRouter: per-role models, retries, budgets, recording, structured output (PRD 12)."""

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import BaseModel, ValidationError

from silp_adapters.llm.client import LLMClient, LLMResponse, UnsupportedResponseFormat
from silp_adapters.llm.config import ModelRef, ModelsConfig
from silp_adapters.llm.recorder import CallRecord, UsageRecorder
from silp_core.clock import Clock
from silp_core.errors import (
    BudgetExceeded,
    PermanentLLMError,
    StructuredOutputError,
    TransientLLMError,
)
from silp_core.llm import CallContext, Message, Role, Structured
from silp_schemas import Usage

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def _extract_json(text: str) -> Any:
    """Parse a JSON object from model text, tolerating code fences and surrounding prose."""
    cleaned = _FENCE.sub("", text.strip())
    try:
        return json.loads(cleaned)
    except ValueError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start == -1 or end <= start:
            raise
        return json.loads(cleaned[start : end + 1])


def _validate[T: BaseModel](text: str, schema: type[T]) -> tuple[T | None, str | None]:
    """Return (value, None) on success or (None, short reason) on failure."""
    try:
        return schema.model_validate(_extract_json(text)), None
    except ValueError as exc:
        if isinstance(exc, ValidationError):
            parts = [
                f"{'.'.join(map(str, e['loc'])) or '(root)'}: {e['msg']}" for e in exc.errors()
            ]
            return None, "; ".join(parts[:5])
        return None, "reply was not valid JSON"


class ModelRouter:
    """Implements StructuredLLM for the configured profile.

    Each model call is retried on transient errors with exponential backoff, checked against
    the task and job budgets first, and recorded afterwards (success or failure).
    """

    def __init__(
        self,
        *,
        config: ModelsConfig,
        profile: str,
        clients: dict[str, LLMClient],
        recorder: UsageRecorder,
        clock: Clock,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        timer: Callable[[], float] = time.perf_counter,
        timeout_seconds: float = 90.0,
        max_attempts: int = 3,
        backoff_base_seconds: float = 1.0,
    ) -> None:
        if profile not in config.profiles:
            raise ValueError(f"unknown model profile {profile!r}")
        self._cfg = config
        self._profile = profile
        self._clients = clients
        self._recorder = recorder
        self._clock = clock
        self._sleep = sleep
        self._timer = timer  # latency is real elapsed time, not simulated time
        self._timeout = timeout_seconds
        self._max_attempts = max_attempts
        self._backoff = backoff_base_seconds
        self._no_schema: set[tuple[str, str]] = set()  # models that reject response_format

    async def structured[T: BaseModel](
        self, role: Role, messages: list[Message], schema: type[T], ctx: CallContext
    ) -> Structured[T]:
        """Ask for JSON matching `schema`: one try, one repair, one fresh retry, then give up."""
        instruction = {
            "role": "system",
            "content": "Reply with exactly one JSON object matching this JSON Schema. "
            "No prose and no code fences.\n" + json.dumps(schema.model_json_schema()),
        }
        base = [instruction, *messages]
        total = _Totals()
        issues: list[str] = []

        first = await self._chat(role, base, schema, ctx, total)
        value, issue = _validate(first.text, schema)
        if value is not None:
            return Structured(value, total.usage(self._model(role), self._cfg.fx_inr_per_usd))
        issues.append(f"first reply: {issue}")

        repair = [
            *base,
            {"role": "assistant", "content": first.text},
            {
                "role": "user",
                "content": f"That reply was invalid ({issue}). "
                "Reply again with only the corrected JSON object.",
            },
        ]
        second = await self._chat(role, repair, schema, ctx, total)
        value, issue = _validate(second.text, schema)
        if value is not None:
            return Structured(value, total.usage(self._model(role), self._cfg.fx_inr_per_usd))
        issues.append(f"repair: {issue}")

        third = await self._chat(role, base, schema, ctx, total)
        value, issue = _validate(third.text, schema)
        if value is not None:
            return Structured(value, total.usage(self._model(role), self._cfg.fx_inr_per_usd))
        issues.append(f"retry: {issue}")
        raise StructuredOutputError(issues)

    # ---- one model call -------------------------------------------------------------------

    def _ref(self, role: Role) -> ModelRef:
        try:
            return self._cfg.profiles[self._profile][role]
        except KeyError:
            raise PermanentLLMError(f"profile {self._profile!r} has no model for {role}") from None

    def _model(self, role: Role) -> str:
        return self._ref(role).model

    async def _chat(
        self,
        role: Role,
        messages: list[Message],
        schema: type[BaseModel],
        ctx: CallContext,
        total: "_Totals",
    ) -> LLMResponse:
        ref = self._ref(role)
        await self._check_budget(ctx)
        use_schema = (ref.provider, ref.model) not in self._no_schema
        try:
            resp = await self._call(ref, messages, schema.model_json_schema(), use_schema, ctx)
        except UnsupportedResponseFormat:
            self._no_schema.add((ref.provider, ref.model))
            resp = await self._call(ref, messages, schema.model_json_schema(), False, ctx)
        total.add(resp)
        return resp

    async def _call(
        self,
        ref: ModelRef,
        messages: list[Message],
        json_schema: dict[str, Any],
        use_schema: bool,
        ctx: CallContext,
    ) -> LLMResponse:
        client = self._clients[ref.provider]
        for attempt in range(1, self._max_attempts + 1):
            began = self._timer()
            try:
                resp = await client.chat(
                    model=ref.model,
                    messages=messages,
                    json_schema=json_schema if use_schema else None,
                    timeout_seconds=self._timeout,
                )
            except TransientLLMError:
                await self._record(ref, ctx, None, self._timer() - began, ok=False)
                if attempt == self._max_attempts:
                    raise
                await self._sleep(self._backoff * 2 ** (attempt - 1))
                continue
            except PermanentLLMError:
                await self._record(ref, ctx, None, self._timer() - began, ok=False)
                raise
            await self._record(ref, ctx, resp, self._timer() - began, ok=True)
            return resp
        raise AssertionError("unreachable")  # pragma: no cover

    async def _record(
        self,
        ref: ModelRef,
        ctx: CallContext,
        resp: LLMResponse | None,
        seconds: float,
        *,
        ok: bool,
    ) -> None:
        cost = (resp.cost_usd or 0.0) if resp else 0.0
        await self._recorder.record(
            CallRecord(
                trace_id=ctx.trace_id,
                job_id=ctx.job_id,
                task_id=ctx.task_id,
                model=ref.model,
                provider=ref.provider,
                prompt_tokens=resp.prompt_tokens if resp else 0,
                completion_tokens=resp.completion_tokens if resp else 0,
                cost_usd=cost,
                cost_inr=cost * self._cfg.fx_inr_per_usd,
                latency_ms=int(seconds * 1000),
                ok=ok,
            )
        )

    async def _check_budget(self, ctx: CallContext) -> None:
        budgets = self._cfg.budgets
        if ctx.task_id is not None:
            spent = await self._recorder.spent_usd(task_id=ctx.task_id)
            if spent >= budgets.per_task_usd:
                raise BudgetExceeded("task", spent, budgets.per_task_usd)
        if ctx.job_id is not None:
            spent = await self._recorder.spent_usd(job_id=ctx.job_id)
            if spent >= budgets.per_job_usd:
                raise BudgetExceeded("job", spent, budgets.per_job_usd)


class _Totals:
    """Running token and cost totals across the calls of one structured request."""

    def __init__(self) -> None:
        self.prompt = 0
        self.completion = 0
        self.cost = 0.0
        self.latency_ms = 0

    def add(self, resp: LLMResponse) -> None:
        self.prompt += resp.prompt_tokens
        self.completion += resp.completion_tokens
        self.cost += resp.cost_usd or 0.0

    def usage(self, model: str, fx: float) -> Usage:
        return Usage(
            model=model,
            prompt_tokens=self.prompt,
            completion_tokens=self.completion,
            cost_usd=self.cost,
            cost_inr=self.cost * fx,
            latency_ms=self.latency_ms,
        )
