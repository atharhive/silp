"""Planner: job text to a validated task graph, with a repair loop and replanning (FR-02, FR-09)."""

import json
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from silp_core.clock import Clock
from silp_core.errors import StructuredOutputError
from silp_core.llm import CallContext, Message, StructuredLLM
from silp_core.planner.models import (
    PlanDraft,
    PlannedTask,
    PlanResult,
    PlanTask,
    TaskType,
    find_graph_issues,
    wire_needs,
)
from silp_core.skills import SkillRegistry
from silp_prompts import render
from silp_schemas import Handoff, Usage

DEFAULT_MAX_ATTEMPTS = 3
# Money and approval settings come from verified data, never from the model (see planner.jinja).
STRIPPED_INPUT_KEYS = ("approval_context",)


@dataclass(frozen=True)
class DocRef:
    """An uploaded file the plan may point a task at."""

    id: str
    filename: str
    kind: str


@dataclass(frozen=True)
class ProjectContext:
    """What the planner knows about the project."""

    name: str
    location: str
    start_date: str | None = None
    id: str = ""
    documents: tuple[DocRef, ...] = ()


@dataclass(frozen=True)
class DoneTask:
    """A finished task a revised plan may build on."""

    id: str
    skill: str
    summary: str


@dataclass(frozen=True)
class FailedTask:
    """The task whose failure triggered a replan."""

    id: str
    skill: str


@dataclass(frozen=True)
class ReplanContext:
    """Why and from where a plan is being revised."""

    done: tuple[DoneTask, ...]
    failed: FailedTask
    reason: str


def _sum_usage(a: Usage, b: Usage) -> Usage:
    return Usage(
        model=b.model or a.model,
        prompt_tokens=a.prompt_tokens + b.prompt_tokens,
        completion_tokens=a.completion_tokens + b.completion_tokens,
        cost_usd=a.cost_usd + b.cost_usd,
        cost_inr=a.cost_inr + b.cost_inr,
        latency_ms=a.latency_ms + b.latency_ms,
    )


class Planner:
    """Asks the planner model for a graph and insists it is valid before anything runs."""

    def __init__(
        self,
        llm: StructuredLLM,
        registry: SkillRegistry,
        clock: Clock,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    ) -> None:
        self._llm = llm
        self._registry = registry
        self._clock = clock
        self._max_attempts = max_attempts

    async def plan(self, job_text: str, project: ProjectContext, ctx: CallContext) -> PlanResult:
        """Plan a whole job."""
        return await self._run(job_text, project, ctx, replan=None)

    async def replan(
        self, job_text: str, project: ProjectContext, replan: ReplanContext, ctx: CallContext
    ) -> PlanResult:
        """Plan only the remaining work after a failure."""
        return await self._run(job_text, project, ctx, replan=replan)

    async def _run(
        self, job_text: str, project: ProjectContext, ctx: CallContext, replan: ReplanContext | None
    ) -> PlanResult:
        known = {s.name for s in self._registry}
        needs = {s.name: getattr(s, "needs", ()) for s in self._registry}
        existing = {t.id for t in replan.done} if replan else set()
        messages = self._messages(job_text, project, replan)
        usage = Usage()
        issues: list[str] = []
        for attempt in range(1, self._max_attempts + 1):
            try:
                answer = await self._llm.structured("planner", messages, PlanDraft, ctx)
            except StructuredOutputError as exc:
                return self._give_up(usage, attempt, exc.issues)
            usage = _sum_usage(usage, answer.usage)
            draft = wire_needs(answer.value, needs)
            issues = find_graph_issues(draft, known, existing) or self._input_issues(draft, project)
            if not issues:
                return PlanResult(
                    status="ok",
                    tasks=tuple(self._build(t) for t in draft.tasks),
                    gaps=tuple(draft.skill_gaps),
                    usage=usage,
                    attempts=attempt,
                )
            messages = [
                *messages,
                {"role": "assistant", "content": answer.value.model_dump_json()},
                {
                    "role": "user",
                    "content": "That plan has problems:\n"
                    + "\n".join(f"- {i}" for i in issues)
                    + "\nReply with the full corrected plan.",
                },
            ]
        return self._give_up(usage, self._max_attempts, issues)

    def _messages(
        self, job_text: str, project: ProjectContext, replan: ReplanContext | None
    ) -> list[Message]:
        catalog: list[dict[str, Any]] = [
            {
                "name": s.name,
                "description": s.description,
                "irreversible": s.irreversible,
                "input_schema": json.dumps(s.input_model.model_json_schema()),
            }
            for s in self._registry
        ]
        system = render(
            "planner",
            today=self._clock.now().date().isoformat(),
            project=project,
            skills=catalog,
            task_types=list(TaskType.__args__),  # type: ignore[attr-defined]
            replan=replan,
        )
        safe_text = job_text.replace("</job>", "< /job>")  # the job text cannot close its own tag
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": f"<job>\n{safe_text}\n</job>"},
        ]

    def _input_issues(self, draft: PlanDraft, project: ProjectContext) -> list[str]:
        """A task its skill would refuse is sent back to the model now, not at run time."""
        issues = []
        files = {d.id: d.filename for d in project.documents}
        for task in draft.tasks:
            doc = task.input.get("document_id")
            if files and isinstance(doc, str) and doc not in files:
                # a model can miscopy a long id; it would only fail later as "file not found"
                known = ", ".join(f"{i} ({n})" for i, n in files.items())
                issues.append(
                    f"task {task.key}: document_id {doc!r} is not a file here; use one of {known}"
                )
            skill = self._registry.get(task.skill)
            clean = {k: v for k, v in task.input.items() if k not in STRIPPED_INPUT_KEYS}
            try:
                skill.input_model.model_validate(clean)
            except ValidationError as exc:
                why = "; ".join(
                    f"{'.'.join(map(str, e['loc'])) or 'input'}: {e['msg']}" for e in exc.errors()
                )
                issues.append(f"task {task.key} ({task.skill}): input is not valid ({why})")
        return issues

    def _build(self, task: PlannedTask) -> PlanTask:
        skill = self._registry.get(task.skill)
        clean = {k: v for k, v in task.input.items() if k not in STRIPPED_INPUT_KEYS}
        return PlanTask(
            key=task.key,
            type=task.type,
            skill=task.skill,
            description=task.description,
            deps=tuple(task.deps),
            input=clean,
            irreversible=skill.irreversible,  # from the skill, not the model
        )

    @staticmethod
    def _give_up(usage: Usage, attempts: int, issues: list[str]) -> PlanResult:
        shown = "; ".join(issues[:3]) or "the model did not return a usable plan"
        return PlanResult(
            status="needs_human",
            handoff=Handoff(
                question=f"I could not turn this job into a valid plan ({shown}). "
                "Can you rephrase it or split it into smaller steps?",
                options=["Rewrite the job", "Cancel the job"],
            ),
            usage=usage,
            attempts=attempts,
            issues=tuple(issues),
        )
