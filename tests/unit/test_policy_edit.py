"""Editing approval limits at run time, and several processes seeing the same policy file."""

import os
from pathlib import Path

import pytest
import yaml

from silp_core.policy import Actor, Allow, Deny, PolicyEngine, RequireApproval, load_policy
from silp_core.policy.models import PolicyConfig, edited

DEFAULT = Path(__file__).resolve().parents[2] / "config/policies/default.yaml"
ADMIN = Actor("u1", "admin")
PM = Actor("u2", "project_manager")


def config() -> PolicyConfig:
    return load_policy(DEFAULT)


def required_roles(engine: PolicyEngine, amount: int) -> list[str]:
    decision = engine.check(ADMIN, "issue_po", {"amount_inr": amount})
    assert isinstance(decision, RequireApproval)
    return [s.role for s in decision.steps]


def test_editing_the_limits_moves_the_rule_ceilings_with_them() -> None:
    new = edited(config(), project_manager=200_000, finance=3_000_000)
    assert (new.limits_inr.project_manager, new.limits_inr.finance) == (200_000, 3_000_000)
    ceilings = [r.when.amount_inr_lte for r in new.rules if r.action == "issue_po" and r.when]
    assert ceilings == [200_000, 3_000_000]  # the rules and the limits never disagree
    assert config().limits_inr.project_manager == 500_000  # the original is untouched


@pytest.mark.parametrize(
    ("pm", "finance", "hours", "message"),
    [
        (0, 100, 24, "positive"),
        (300, 200, 24, "below"),
        (300, 300, 24, "below"),
        (100, 200, 0, "hours"),
        (100, 200, 10_000, "hours"),
    ],
)
def test_nonsense_limits_are_refused(pm: int, finance: int, hours: int, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        edited(config(), project_manager=pm, finance=finance, escalation_hours=hours)


def test_the_irreversible_actions_stay_behind_a_human() -> None:
    new = edited(config(), project_manager=1, finance=2)
    assert {"send_rfq", "issue_po"} <= set(new.always_human)


def test_an_applied_edit_changes_who_must_approve() -> None:
    engine = PolicyEngine(config())
    assert required_roles(engine, 400_000) == ["project_manager"]
    engine.apply(edited(config(), project_manager=100_000, finance=3_000_000))
    assert required_roles(engine, 400_000) == ["finance"]
    assert engine.limits == {"project_manager": 100_000, "finance": 3_000_000}


def test_a_pm_limit_edit_applies_to_who_may_decide() -> None:
    engine = PolicyEngine(config())
    decision = engine.check(ADMIN, "issue_po", {"amount_inr": 400_000})
    assert isinstance(decision, RequireApproval)
    step = decision.steps[0]
    assert isinstance(engine.can_decide(PM, "issue_po", step, {"amount_inr": 400_000}), Allow)
    engine.apply(edited(config(), project_manager=100_000, finance=3_000_000))
    assert isinstance(engine.can_decide(PM, "issue_po", step, {"amount_inr": 400_000}), Deny)


def test_a_saved_edit_is_picked_up_by_another_engine_on_the_same_file(tmp_path: Path) -> None:
    path = tmp_path / "policy.yaml"
    api = PolicyEngine(config(), source=path)
    worker = PolicyEngine(config(), source=path)
    assert required_roles(worker, 400_000) == ["project_manager"]
    api.apply(edited(config(), project_manager=100_000, finance=3_000_000))
    assert path.exists() and yaml.safe_load(path.read_text())["limits_inr"]["finance"] == 3_000_000
    assert required_roles(worker, 400_000) == ["finance"]  # no restart needed


def test_a_broken_file_never_loosens_the_policy(tmp_path: Path) -> None:
    path = tmp_path / "policy.yaml"
    engine = PolicyEngine(config(), source=path)
    engine.apply(edited(config(), project_manager=100_000, finance=3_000_000))
    path.write_text("limits_inr: {project_manager: nope}\n")
    os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns + 5_000_000))
    assert required_roles(engine, 400_000) == ["finance"]  # kept the last good policy
    assert engine.load_error is not None and "limits_inr" in engine.load_error


def test_starting_from_an_existing_override_file(tmp_path: Path) -> None:
    path = tmp_path / "policy.yaml"
    PolicyEngine(config(), source=path).apply(edited(config(), project_manager=1000, finance=2000))
    fresh = PolicyEngine.from_file(DEFAULT, override=path)
    assert fresh.limits == {"project_manager": 1000, "finance": 2000}
    assert (
        PolicyEngine.from_file(DEFAULT, override=tmp_path / "none.yaml").limits["project_manager"]
        == 500_000
    )
