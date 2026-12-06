"""EnvelopeBuilder: collects deduplicated citations and claims and scores confidence."""

from datetime import datetime
from typing import Any

from silp_core.trust import ConfidenceWeights, compute_confidence
from silp_schemas import Citation, Claim, ConfidenceBreakdown, Handoff, SilpEnvelope, Usage
from silp_schemas.envelope import CitationKind, Status


def clamp(value: float) -> float:
    """Confidence inputs live in [0, 1]."""
    return max(0.0, min(1.0, value))


class EnvelopeBuilder:
    """Builds one envelope. Citation ids are s1, s2, ...; claim ids are c1, c2, ..."""

    def __init__(self, skill: str, version: str, trace_id: str, now: datetime) -> None:
        self._skill, self._version, self._trace, self._now = skill, version, trace_id, now
        self._citations: list[Citation] = []
        self._claims: list[Claim] = []
        self._seen: dict[tuple[str, str, str], str] = {}

    def cite(
        self,
        kind: CitationKind,
        ref: str,
        snippet: str,
        *,
        url: str | None = None,
        at: datetime | None = None,
    ) -> str:
        """Add a citation (or reuse an identical one) and return its id."""
        key = (kind, ref, snippet)
        if key in self._seen:
            return self._seen[key]
        cid = f"s{len(self._citations) + 1}"
        self._citations.append(
            Citation(
                id=cid, kind=kind, ref=ref, url=url, snippet=snippet, retrieved_at=at or self._now
            )
        )
        self._seen[key] = cid
        return cid

    def claim(self, path: str, text: str, citation_ids: list[str]) -> str:
        """Add a claim about `path` in data, backed by citations."""
        cid = f"c{len(self._claims) + 1}"
        self._claims.append(Claim(id=cid, path=path, text=text, citation_ids=citation_ids))
        return cid

    def build(
        self,
        *,
        data: dict[str, Any],
        breakdown: ConfidenceBreakdown,
        weights: ConfidenceWeights | None = None,
        status: Status = "ok",
        handoff: Handoff | None = None,
        warnings: list[str] | None = None,
        usage: Usage | None = None,
    ) -> SilpEnvelope:
        """Finish the envelope; confidence is the weighted mean of the breakdown."""
        return SilpEnvelope(
            skill=self._skill,
            skill_version=self._version,
            trace_id=self._trace,
            status=status,
            data=data,
            claims=self._claims,
            citations=self._citations,
            confidence=compute_confidence(breakdown, weights),
            confidence_breakdown=breakdown,
            handoff=handoff,
            warnings=warnings or [],
            usage=usage or Usage(),
        )


def breakdown(
    source_coverage: float, grounding: float, self_consistency: float, parse_quality: float
) -> ConfidenceBreakdown:
    """A ConfidenceBreakdown with every input clamped to [0, 1]."""
    return ConfidenceBreakdown(
        source_coverage=clamp(source_coverage),
        grounding=clamp(grounding),
        self_consistency=clamp(self_consistency),
        parse_quality=clamp(parse_quality),
    )


def add_usage(a: Usage, b: Usage) -> Usage:
    """Sum two usages (tokens, cost, latency); the later model name wins."""
    return Usage(
        model=b.model or a.model,
        prompt_tokens=a.prompt_tokens + b.prompt_tokens,
        completion_tokens=a.completion_tokens + b.completion_tokens,
        cost_usd=a.cost_usd + b.cost_usd,
        cost_inr=a.cost_inr + b.cost_inr,
        latency_ms=a.latency_ms + b.latency_ms,
    )
