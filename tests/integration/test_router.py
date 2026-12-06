"""ModelRouter: structured output flow, backoff, budgets and recording (PRD 12)."""

from pathlib import Path

import pytest
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from silp_adapters.llm import DbUsageRecorder, ModelRouter, load_models_config
from silp_adapters.llm.client import UnsupportedResponseFormat
from silp_adapters.llm.recorder import CallRecord
from silp_core.errors import (
    BudgetExceeded,
    PermanentLLMError,
    StructuredOutputError,
    TransientLLMError,
)
from silp_core.llm import CallContext
from silp_db.models import ModelCall
from support import StepClock
from support_llm import FakeClient, reply

CONFIG = load_models_config(Path(__file__).resolve().parents[2] / "config/models.yaml")
CTX = CallContext(trace_id="01TRACE", job_id="01JOB", task_id="01TASK")
MSGS = [{"role": "user", "content": "plan it"}]


class Answer(BaseModel):
    name: str
    qty: int


GOOD = '{"name": "TMT", "qty": 40}'


class Rig:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], client: FakeClient) -> None:
        self.sessions = sessions
        self.client = client
        self.sleeps: list[float] = []
        self.recorder = DbUsageRecorder(sessions, StepClock())

        async def fake_sleep(seconds: float) -> None:
            self.sleeps.append(seconds)

        self.router = ModelRouter(
            config=CONFIG,
            profile="cloud",
            clients={"openrouter": client, "ollama": client},
            recorder=self.recorder,
            clock=StepClock(),
            sleep=fake_sleep,
        )

    async def rows(self) -> list[ModelCall]:
        async with self.sessions() as s:
            return list((await s.scalars(select(ModelCall).order_by(ModelCall.created_at))).all())


