"""Helpers for building valid envelopes in tests."""

from datetime import UTC, datetime
from typing import Any

from silp_schemas import Citation, Claim, ConfidenceBreakdown, SilpEnvelope

NOW = datetime(2026, 12, 6, 10, 0, tzinfo=UTC)


def make_citation(cid: str = "s1", snippet: str = "Rate: ₹58,400/MT ex-works") -> Citation:
    return Citation(id=cid, kind="document", ref="doc_1/page/3", snippet=snippet, retrieved_at=NOW)


def make_envelope(**overrides: Any) -> SilpEnvelope:
    fields: dict[str, Any] = {
        "skill": "bid_leveler",
        "skill_version": "1.0.0",
        "trace_id": "01TRACE",
        "status": "ok",
        "data": {"recommendation": {"vendor_id": "v1"}},
        "claims": [
            Claim(
                id="c1",
                path="$.recommendation.vendor_id",
                text="v1 has lowest landed cost",
                citation_ids=["s1"],
            )
        ],
        "citations": [make_citation()],
        "confidence": 0.8,
        "confidence_breakdown": ConfidenceBreakdown(
            source_coverage=0.9, grounding=1.0, self_consistency=0.75, parse_quality=0.8
        ),
    }
    fields.update(overrides)
    return SilpEnvelope(**fields)
