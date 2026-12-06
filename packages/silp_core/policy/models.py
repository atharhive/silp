"""Policy vocabulary: roles, actors, decisions and the YAML config schema (PRD 4 and 13)."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

Role = Literal["admin", "project_manager", "site_engineer", "finance", "viewer", "service"]


@dataclass(frozen=True)
class Actor:
    """Who is acting. The executor acts as `service`."""

    user_id: str
    role: Role


@dataclass(frozen=True)
class ApprovalStep:
    """One human sign-off. `amount_limited` steps are bounded by the approver's PO limit."""

    role: Role
    amount_limited: bool = False


@dataclass(frozen=True)
class Allow:
    """The action may proceed now."""


@dataclass(frozen=True)
class RequireApproval:
    """The action is blocked until every step is approved, in order."""

    steps: tuple[ApprovalStep, ...]
    reason: str


@dataclass(frozen=True)
class Deny:
    """The action is not permitted for this actor."""

    reason: str


Decision = Allow | RequireApproval | Deny


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class When(_Strict):
    """Rule condition. Only an amount ceiling is supported."""

    amount_inr_lte: int | None = None


class Rule(_Strict):
    """Maps an action (and optional condition) to the role that must approve it."""

    action: str
    when: When | None = None
    require_role: Role


class Limits(_Strict):
    """Per-PO approval ceilings in rupees."""

    project_manager: int = Field(gt=0)
    finance: int = Field(gt=0)


class PolicyConfig(_Strict):
    """The whole policy file."""

    limits_inr: Limits
    rules: list[Rule]
    always_human: list[str]
    first_time_vendor_role: Role = "project_manager"
    escalation_hours: int = Field(default=24, gt=0)


def edited(
    config: PolicyConfig,
    *,
    project_manager: int,
    finance: int,
    escalation_hours: int | None = None,
    first_time_vendor_role: Role | None = None,
) -> PolicyConfig:
    """A copy of `config` with new approval limits. Raises ValueError if they make no sense.

    The PO amount rules are rewritten to the new ceilings so the limits and the rules cannot
    disagree. Which actions always need a human is never changed here.
    """
    if project_manager <= 0 or finance <= 0:
        raise ValueError("limits must be positive amounts in rupees")
    if project_manager >= finance:
        raise ValueError("the project manager limit must be below the finance limit")
    hours = config.escalation_hours if escalation_hours is None else escalation_hours
    if not 1 <= hours <= 720:
        raise ValueError("escalation must be between 1 and 720 hours")
    ceilings = iter((project_manager, finance))
    rules = []
    for rule in config.rules:
        if rule.action == "issue_po" and rule.when and rule.when.amount_inr_lte is not None:
            rule = rule.model_copy(update={"when": When(amount_inr_lte=next(ceilings))})
        rules.append(rule)
    return config.model_copy(
        update={
            "limits_inr": Limits(project_manager=project_manager, finance=finance),
            "rules": rules,
            "escalation_hours": hours,
            "first_time_vendor_role": first_time_vendor_role or config.first_time_vendor_role,
        }
    )


def load_policy(path: Path) -> PolicyConfig:
    """Load and validate a policy YAML file. Unknown keys or roles raise ValidationError."""
    return PolicyConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
