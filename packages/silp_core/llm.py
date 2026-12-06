"""What the core needs from a language model: structured answers with usage. No provider details."""

from dataclasses import dataclass
from typing import Literal, Protocol, TypeVar

from pydantic import BaseModel

from silp_schemas import Usage

T = TypeVar("T", bound=BaseModel)
Role = Literal["planner", "extractor", "forge"]
Message = dict[str, str]


@dataclass(frozen=True)
class CallContext:
    """Where a model call comes from, for tracing, cost attribution and budgets (FR-07)."""

    trace_id: str
    job_id: str | None = None
    task_id: str | None = None


@dataclass(frozen=True)
class Structured[T: BaseModel]:
    """A validated model answer plus what it cost (summed over repair/retry calls)."""

    value: T
    usage: Usage


class StructuredLLM(Protocol):
    """Implemented by ModelRouter and by test fakes."""

    async def structured(
        self, role: Role, messages: list[Message], schema: type[T], ctx: CallContext
    ) -> Structured[T]:
        """Ask for JSON matching `schema`. Raises StructuredOutputError after repair and retry."""
        ...
