"""Trust layer: citation enforcement, grounding checks and confidence scoring."""

from silp_core.trust.citations import enforce_citations, find_citation_issues, resolve_path
from silp_core.trust.confidence import (
    DEFAULT_THRESHOLD,
    ConfidenceWeights,
    apply_handoff_policy,
    compute_confidence,
)
from silp_core.trust.grounding import (
    GroundingReport,
    check_names,
    check_numbers,
    extract_numbers,
    filter_grounded,
    name_in_sources,
    number_in_sources,
)

__all__ = [
    "DEFAULT_THRESHOLD",
    "ConfidenceWeights",
    "GroundingReport",
    "apply_handoff_policy",
    "check_names",
    "check_numbers",
    "compute_confidence",
    "enforce_citations",
    "extract_numbers",
    "filter_grounded",
    "find_citation_issues",
    "name_in_sources",
    "number_in_sources",
    "resolve_path",
]
