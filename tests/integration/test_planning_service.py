"""PlanningService: plan events, plan review, skill gaps, budgets and replanning (FR-01..03, 09)."""

import json
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from silp_adapters.llm import DbUsageRecorder, ModelRouter, load_models_config
from silp_core.errors import BudgetExceeded
from silp_core.events import EventStore, projections
from silp_core.planner import (
    PlanDraft,
    PlanEditError,
    PlannedTask,
    Planner,
    PlanningService,
    SkillGap,
)
from silp_core.skills import SkillRegistry
from silp_db.models import Job, Task
from support import JOB, StepClock, ev, make_store
from support_llm import FakeClient, FakeStructuredLLM, reply
from support_rig import Rig
from support_skills import EchoSkill, FlakySkill

CONFIG = load_models_config(Path(__file__).resolve().parents[2] / "config/models.yaml")


def t(key: str, skill: str = "echo", deps: list[str] | None = None) -> PlannedTask:
    return PlannedTask(
        key=key, type="extract_bom", skill=skill, description=f"do {key}", deps=deps or []
    )


async def new_job(store: EventStore) -> None:
    await store.append(
        ev(
            "job_created",
            {
                "project_id": "01PROJ",
                "requester_id": "01USER",
                "channel": "web",
                "text": "Need 40 MT TMT",
            },
            job_id=JOB,
        )
    )


def service(rig: Rig, llm: FakeStructuredLLM, **kw: int) -> PlanningService:
    planner = Planner(llm, rig.registry, rig.clock)
    return PlanningService(planner, rig.store, rig.sessions, rig.clock, **kw)


async def tasks(sessions: async_sessionmaker[AsyncSession]) -> dict[str, Task]:
    async with sessions() as s:
        rows = (await s.scalars(select(Task).order_by(Task.created_at, Task.id))).all()
    return {r.description or r.id: r for r in rows}


async def job(sessions: async_sessionmaker[AsyncSession]) -> Job:
    async with sessions() as s:
        row = await s.get(Job, JOB)
    assert row is not None
    return row


