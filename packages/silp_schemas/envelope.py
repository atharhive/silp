"""SilpEnvelope and its parts: the one output contract every skill and API call returns."""

from datetime import datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION: Literal["1.0"] = "1.0"

Status = Literal["ok", "partial", "needs_human", "error"]
CitationKind = Literal["document", "url", "event", "calculation"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Citation(_Model):
    """A pointer to the evidence behind a claim."""

    id: str
    kind: CitationKind
    ref: str = Field(description="Document/page, event id, or calculation name with its inputs.")
    url: str | None = None
    snippet: str = Field(description="Verbatim text from the source that supports the claim.")
    retrieved_at: datetime


class Claim(_Model):
    """A statement about a value in `data`, linked to at least one citation."""

    id: str
    path: str = Field(description="Simple JSONPath into `data`, e.g. $.recommendation.vendor_id.")
    text: str
    citation_ids: list[str] = Field(min_length=1)


class ConfidenceBreakdown(_Model):
    """Inputs to the confidence score, each in [0, 1]."""

    source_coverage: float = Field(ge=0, le=1)
    grounding: float = Field(ge=0, le=1)
    self_consistency: float = Field(ge=0, le=1)
    parse_quality: float = Field(ge=0, le=1)


class Handoff(_Model):
    """A specific question for a human, raised when Silp should not proceed alone."""

    question: str = Field(min_length=1)
    options: list[str] = Field(min_length=1)


class Usage(_Model):
    """Model usage for the call that produced the envelope."""

    model: str = ""
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0)
    cost_inr: float = Field(default=0.0, ge=0)
    latency_ms: int = Field(default=0, ge=0)


class SilpEnvelope(_Model):
    """Structured, cited, confidence-scored result of a skill call."""

    schema_version: Literal["1.0"] = SCHEMA_VERSION
    skill: str
    skill_version: str
    trace_id: str
    status: Status
    data: dict[str, Any] = Field(default_factory=dict)
    claims: list[Claim] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)
    confidence_breakdown: ConfidenceBreakdown
    handoff: Handoff | None = None
    warnings: list[str] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)

    @model_validator(mode="after")
    def _check_integrity(self) -> Self:
        citation_ids = [c.id for c in self.citations]
        if len(set(citation_ids)) != len(citation_ids):
            raise ValueError("duplicate citation ids")
        claim_ids = [c.id for c in self.claims]
        if len(set(claim_ids)) != len(claim_ids):
            raise ValueError("duplicate claim ids")
        known = set(citation_ids)
        for claim in self.claims:
            missing = [cid for cid in claim.citation_ids if cid not in known]
            if missing:
                raise ValueError(f"claim {claim.id} cites unknown citation ids: {missing}")
        if self.status == "needs_human" and self.handoff is None:
            raise ValueError("status needs_human requires a handoff")
        return self
