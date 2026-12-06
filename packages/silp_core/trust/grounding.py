"""Grounding checks: names and numbers in output must appear in the cited source text (FR-34)."""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from rapidfuzz import fuzz

DEFAULT_NAME_THRESHOLD = 0.9
DEFAULT_NUMBER_TOLERANCE = 0.005

_NUMBER = re.compile(r"\d+(?:,\d+)*(?:\.\d+)?")
_NON_ALNUM = re.compile(r"[^0-9a-z]+")


@dataclass(frozen=True)
class GroundingReport:
    """Which checked values were found in the sources and which were not."""

    grounded: tuple[str, ...]
    ungrounded: tuple[str, ...]

    @property
    def score(self) -> float:
        """Share of checked values that are grounded; 1.0 when nothing was checked."""
        total = len(self.grounded) + len(self.ungrounded)
        return 1.0 if total == 0 else len(self.grounded) / total


def _normalise(text: str) -> str:
    return _NON_ALNUM.sub(" ", text.lower()).strip()


def name_in_sources(
    name: str, sources: Sequence[str], threshold: float = DEFAULT_NAME_THRESHOLD
) -> bool:
    """True if `name` fuzzy-matches (>= threshold) a passage of any source text."""
    needle = _normalise(name)
    if not needle:
        return False
    return any(fuzz.partial_ratio(needle, _normalise(src)) / 100 >= threshold for src in sources)


def extract_numbers(text: str) -> list[Decimal]:
    """Pull every number out of `text`; handles 5,00,000 (Indian) and 500,000 (western)."""
    numbers: list[Decimal] = []
    for raw in _NUMBER.findall(text):
        try:
            numbers.append(Decimal(raw.replace(",", "")))
        except InvalidOperation:  # pragma: no cover - regex only yields digit strings
            continue
    return numbers


def number_in_sources(
    value: Decimal | float | int,
    sources: Sequence[str],
    tolerance: float = DEFAULT_NUMBER_TOLERANCE,
) -> bool:
    """True if some number in the sources is within `tolerance` (relative) of `value`."""
    target = Decimal(str(value))
    allowed = abs(target) * Decimal(str(tolerance))
    return any(abs(found - target) <= allowed for src in sources for found in extract_numbers(src))


def check_names(
    names: Sequence[str], sources: Sequence[str], threshold: float = DEFAULT_NAME_THRESHOLD
) -> GroundingReport:
    """Check each name against the sources."""
    grounded = tuple(n for n in names if name_in_sources(n, sources, threshold))
    ungrounded = tuple(n for n in names if n not in grounded)
    return GroundingReport(grounded, ungrounded)


def check_numbers(
    values: Sequence[Decimal | float | int],
    sources: Sequence[str],
    tolerance: float = DEFAULT_NUMBER_TOLERANCE,
) -> GroundingReport:
    """Check each number against the sources."""
    ok = [v for v in values if number_in_sources(v, sources, tolerance)]
    bad = [v for v in values if not number_in_sources(v, sources, tolerance)]
    return GroundingReport(tuple(str(v) for v in ok), tuple(str(v) for v in bad))


def filter_grounded[T](
    items: Sequence[T],
    name_of: Callable[[T], str],
    sources: Sequence[str],
    threshold: float = DEFAULT_NAME_THRESHOLD,
) -> tuple[list[T], GroundingReport]:
    """Keep only items whose name is grounded; the report lists what was removed."""
    kept = [i for i in items if name_in_sources(name_of(i), sources, threshold)]
    dropped = [i for i in items if not name_in_sources(name_of(i), sources, threshold)]
    report = GroundingReport(tuple(name_of(i) for i in kept), tuple(name_of(i) for i in dropped))
    return kept, report