async def test_plan_job_records_tasks_with_real_ids_and_starts_the_job(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = Rig(sessions, tmp_path, [EchoSkill("echo")])
    await new_job(rig.store)
    llm = FakeStructuredLLM([PlanDraft(tasks=[t("a"), t("b", deps=["a"])])])
    result = await service(rig, llm).plan_job(JOB)
    assert result.status == "ok"
    rows = await tasks(sessions)
    a, b = rows["do a"], rows["do b"]
    assert len(a.id) == 26 and a.id != "a"  # draft keys became ULIDs
    assert b.deps_json == [a.id]
    assert (await job(sessions)).status == "running" and (await job(sessions)).plan_version == 1
    assert await rig.executor.tick() == 1  # and the executor picks it up


async def test_big_plans_wait_for_the_requester_who_can_remove_tasks(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = Rig(sessions, tmp_path, [EchoSkill("echo")])
    await new_job(rig.store)
    draft = PlanDraft(tasks=[t("a"), t("b", deps=["a"]), t("c", deps=["a"])])
    svc = service(rig, FakeStructuredLLM([draft]), review_threshold=2)
    await svc.plan_job(JOB)
    assert (await job(sessions)).status == "plan_review"
    assert await rig.executor.tick() == 0  # nothing runs before confirmation

    rows = await tasks(sessions)
    with pytest.raises(PlanEditError, match="depend on a task being removed"):
        await svc.confirm_plan(JOB, [rows["do a"].id])
    with pytest.raises(PlanEditError, match="unknown task ids"):
        await svc.confirm_plan(JOB, ["01NOPE"])
    await svc.confirm_plan(JOB, [rows["do c"].id])
    assert (await tasks(sessions))["do c"].status == "cancelled"
    assert (await job(sessions)).status == "running"
    await rig.drain()
    assert (await job(sessions)).status == "done"  # cancelled tasks do not block completion
    with pytest.raises(PlanEditError, match="not awaiting plan review"):
        await svc.confirm_plan(JOB)


async def test_unplannable_job_asks_a_human_and_creates_no_tasks(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = Rig(sessions, tmp_path, [EchoSkill("echo")])
    await new_job(rig.store)
    bad = PlanDraft(tasks=[t("a", skill="wizard")])
    result = await service(rig, FakeStructuredLLM([bad, bad, bad])).plan_job(JOB)
    assert result.status == "needs_human"
    assert await tasks(sessions) == {}
    assert (await job(sessions)).status == "needs_human"
    assert (await rig.events("handoff_requested"))[0].payload["options"]


async def test_missing_capability_is_reported_as_a_skill_gap(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = Rig(sessions, tmp_path, [EchoSkill("echo")])
    await new_job(rig.store)
    gap = SkillGap(description="convert rebar schedule to bar bending weights")
    await service(rig, FakeStructuredLLM([PlanDraft(tasks=[], skill_gaps=[gap])])).plan_job(JOB)
    (event,) = await rig.events("skill_gap_detected")
    assert "bar bending" in event.payload["description"]
    assert (await job(sessions)).status == "needs_human"


async def test_budget_exhaustion_pauses_the_job_instead_of_failing_it(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = Rig(sessions, tmp_path, [EchoSkill("echo")])
    await new_job(rig.store)
    llm = FakeStructuredLLM([BudgetExceeded("job", 2.0, 2.0)])
    with pytest.raises(BudgetExceeded):
        await service(rig, llm).plan_job(JOB)
    assert (await job(sessions)).status == "paused"
    assert (await rig.events("budget_exceeded"))[0].payload["limit_usd"] == 2.0


async def test_only_created_jobs_can_be_planned(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = Rig(sessions, tmp_path, [EchoSkill("echo")])
    await new_job(rig.store)
    svc = service(rig, FakeStructuredLLM([PlanDraft(tasks=[t("a")])]))
    await svc.plan_job(JOB)
    with pytest.raises(PlanEditError, match="not created"):
        await svc.plan_job(JOB)


async def run_until_stable(rig: Rig, rounds: int = 8) -> None:
    for _ in range(rounds):
        await rig.executor.tick()
        rig.clock.advance(timedelta(minutes=10))


async def failing_job(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path, **svc_kw: int
) -> tuple[Rig, PlanningService, FakeStructuredLLM]:
    rig = Rig(sessions, tmp_path, [EchoSkill("echo"), FlakySkill("flaky", 99)], max_attempts=1)
    await new_job(rig.store)
    llm = FakeStructuredLLM([PlanDraft(tasks=[t("a"), t("b", "flaky", ["a"]), t("c", deps=["b"])])])
    svc = service(rig, llm, **svc_kw)
    rig.hook = svc.replan_after_failure
    rig.executor = rig.new_executor("w1")
    await svc.plan_job(JOB)
    return rig, svc, llm


async def test_a_failed_task_triggers_a_revised_plan_and_the_job_still_finishes(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig, _, llm = await failing_job(sessions, tmp_path)
    await rig.executor.tick()  # a runs
    a_id = (await tasks(sessions))["do a"].id
    llm.script.append(PlanDraft(tasks=[t("n1", deps=[a_id])]))  # revised plan builds on a
    await run_until_stable(rig)

    rows = await tasks(sessions)
    assert rows["do b"].status == "cancelled" and rows["do c"].status == "cancelled"
    assert rows["do n1"].status == "done" and rows["do n1"].deps_json == [a_id]
    assert (await job(sessions)).status == "done"
    assert (await job(sessions)).plan_version == 2
    (revised,) = await rig.events("plan_revised")
    assert revised.payload["auto"] and "503" in revised.payload["reason"]
    assert len(await rig.events("task_failed")) == 1  # the failure stays in the history


async def test_replans_are_capped_and_then_the_job_fails(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig, _, llm = await failing_job(sessions, tmp_path, max_replans=1)
    await rig.executor.tick()
    a_id = (await tasks(sessions))["do a"].id
    llm.script.append(PlanDraft(tasks=[t("n1", "flaky", [a_id])]))  # the revision fails too
    await run_until_stable(rig)
    assert len(await rig.events("plan_revised")) == 1
    assert (await job(sessions)).status == "failed"


async def test_an_unusable_revision_fails_the_job(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig, _, llm = await failing_job(sessions, tmp_path)
    await rig.executor.tick()
    bad = PlanDraft(tasks=[t("n1", skill="wizard")])
    llm.script.extend([bad, bad, bad])
    await run_until_stable(rig)
    assert (await job(sessions)).status == "failed"
    assert await rig.events("plan_revised") == []


async def test_projections_rebuild_identically_after_a_replan(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig, _, llm = await failing_job(sessions, tmp_path)
    await rig.executor.tick()
    llm.script.append(PlanDraft(tasks=[t("n1", deps=[(await tasks(sessions))["do a"].id])]))
    await run_until_stable(rig)
    async with sessions() as s:
        live = await projections.snapshot_job(s, JOB)
    await rig.store.rebuild_job(JOB)
    async with sessions() as s:
        assert await projections.snapshot_job(s, JOB) == live


async def test_planner_through_the_real_router_with_scripted_json(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    plan = {
        "tasks": [
            {"key": "t1", "type": "extract_bom", "skill": "echo", "description": "read BOQ"},
            {"key": "t2", "type": "discover_vendors", "skill": "echo", "description": "find",
             "deps": ["t1"]},
        ]
    }  # fmt: skip
    client = FakeClient([reply("not json at all"), reply("```json\n" + json.dumps(plan) + "\n```")])
    clock = StepClock()
    router = ModelRouter(
        config=CONFIG,
        profile="cloud",
        clients={"openrouter": client},
        recorder=DbUsageRecorder(sessions, clock),
        clock=clock,
    )
    registry = SkillRegistry()
    registry.register(EchoSkill("echo"))
    store = make_store(sessions, clock=clock)
    await new_job(store)
    svc = PlanningService(Planner(router, registry, clock), store, sessions, clock)
    result = await svc.plan_job(JOB)
    assert result.status == "ok" and [x.key for x in result.tasks] == ["t1", "t2"]
    assert len(client.calls) == 2  # the router repaired the first reply before the planner saw it
    assert client.calls[0].model == "anthropic/claude-sonnet-5.5"
    assert result.usage.cost_usd == pytest.approx(0.02)


async def test_an_unreachable_model_hands_the_job_to_a_person_instead_of_crashing(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    from silp_core.errors import PermanentLLMError

    rig = Rig(sessions, tmp_path, [EchoSkill("echo")])
    await new_job(rig.store)
    llm = FakeStructuredLLM([PermanentLLMError("no model is configured: set OPENROUTER_API_KEY")])
    result = await service(rig, llm).plan_job(JOB)
    assert result.status == "needs_human" and result.handoff is not None
    assert "OPENROUTER_API_KEY" in result.handoff.question
    assert (await job(sessions)).status == "needs_human"  # not stuck in 'created'
    assert (await rig.events("handoff_requested"))[0].payload["options"]
    assert await tasks(sessions) == {}
