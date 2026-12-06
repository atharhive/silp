"""Skill contract (PRD section 8): what the executor needs to run any skill."""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel

from silp_core.clock import Clock
from silp_core.errors import SilpError
from silp_schemas import SilpEnvelope


@dataclass(frozen=True)
class Mail:
    """An outbound email."""

    to: str
    subject: str
    body: str


class MailAdapter(Protocol):
    """Sends email. Sending twice with the same idempotency key must send once (FR-13)."""

    async def send(self, mail: Mail, idempotency_key: str) -> bool:
        """Return True if sent now, False if this key was already sent."""
        ...


@dataclass(frozen=True)
class SkillContext:
    """Everything a skill may touch. Skills never import infrastructure directly."""

    clock: Clock
    mail: MailAdapter
    trace_id: str
    job_id: str
    task_id: str
    idempotency_key: str
    # Results of the tasks this one depends on, keyed by task id (oldest plan first).
    upstream: Mapping[str, SilpEnvelope] = field(default_factory=dict)

    def upstream_from(self, skill: str) -> list[SilpEnvelope]:
        """Upstream envelopes produced by the named skill."""
        return [e for e in self.upstream.values() if e.skill == skill]


class Skill(Protocol):
    """A unit of capability. `irreversible` skills only run after human approval."""

    name: str
    version: str
    description: str

    @property
    def input_model(self) -> type[BaseModel]:
        """Pydantic model the executor validates task input against."""
        ...

    @property
    def output_model(self) -> type[BaseModel]:
        """Pydantic model describing `data` in the envelope this skill returns."""
        ...

    irreversible: bool
    approval_action: str | None
    allowed_tools: list[str]

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        """Do the work and return a cited, confidence-scored envelope."""
        ...


@runtime_checkable
class ApprovalContextProvider(Protocol):
    """An irreversible skill that works out the facts the policy needs (amount, first-time vendor).

    They come from verified upstream results, never from the task input a planner wrote.
    """

    def approval_context(self, upstream: Mapping[str, SilpEnvelope]) -> dict[str, Any]:
        """Facts for the policy check, e.g. {"amount_inr": 450000, "first_time_vendor": False}."""
        ...


class UnknownSkillError(SilpError):
    """The planner asked for a skill that is not registered."""


class RetryableError(SilpError):
    """A transient failure (timeout, 5xx). The executor retries with backoff."""


class TaskWaiting(SilpError):
    """Raised by a skill that must wait for a date or an external event (FR-08)."""

    def __init__(self, reason: str, wake_at: datetime | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.wake_at = wake_at


class SkillRegistry:
    """Looks skills up by name."""

    def __init__(self) -> None:
        self._skills: dict[str, Skill] = {}

    def register(self, skill: Skill) -> None:
        """Add a skill; re-registering a name replaces it (new version)."""
        self._skills[skill.name] = skill

    def get(self, name: str) -> Skill:
        """Return the skill or raise UnknownSkillError."""
        try:
            return self._skills[name]
        except KeyError:
            raise UnknownSkillError(f"no skill named {name!r}") from None

    def __iter__(self) -> Iterator[Skill]:
        return iter(self._skills.values())
