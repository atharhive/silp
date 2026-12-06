"""Confidence formula (T-CONF-01) and handoff policy (T-CONF-02)."""

import pytest

from envelope_factory import make_envelope
from silp_core.trust import ConfidenceWeights, apply_handoff_policy, compute_confidence
from silp_schemas import ConfidenceBreakdown


def test_default_weights_known_value() -> None:  # T-CONF-01
    b = ConfidenceBreakdown(
        source_coverage=0.9, grounding=1.0, self_consistency=0.75, parse_quality=0.8
    )
    # 0.9*0.3 + 1.0*0.3 + 0.75*0.2 + 0.8*0.2 = 0.88
    assert compute_confidence(b) == 0.88


def test_custom_weights_are_normalised() -> None:  # T-CONF-01
    b = ConfidenceBreakdown(
        source_coverage=1.0, grounding=0.0, self_consistency=0.0, parse_quality=0.0
    )
    w = ConfidenceWeights(source_coverage=2, grounding=2, self_consistency=0, parse_quality=0)
    assert compute_confidence(b, w) == 0.5


def test_weights_must_be_valid() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        ConfidenceWeights(source_coverage=-1)
    with pytest.raises(ValueError, match="positive sum"):
        ConfidenceWeights(0, 0, 0, 0)


def test_low_confidence_becomes_needs_human_with_question() -> None:  # T-CONF-02
    out = apply_handoff_policy(make_envelope(confidence=0.4), question="Is vendor v1 approved?")
    assert out.status == "needs_human"
    assert out.handoff is not None
    assert out.handoff.question == "Is vendor v1 approved?"
    assert "below" in out.warnings[-1]


def test_confident_envelope_is_unchanged() -> None:
    env = make_envelope(confidence=0.9)
    assert apply_handoff_policy(env) is env


def test_threshold_is_inclusive() -> None:
    env = make_envelope(confidence=0.6)
    assert apply_handoff_policy(env, threshold=0.6).status == "ok"


def test_grounding_failure_forces_handoff_even_when_confident() -> None:
    out = apply_handoff_policy(make_envelope(confidence=0.95), grounding_failed=True)
    assert out.status == "needs_human"
    assert "cited sources" in out.warnings[-1]


def test_existing_handoff_is_left_alone() -> None:
    first = apply_handoff_policy(make_envelope(confidence=0.1))
    assert apply_handoff_policy(first) is first
