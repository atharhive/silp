"""Confidence scoring and low-confidence handoff (FR-32, FR-33). Formula in docs/trust.md."""

from dataclasses import dataclass

from silp_schemas import ConfidenceBreakdown, Handoff, SilpEnvelope

DEFAULT_THRESHOLD = 0.6


@dataclass(frozen=True)
class ConfidenceWeights:
    """Per-skill weights for the four confidence inputs. They need not sum to 1."""

    source_coverage: float = 0.3
    grounding: float = 0.3
    self_consistency: float = 0.2
    parse_quality: float = 0.2

    def __post_init__(self) -> None:
        values = (self.source_coverage, self.grounding, self.self_consistency, self.parse_quality)
        if any(v < 0 for v in values) or sum(values) <= 0:
            raise ValueError("weights must be non-negative with a positive sum")


def compute_confidence(
    breakdown: ConfidenceBreakdown, weights: ConfidenceWeights | None = None
) -> float:
    """Weighted mean of the breakdown inputs, in [0, 1], rounded to 4 places."""
    w = weights or ConfidenceWeights()
    total = w.source_coverage + w.grounding + w.self_consistency + w.parse_quality
    weighted = (
        breakdown.source_coverage * w.source_coverage
        + breakdown.grounding * w.grounding
        + breakdown.self_consistency * w.self_consistency
        + breakdown.parse_quality * w.parse_quality
    )
    return round(weighted / total, 4)


def apply_handoff_policy(
    env: SilpEnvelope,
    *,
    threshold: float = DEFAULT_THRESHOLD,
    grounding_failed: bool = False,
    question: str | None = None,
    options: list[str] | None = None,
) -> SilpEnvelope:
    """Turn a low-confidence or ungrounded envelope into a needs_human envelope with a handoff.

    Envelopes that already ask a human are returned unchanged.
    """
    if env.status == "needs_human":
        return env
    if env.confidence >= threshold and not grounding_failed:
        return env
    reason = (
        "some values could not be found in the cited sources"
        if grounding_failed
        else f"confidence {env.confidence:.2f} is below the {threshold:.2f} threshold"
    )
    handoff = Handoff(
        question=question or f"{env.skill}: {reason}. How should Silp proceed?",
        options=options or ["Use this result anyway", "Provide more information", "Cancel"],
    )
    return env.model_copy(
        update={"status": "needs_human", "handoff": handoff, "warnings": [*env.warnings, reason]}
    )
