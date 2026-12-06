"""PolicyEngine: RBAC plus approval routing. Pure Python, no eval, fails closed (FR-20..FR-25)."""

import logging
import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from silp_core.policy.models import (
    Actor,
    Allow,
    ApprovalStep,
    Decision,
    Deny,
    PolicyConfig,
    RequireApproval,
    Role,
    load_policy,
)

log = logging.getLogger("silp.policy")

# PRD 4.2 for ordinary (reversible) actions.
ACTION_ROLES: dict[str, frozenset[Role]] = {
    "create_project": frozenset({"admin", "project_manager", "service"}),
    "start_job": frozenset({"admin", "project_manager", "service"}),
    "raise_material_request": frozenset({"admin", "project_manager", "site_engineer", "service"}),
    "upload_document": frozenset(
        {"admin", "project_manager", "site_engineer", "finance", "service"}
    ),
    "view_project": frozenset(
        {"admin", "project_manager", "site_engineer", "finance", "viewer", "service"}
    ),
    "run_skill": frozenset({"admin", "project_manager", "site_engineer", "service"}),
    "manage_users": frozenset({"admin"}),
    "pause_resume_agent": frozenset({"admin", "project_manager"}),
}

# Who may *ask* for an irreversible action. Asking never executes it; a human still decides.
# The service role is how the executor and MCP clients ask.
REQUEST_ROLES: dict[str, frozenset[Role]] = {
    "send_rfq": frozenset({"admin", "project_manager", "service"}),
    "issue_po": frozenset({"admin", "project_manager", "service"}),
    "activate_skill": frozenset({"admin", "service"}),
    "delete_project": frozenset({"admin", "service"}),
}


class PolicyEngine:
    """Decides what an actor may do and who must approve it."""

    def __init__(self, config: PolicyConfig, *, source: Path | None = None) -> None:
        """`source` is a file shared between processes: edits are saved there, and a change
        made by another process is picked up on the next decision."""
        self._source = source
        self._seen: int | None = self._mtime()
        self.load_error: str | None = None
        self._set(config)

    @classmethod
    def from_file(cls, default: Path, *, override: Path) -> "PolicyEngine":
        """The policy in `override` if it exists (edits made in the app), else `default`."""
        engine = cls(load_policy(default), source=override)
        engine._seen = None  # the file, if it exists, is newer than the default
        engine._refresh()
        return engine

    @property
    def config(self) -> PolicyConfig:
        self._refresh()
        return self._cfg

    @property
    def limits(self) -> dict[Role, int]:
        self._refresh()
        return dict(self._limits)

    def apply(self, config: PolicyConfig) -> None:
        """Use `config` from now on and, if there is a shared file, save it there."""
        self._set(config)
        if self._source is not None:
            self._source.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._source.with_name(self._source.name + ".tmp")
            tmp.write_text(
                yaml.safe_dump(config.model_dump(mode="json", exclude_none=True), sort_keys=False),
                encoding="utf-8",
            )
            os.replace(tmp, self._source)  # readers never see half a file
            self._seen = self._mtime()
        self.load_error = None

    def _set(self, config: PolicyConfig) -> None:
        self._cfg = config
        self._limits: dict[Role, int] = {
            "project_manager": config.limits_inr.project_manager,
            "finance": config.limits_inr.finance,
        }

    def _mtime(self) -> int | None:
        try:
            return self._source.stat().st_mtime_ns if self._source else None
        except FileNotFoundError:
            return None

    def _refresh(self) -> None:
        """Reload when another process changed the shared file. A bad file keeps the old policy."""
        now = self._mtime()
        if self._source is None or now is None or now == self._seen:
            return
        self._seen = now
        try:
            self._set(load_policy(self._source))
            self.load_error = None
        except (OSError, ValueError, ValidationError, yaml.YAMLError) as exc:
            self.load_error = str(exc)
            log.error("ignoring unreadable policy file %s: %s", self._source, exc)

    def check(self, actor: Actor, action: str, context: dict[str, Any] | None = None) -> Decision:
        """Evaluate `action` for `actor`. Unknown actions are denied."""
        self._refresh()
        ctx = context or {}
        if action in ACTION_ROLES:
            return self._check_plain(actor, action, ctx)
        if action in REQUEST_ROLES:
            return self._check_gated(actor, action, ctx)
        return Deny(f"unknown action: {action}")

    def can_decide(
        self,
        actor: Actor,
        action: str,
        step: ApprovalStep,
        context: dict[str, Any] | None = None,
    ) -> Allow | Deny:
        """May `actor` approve `step`? Re-checked server-side on every decision (FR-24)."""
        self._refresh()
        ctx = context or {}
        if actor.role == "service":
            return Deny("the service role can never approve")
        if actor.role == "admin":
            return Allow()
        if step.amount_limited and actor.role in self._limits:
            amount = ctx.get("amount_inr")
            if isinstance(amount, int | float) and amount <= self._limits[actor.role]:
                return Allow()
            return Deny(f"amount exceeds the {actor.role} limit")
        if actor.role == step.role:
            return Allow()
        return Deny(f"{action} needs {step.role} approval")

    def _check_plain(self, actor: Actor, action: str, ctx: dict[str, Any]) -> Decision:
        if actor.role not in ACTION_ROLES[action]:
            return Deny(f"role {actor.role} may not {action}")
        if (
            action == "view_project"
            and actor.role == "site_engineer"
            and not ctx.get("is_project_member")
        ):
            return Deny("site engineers can only view their own projects")
        return Allow()

    def _check_gated(self, actor: Actor, action: str, ctx: dict[str, Any]) -> Decision:
        if actor.role not in REQUEST_ROLES[action]:
            return Deny(f"role {actor.role} may not request {action}")
        steps = self._steps(action, ctx)
        if action in self._cfg.always_human:
            return RequireApproval(steps, f"{action} is irreversible and always needs a human")
        if len(steps) == 1 and steps[0].role == actor.role:
            return Allow()
        return RequireApproval(steps, f"{action} needs {steps[0].role} approval")

    def _steps(self, action: str, ctx: dict[str, Any]) -> tuple[ApprovalStep, ...]:
        amount = ctx.get("amount_inr")
        required = self._required_role(action, amount)
        amount_step = ApprovalStep(required, amount_limited=action == "issue_po")
        if action == "issue_po" and ctx.get("first_time_vendor"):
            first = ApprovalStep(self._cfg.first_time_vendor_role)
            if required == first.role:
                return (first,)  # the same person covers both; their own limit fits the amount
            return (first, amount_step)
        return (amount_step,)

    def _required_role(self, action: str, amount: Any) -> Role:
        """First matching rule wins. A missing amount only matches unconditional rules."""
        for rule in self._cfg.rules:
            if rule.action != action:
                continue
            ceiling = rule.when.amount_inr_lte if rule.when else None
            if ceiling is None:
                return rule.require_role
            if isinstance(amount, int | float) and amount <= ceiling:
                return rule.require_role
        return "admin"  # fail closed: nothing matched, only an admin may approve
