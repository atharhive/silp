"""Plan data: what the LLM drafts, and the checks that make a draft a valid task graph (FR-02)."""

import json
from collections import deque
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, WithJsonSchema

from silp_schemas import Handoff, Usage

TaskType = Literal[
    "extract_bom",
    "discover_vendors",
    "send_rfq",
    "collect_quotes",
    "level_bids",
    "assess_lead_time",
    "request_approval",
    "create_po",
    "track_delivery",
    "custom_skill",
]


def _from_json_text(value: Any) -> Any:
    return json.loads(value or "{}") if isinstance(value, str) else value


# Strict structured output cannot express a free-form object (it becomes `{}` only), so the model
# is shown a string holding JSON and we parse it. Found in a live run: the model sent `{}` for
# every task input until this was changed.
JsonObject = Annotated[
    dict[str, Any],
    BeforeValidator(_from_json_text),
    WithJsonSchema(
        {
            "type": "string",
            "description": (
                'A JSON object as text, for example {"project_id": "01ABC"}. Use "{}" for none.'
            ),
        }
    ),
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PlannedTask(_Strict):
    """One task as drafted by the model. `key` is local to the draft; real ids come later."""

    key: str = Field(min_length=1, max_length=40)
    type: TaskType
    skill: str
    description: str
    deps: list[str] = Field(default_factory=list)
    input: JsonObject = Field(default_factory=dict)


class SkillGap(_Strict):
    """Work the plan needs that no registered skill can do (FR-26)."""

    description: str
    example_input: JsonObject = Field(default_factory=dict)
    expected_output: str = ""


class PlanDraft(_Strict):
    """The model's answer: tasks plus any capability gaps."""

    tasks: list[PlannedTask]
    skill_gaps: list[SkillGap] = Field(default_factory=list)


def find_graph_issues(
    draft: PlanDraft,
    known_skills: Collection[str],
    existing_task_ids: Collection[str] = (),
) -> list[str]:
    """Everything wrong with `draft` as a task graph; empty means it is a valid DAG (T-PLAN-01).

    `existing_task_ids` are tasks already in the job (done work a replan may depend on).
    """
    issues: list[str] = []
    keys = [t.key for t in draft.tasks]
    if not draft.tasks and not draft.skill_gaps:
        issues.append("the plan has no tasks")
    dupes = sorted({k for k in keys if keys.count(k) > 1})
    if dupes:
        issues.append(f"duplicate task keys: {dupes}")
    valid_targets = set(keys) | set(existing_task_ids)
    for task in draft.tasks:
        if task.skill not in known_skills:
            issues.append(f"task {task.key}: unknown skill {task.skill!r}")
        for dep in task.deps:
            if dep == task.key:
                issues.append(f"task {task.key} depends on itself")
            elif dep not in valid_targets:
                issues.append(f"task {task.key}: dependency {dep!r} does not exist")
    if not dupes and _has_cycle(draft):
        issues.append("the dependencies contain a cycle")
    return issues


def wire_needs(draft: PlanDraft, needs: Mapping[str, Collection[str]]) -> PlanDraft:
    """Add the dependencies a skill reads from but the model left out.

    A skill only sees the results of its direct dependencies, so a quote parser planned without
    the BOM it matches against silently finds nothing. Only tasks in this draft are wired, and an
    edge that would close a cycle is left for `find_graph_issues` to report.
    """
    deps = {t.key: list(t.deps) for t in draft.tasks}

    def depends_on(src: str, dst: str) -> bool:
        seen, todo = set(), [src]
        while todo:
            k = todo.pop()
            if k == dst:
                return True
            if k not in seen:
                seen.add(k)
                todo += deps.get(k, [])
        return False

    for task in draft.tasks:
        for other in draft.tasks:
            if (
                other.skill in needs.get(task.skill, ())
                and other.key != task.key
                and other.key not in deps[task.key]
                and not depends_on(other.key, task.key)
            ):
                deps[task.key].append(other.key)
    tasks = [t.model_copy(update={"deps": deps[t.key]}) for t in draft.tasks]
    return draft.model_copy(update={"tasks": tasks})


def _has_cycle(draft: PlanDraft) -> bool:
    """Kahn's algorithm over dependencies inside the draft (external ids cannot form cycles)."""
    keys = {t.key for t in draft.tasks}
    indegree = {t.key: len([d for d in t.deps if d in keys and d != t.key]) for t in draft.tasks}
    dependents: dict[str, list[str]] = {k: [] for k in keys}
    for t in draft.tasks:
        for d in t.deps:
            if d in keys and d != t.key:
                dependents[d].append(t.key)
    ready = deque(k for k, n in indegree.items() if n == 0)
    seen = 0
    while ready:
        key = ready.popleft()
        seen += 1
        for nxt in dependents[key]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                ready.append(nxt)
    return seen != len(keys)


@dataclass(frozen=True)
class PlanTask:
    """A validated task. `irreversible` comes from the registered skill, never from the model."""

    key: str
    type: str
    skill: str
    description: str
    deps: tuple[str, ...]
    input: dict[str, Any]
    irreversible: bool


@dataclass(frozen=True)
class PlanResult:
    """Outcome of planning: a graph, or a handoff when the planner could not produce one."""

    status: Literal["ok", "needs_human"]
    tasks: tuple[PlanTask, ...] = ()
    gaps: tuple[SkillGap, ...] = ()
    handoff: Handoff | None = None
    usage: Usage = field(default_factory=Usage)
    attempts: int = 0
    issues: tuple[str, ...] = ()
