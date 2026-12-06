"""Fake skills for executor tests. Real skills arrive in M5; these exercise the executor only."""

import asyncio
from datetime import datetime
from typing import Any

from pydantic import BaseModel

from envelope_factory import make_citation, make_envelope
from silp_core.skills import Mail, RetryableError, SkillContext, TaskWaiting
from silp_schemas import Claim, SilpEnvelope


class Payload(BaseModel):
    value: str = "x"


class _Base:
    version = "1.0.0"
    description = "test skill"
    input_model = Payload
    output_model = Payload
    irreversible = False
    approval_action: str | None = None
    allowed_tools: list[str] = []  # noqa: RUF012 - read-only test fixture

    def __init__(self, name: str) -> None:
        self.name = name
        self.calls = 0

    def ok(self, value: str = "x", confidence: float = 0.9, **kw: Any) -> SilpEnvelope:
        return make_envelope(
            skill=self.name, data={"value": value}, confidence=confidence,
            claims=[Claim(id="c1", path="$.value", text="v", citation_ids=["s1"])],
            citations=[make_citation()], **kw,
        )  # fmt: skip

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        self.calls += 1
        return self.ok()


class EchoSkill(_Base):
    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        self.calls += 1
        assert isinstance(inp, Payload)
        return self.ok(inp.value)


class FlakySkill(_Base):
    """Raises RetryableError for the first `fail_times` calls."""

    def __init__(self, name: str, fail_times: int) -> None:
        super().__init__(name)
        self.fail_times = fail_times

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise RetryableError(f"upstream 503 (call {self.calls})")
        return self.ok()


class WaitingSkill(_Base):
    """Waits on the first call, succeeds on the next."""

    def __init__(self, name: str, wake_at: datetime | None) -> None:
        super().__init__(name)
        self.wake_at = wake_at

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        self.calls += 1
        if self.calls == 1:
            raise TaskWaiting("waiting for vendor reply", self.wake_at)
        return self.ok()


class LowConfidenceSkill(_Base):
    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        self.calls += 1
        return self.ok(confidence=0.3)


class UncitedSkill(_Base):
    """Returns a claim pointing at data that does not exist."""

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        self.calls += 1
        return make_envelope(
            skill=self.name,
            data={"value": "x"},
            claims=[Claim(id="c1", path="$.missing", text="v", citation_ids=["s1"])],
            citations=[make_citation()],
        )


class SlowSkill(_Base):
    """Tracks how many instances run at once."""

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.in_flight = 0
        self.max_in_flight = 0

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        await asyncio.sleep(0.02)
        self.in_flight -= 1
        return self.ok()


class SleepySkill(_Base):
    """Runs far longer than any test waits, to exercise shutdown."""

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        await asyncio.sleep(30)
        return self.ok()


class GatedSkill(_Base):
    """An irreversible skill that emails once per idempotency key."""

    irreversible = True

    def __init__(self, name: str, action: str) -> None:
        super().__init__(name)
        self.approval_action = action

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        self.calls += 1
        await ctx.mail.send(
            Mail("vendor@example.test", f"{self.approval_action} {ctx.task_id}", "body"),
            ctx.idempotency_key,
        )
        return self.ok()


class ReadsUpstreamSkill(_Base):
    """Echoes the `value` of the upstream echo envelopes, proving dependency results arrive."""

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        self.calls += 1
        seen = [e.data["value"] for e in ctx.upstream_from("producer")]
        return self.ok(",".join(seen) or "none")


class CannedSkill(_Base):
    """Returns fixed, cited data under a chosen skill name (stands in for upstream skills)."""

    def __init__(self, name: str, data: dict[str, Any]) -> None:
        super().__init__(name)
        self.data = data

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        self.calls += 1
        first = next(iter(self.data))
        claim = Claim(id="c1", path=f"$.{first}", text="canned", citation_ids=["s1"])
        return make_envelope(
            skill=self.name,
            data=self.data,
            claims=[claim],
            citations=[make_citation()],
            confidence=0.9,
        )
