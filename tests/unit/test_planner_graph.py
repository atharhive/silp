"""Graph validation: T-PLAN-01 (valid DAG: no cycles, all deps exist)."""

from silp_core.planner import PlanDraft, PlannedTask, SkillGap, find_graph_issues

SKILLS = {"bom_extractor", "vendor_discovery"}


def task(key: str, deps: list[str] | None = None, skill: str = "bom_extractor") -> PlannedTask:
    return PlannedTask(key=key, type="extract_bom", skill=skill, description=key, deps=deps or [])


def issues(*tasks: PlannedTask, gaps: list[SkillGap] | None = None, existing=()) -> list[str]:  # type: ignore[no-untyped-def]
    return find_graph_issues(PlanDraft(tasks=list(tasks), skill_gaps=gaps or []), SKILLS, existing)


def test_valid_dag_has_no_issues() -> None:  # T-PLAN-01
    assert issues(task("a"), task("b", ["a"]), task("c", ["a"]), task("d", ["b", "c"])) == []


def test_two_and_three_task_cycles_are_found() -> None:  # T-PLAN-01
    assert "cycle" in issues(task("a", ["b"]), task("b", ["a"]))[0]
    assert "cycle" in issues(task("a", ["c"]), task("b", ["a"]), task("c", ["b"]))[0]


def test_self_dependency_and_missing_dependency() -> None:  # T-PLAN-01
    out = issues(task("a", ["a"]), task("b", ["ghost"]))
    assert any("depends on itself" in i for i in out)
    assert any("'ghost' does not exist" in i for i in out)


def test_duplicate_keys_and_unknown_skills() -> None:
    out = issues(task("a"), task("a"), task("b", skill="wizard"))
    assert any("duplicate task keys" in i for i in out)
    assert any("unknown skill 'wizard'" in i for i in out)


def test_empty_plan_is_invalid_but_a_gaps_only_plan_is_allowed() -> None:
    assert issues() == ["the plan has no tasks"]
    gap = SkillGap(description="convert rebar schedule to bar bending weights")
    assert issues(gaps=[gap]) == []


def test_dependencies_on_existing_finished_tasks_are_allowed_when_replanning() -> None:
    assert issues(task("a", ["01DONE"]), existing={"01DONE"}) == []
    assert issues(task("a", ["01DONE"])) != []
