"""Policy engine: T-POL-01..04 plus RBAC and fail-closed behaviour."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from silp_core.policy import (
    Actor,
    Allow,
    ApprovalStep,
    Deny,
    PolicyEngine,
    RequireApproval,
    load_policy,
)

POLICY = Path(__file__).resolve().parents[2] / "config/policies/default.yaml"
ADMIN = Actor("u-admin", "admin")
PM = Actor("u-pm", "project_manager")
FIN = Actor("u-fin", "finance")
ENG = Actor("u-eng", "site_engineer")
VIEWER = Actor("u-view", "viewer")
AGENT = Actor("svc", "service")
LAKH = 100_000


@pytest.fixture
def engine() -> PolicyEngine:
    return PolicyEngine(load_policy(POLICY))


def roles(decision: object) -> list[str]:
    assert isinstance(decision, RequireApproval)
    return [s.role for s in decision.steps]


def test_default_policy_file_is_valid() -> None:
    cfg = load_policy(POLICY)
    assert cfg.limits_inr.project_manager == 5 * LAKH
    assert "issue_po" in cfg.always_human


def test_policy_file_rejects_unknown_role_and_keys(tmp_path: Path) -> None:
    bad = tmp_path / "p.yaml"
    bad.write_text(
        "limits_inr: {project_manager: 1, finance: 2}\n"
        "rules: [{action: issue_po, require_role: wizard}]\nalways_human: []\n"
    )
    with pytest.raises(ValidationError):
        load_policy(bad)


def test_po_routes_to_role_by_amount(engine: PolicyEngine) -> None:
    assert roles(engine.check(AGENT, "issue_po", {"amount_inr": 4 * LAKH})) == ["project_manager"]
    assert roles(engine.check(AGENT, "issue_po", {"amount_inr": 38 * LAKH})) == ["finance"]
    assert roles(engine.check(AGENT, "issue_po", {"amount_inr": 80 * LAKH})) == ["admin"]


def test_pm_can_approve_4_lakh_but_not_6_lakh(engine: PolicyEngine) -> None:  # T-POL-01
    step = ApprovalStep("project_manager", amount_limited=True)
    assert engine.can_decide(PM, "issue_po", step, {"amount_inr": 4 * LAKH}) == Allow()
    assert isinstance(engine.can_decide(PM, "issue_po", step, {"amount_inr": 6 * LAKH}), Deny)


def test_finance_limit_and_admin_override(engine: PolicyEngine) -> None:
    step = ApprovalStep("finance", amount_limited=True)
    assert engine.can_decide(FIN, "issue_po", step, {"amount_inr": 38 * LAKH}) == Allow()
    assert isinstance(engine.can_decide(FIN, "issue_po", step, {"amount_inr": 60 * LAKH}), Deny)
    assert engine.can_decide(ADMIN, "issue_po", step, {"amount_inr": 60 * LAKH}) == Allow()


def test_missing_amount_cannot_be_approved_by_limited_roles(engine: PolicyEngine) -> None:
    step = ApprovalStep("project_manager", amount_limited=True)
    assert isinstance(engine.can_decide(PM, "issue_po", step, {}), Deny)


def test_service_role_can_never_approve(engine: PolicyEngine) -> None:  # T-POL-02
    for step in (
        ApprovalStep("project_manager"),
        ApprovalStep("admin"),
        ApprovalStep("finance", True),
    ):
        assert isinstance(engine.can_decide(AGENT, "issue_po", step, {"amount_inr": 1}), Deny)


@pytest.mark.parametrize("action", ["send_rfq", "issue_po", "activate_skill", "delete_project"])
def test_always_human_actions_never_auto_execute(
    engine: PolicyEngine, action: str
) -> None:  # T-POL-03
    for actor in (ADMIN, AGENT):
        assert isinstance(engine.check(actor, action, {"amount_inr": 1}), RequireApproval)


def test_first_time_vendor_needs_pm_regardless_of_amount(engine: PolicyEngine) -> None:  # T-POL-04
    small = engine.check(AGENT, "issue_po", {"amount_inr": 1 * LAKH, "first_time_vendor": True})
    assert roles(small) == ["project_manager"]
    big = engine.check(AGENT, "issue_po", {"amount_inr": 38 * LAKH, "first_time_vendor": True})
    assert roles(big) == ["project_manager", "finance"]
    # Finance cannot stand in for the PM's first-time-vendor sign-off.
    pm_step = big.steps[0] if isinstance(big, RequireApproval) else None
    assert pm_step is not None
    assert isinstance(engine.can_decide(FIN, "issue_po", pm_step, {"amount_inr": 38 * LAKH}), Deny)
    assert engine.can_decide(PM, "issue_po", pm_step, {"amount_inr": 38 * LAKH}) == Allow()


def test_rbac_matrix_for_plain_actions(engine: PolicyEngine) -> None:
    assert engine.check(PM, "create_project") == Allow()
    assert isinstance(engine.check(ENG, "create_project"), Deny)
    assert engine.check(ENG, "raise_material_request") == Allow()
    assert isinstance(engine.check(VIEWER, "upload_document"), Deny)
    assert isinstance(engine.check(PM, "manage_users"), Deny)
    assert engine.check(ADMIN, "manage_users") == Allow()


def test_site_engineer_views_only_own_project(engine: PolicyEngine) -> None:
    assert engine.check(ENG, "view_project", {"is_project_member": True}) == Allow()
    assert isinstance(engine.check(ENG, "view_project", {}), Deny)


def test_roles_that_may_not_request_are_denied(engine: PolicyEngine) -> None:
    assert isinstance(engine.check(VIEWER, "send_rfq"), Deny)
    assert isinstance(engine.check(ENG, "issue_po", {"amount_inr": 1}), Deny)
    assert isinstance(engine.check(PM, "activate_skill"), Deny)


def test_unknown_action_is_denied(engine: PolicyEngine) -> None:
    decision = engine.check(ADMIN, "launch_rocket")
    assert isinstance(decision, Deny) and "unknown action" in decision.reason


def test_gated_action_outside_always_human_can_auto_allow_matching_role() -> None:
    cfg = load_policy(POLICY).model_copy(update={"always_human": []})
    eng = PolicyEngine(cfg)
    assert eng.check(PM, "send_rfq") == Allow()  # PM is the required role
    assert isinstance(eng.check(AGENT, "send_rfq"), RequireApproval)  # service must still ask
