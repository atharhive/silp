"""status_qa: the answer is built from, and checked against, the job's own events."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from silp_core.events.types import StoredEvent
from silp_core.llm import CallContext, StructuredLLM
from silp_core.skills import SkillContext
from silp_core.skills.ports import EventReader
from silp_prompts import render
from silp_schemas import Handoff, SilpEnvelope, Usage
from silp_skills.builder import EnvelopeBuilder, breakdown
from silp_skills.config import SkillsConfig

SHOWN = {
    "job_created", "plan_created", "plan_revised", "skill_finished", "task_failed",
    "approval_requested", "approval_decided", "handoff_requested", "job_status_changed",
    "budget_exceeded", "skill_gap_detected",
}  # fmt: skip
MAX_LINES = 80


class StatusQaInput(BaseModel):
    """A question about a job (this job by default)."""

    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=3, max_length=500)
    job_id: str | None = None


class StatusQaOutput(BaseModel):
    """The answer and the events it rests on."""

    model_config = ConfigDict(extra="forbid")
    answer: str
    event_ids: list[str]


class QaAnswer(BaseModel):
    """What the model must return."""

    answer: str
    event_ids: list[str] = Field(default_factory=list)


def describe(e: StoredEvent) -> str:
    """One line per event: id, simulated time, type and the facts that matter."""
    p = e.payload
    facts: list[str] = []
    for key in ("skill", "status", "decision", "confidence", "error", "action", "required_role",
                "amount_inr", "question", "reason", "scope", "tasks"):  # fmt: skip
        if key in p and p[key] not in (None, "", []):
            value = len(p[key]) if key == "tasks" and isinstance(p[key], list) else p[key]
            facts.append(f"{key}={value}")
    return f"{e.id} [{e.ts_sim:%Y-%m-%d %H:%M}] {e.type}: " + ", ".join(facts)


def summarize(events: list[StoredEvent]) -> tuple[str, list[StoredEvent]]:
    """A deterministic status summary and the events it is built from."""
    status = next((e for e in reversed(events) if e.type == "job_status_changed"), None)
    finished = [e for e in events if e.type == "skill_finished"]
    failed = [e for e in events if e.type == "task_failed"]
    asked = [e for e in events if e.type == "approval_requested"]
    decided = {e.payload.get("approval_id") for e in events if e.type == "approval_decided"}
    waiting = [e for e in asked if e.payload.get("approval_id") not in decided]
    parts = [f"The job is {status.payload['status']}." if status else "The job has started."]
    parts.append(
        f"{len(finished)} skill runs have finished"
        + (f", {len(failed)} failed." if failed else ".")
    )
    if waiting:
        roles = sorted({str(e.payload.get("required_role")) for e in waiting})
        parts.append(f"{len(waiting)} approval(s) are waiting on: {', '.join(roles)}.")
    evidence = [*([status] if status else []), *waiting, *failed, *finished[-3:]]
    return " ".join(parts), evidence


class StatusQa:
    """Answers from events only. A model may phrase the answer; it may not invent evidence."""

    name = "status_qa"
    version = "1.0.0"
    description = "Answer questions about a job's progress, approvals and failures, citing events."
    input_model = StatusQaInput
    output_model = StatusQaOutput
    irreversible = False
    approval_action: str | None = None
    allowed_tools: list[str] = ["events"]  # noqa: RUF012 - read-only

    def __init__(
        self,
        events: EventReader,
        llm: StructuredLLM | None = None,
        config: SkillsConfig | None = None,
    ) -> None:
        self._events, self._llm, self._cfg = events, llm, config or SkillsConfig()

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        assert isinstance(inp, StatusQaInput)  # noqa: S101 - validated by the executor
        b = EnvelopeBuilder(self.name, self.version, ctx.trace_id, ctx.clock.now())
        job_id = inp.job_id or ctx.job_id
        events = [e for e in await self._events.read(job_id=job_id) if e.type in SHOWN]
        if not events:
            return b.build(
                data={"answer": "", "event_ids": []},
                breakdown=breakdown(0, 1, 1, 1),
                status="needs_human",
                handoff=Handoff(
                    question="I have no recorded activity for that job. Is the job id right?",
                    options=["Check the job id", "Cancel"],
                ),
            )
        lines = {e.id: describe(e) for e in events[-MAX_LINES:]}
        by_id = {e.id: e for e in events}
        answer, cited, usage, warnings, composed = None, [], Usage(), [], 1.0
        if self._llm is not None:
            call = CallContext(trace_id=ctx.trace_id, job_id=job_id, task_id=ctx.task_id)
            prompt = render("status_qa", lines=list(lines.values()), question=inp.question)
            got = await self._llm.structured(
                "extractor", [{"role": "system", "content": prompt}], QaAnswer, call
            )
            usage = got.usage
            ids = list(dict.fromkeys(got.value.event_ids))
            if got.value.answer.strip() and ids and all(i in lines for i in ids):
                answer, cited, composed = got.value.answer.strip(), [by_id[i] for i in ids], 0.7
            else:
                warnings.append("the model's answer cited events that do not exist; used a summary")
        if answer is None:
            answer, cited = summarize(list(by_id.values()))
        cites = [b.cite("event", e.id, describe(e)) for e in cited]
        if not cites:  # nothing specific to cite: fall back to the latest events
            cites = [b.cite("event", e.id, describe(e)) for e in events[-3:]]
            cited = events[-3:]
        b.claim("$.answer", "The answer is supported by the cited job events", cites)
        data: dict[str, Any] = {"answer": answer, "event_ids": [e.id for e in cited]}
        return b.build(
            data=data,
            breakdown=breakdown(1.0, 1.0, composed, 1.0),
            weights=self._cfg.confidence_for(self.name),
            warnings=warnings,
            usage=usage,
        )