async def test_valid_answer_returns_value_usage_and_records_the_call(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    rig = Rig(sessions, FakeClient([reply(GOOD, cost=0.004, prompt=120, completion=30)]))
    out = await rig.router.structured("planner", MSGS, Answer, CTX)
    assert out.value == Answer(name="TMT", qty=40)
    assert (out.usage.model, out.usage.prompt_tokens, out.usage.completion_tokens) == (
        "anthropic/claude-sonnet-5.5", 120, 30,
    )  # fmt: skip
    assert out.usage.cost_usd == 0.004 and out.usage.cost_inr == pytest.approx(0.004 * 85)
    call = rig.client.calls[0]
    assert call.json_schema is not None and call.messages[0]["role"] == "system"
    assert '"qty"' in call.messages[0]["content"]  # the schema is also in the prompt
    (row,) = await rig.rows()
    assert (row.job_id, row.task_id, row.ok, row.provider) == (
        "01JOB",
        "01TASK",
        True,
        "openrouter",
    )
    assert row.cost_usd == 0.004 and row.prompt_tokens == 120


async def test_each_role_uses_its_configured_model(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    rig = Rig(sessions, FakeClient([reply(GOOD), reply(GOOD)]))
    await rig.router.structured("planner", MSGS, Answer, CTX)
    await rig.router.structured("extractor", MSGS, Answer, CTX)
    assert [c.model for c in rig.client.calls] == [
        "anthropic/claude-sonnet-5.5",
        "anthropic/claude-haiku-5.5",
    ]


@pytest.mark.parametrize(
    "text",
    [f"```json\n{GOOD}\n```", f"Sure! Here you go:\n{GOOD}\nHope that helps.", f"  {GOOD}  "],
)
async def test_fences_and_chatter_around_the_json_are_tolerated(
    sessions: async_sessionmaker[AsyncSession], text: str
) -> None:
    rig = Rig(sessions, FakeClient([reply(text)]))
    assert (await rig.router.structured("planner", MSGS, Answer, CTX)).value.qty == 40
    assert len(rig.client.calls) == 1


async def test_invalid_reply_is_repaired_once_with_the_error_fed_back(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    rig = Rig(sessions, FakeClient([reply('{"name": "TMT"}', cost=0.01), reply(GOOD, cost=0.02)]))
    out = await rig.router.structured("planner", MSGS, Answer, CTX)
    assert out.value.qty == 40 and len(rig.client.calls) == 2
    repair = rig.client.calls[1].messages
    assert repair[-2] == {"role": "assistant", "content": '{"name": "TMT"}'}
    assert "qty" in repair[-1]["content"]  # names the missing field
    assert out.usage.cost_usd == pytest.approx(0.03)  # both calls are billed to the answer
    assert out.usage.prompt_tokens == 200


async def test_after_a_failed_repair_one_fresh_retry_then_give_up(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    rig = Rig(sessions, FakeClient([reply("nope"), reply("still nope"), reply(GOOD)]))
    out = await rig.router.structured("planner", MSGS, Answer, CTX)
    assert out.value.qty == 40 and len(rig.client.calls) == 3
    assert rig.client.calls[2].messages == rig.client.calls[0].messages  # fresh, no history

    rig = Rig(sessions, FakeClient([reply("a"), reply("b"), reply("c")]))
    with pytest.raises(StructuredOutputError) as info:
        await rig.router.structured("planner", MSGS, Answer, CTX)
    assert len(info.value.issues) == 3 and len(rig.client.calls) == 3  # never a 4th call


async def test_transient_errors_back_off_exponentially_then_succeed(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    rig = Rig(
        sessions, FakeClient([TransientLLMError("503"), TransientLLMError("503"), reply(GOOD)])
    )
    assert (await rig.router.structured("planner", MSGS, Answer, CTX)).value.qty == 40
    assert rig.sleeps == [1.0, 2.0]
    assert [r.ok for r in await rig.rows()] == [False, False, True]


async def test_transient_errors_give_up_after_max_attempts(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    rig = Rig(sessions, FakeClient([TransientLLMError("503")] * 3))
    with pytest.raises(TransientLLMError):
        await rig.router.structured("planner", MSGS, Answer, CTX)
    assert len(rig.client.calls) == 3 and rig.sleeps == [1.0, 2.0]


async def test_permanent_errors_are_not_retried(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    rig = Rig(sessions, FakeClient([PermanentLLMError("HTTP 401: bad key")]))
    with pytest.raises(PermanentLLMError):
        await rig.router.structured("planner", MSGS, Answer, CTX)
    assert len(rig.client.calls) == 1 and rig.sleeps == []
    assert [r.ok for r in await rig.rows()] == [False]


async def test_models_without_response_format_fall_back_and_are_remembered(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    rig = Rig(sessions, FakeClient([UnsupportedResponseFormat("400"), reply(GOOD), reply(GOOD)]))
    await rig.router.structured("planner", MSGS, Answer, CTX)
    await rig.router.structured("planner", MSGS, Answer, CTX)
    assert [c.json_schema is None for c in rig.client.calls] == [False, True, True]


async def test_unexpected_calls_fail_loudly(sessions: async_sessionmaker[AsyncSession]) -> None:
    rig = Rig(sessions, FakeClient([]))
    with pytest.raises(AssertionError, match="unexpected LLM call"):
        await rig.router.structured("planner", MSGS, Answer, CTX)


async def spend(rig: Rig, usd: float, **ids: str | None) -> None:
    await rig.recorder.record(
        CallRecord(
            trace_id="01T",
            job_id=ids.get("job_id"),
            task_id=ids.get("task_id"),
            model="m",
            provider="p",
            prompt_tokens=1,
            completion_tokens=1,
            cost_usd=usd,
            cost_inr=0.0,
            latency_ms=1,
            ok=True,
        )
    )


async def test_task_budget_blocks_the_next_call(sessions: async_sessionmaker[AsyncSession]) -> None:
    rig = Rig(sessions, FakeClient([]))
    await spend(rig, 0.50, task_id="01TASK")  # per_task_usd is 0.50
    with pytest.raises(BudgetExceeded) as info:
        await rig.router.structured("planner", MSGS, Answer, CTX)
    assert info.value.scope == "task" and rig.client.calls == []


async def test_job_budget_blocks_the_next_call(sessions: async_sessionmaker[AsyncSession]) -> None:
    rig = Rig(sessions, FakeClient([]))
    await spend(rig, 1.50, job_id="01JOB", task_id="01OTHER")
    await spend(rig, 0.60, job_id="01JOB", task_id="01ANOTHER")  # 2.10 > per_job_usd 2.00
    with pytest.raises(BudgetExceeded) as info:
        await rig.router.structured("planner", MSGS, Answer, CTX)
    assert info.value.scope == "job"


async def test_spend_under_the_cap_and_other_jobs_do_not_block(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    rig = Rig(sessions, FakeClient([reply(GOOD)]))
    await spend(rig, 0.40, task_id="01TASK")
    await spend(rig, 5.00, job_id="01ELSEJOB", task_id="01ELSE")
    assert (await rig.router.structured("planner", MSGS, Answer, CTX)).value.qty == 40
