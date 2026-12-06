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


def load_policy(path: Path) -> PolicyConfig:
    """Load and validate a policy YAML file. Unknown keys or roles raise ValidationError."""
    return PolicyConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
