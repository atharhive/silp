"""Facts a vendor page states about itself. Everything returned is a quote from the page."""

import re
from dataclasses import dataclass

GSTIN = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
SINCE = re.compile(
    r"\b(?:since|established(?: in)?|est\.?|founded(?: in)?)\s*(19[5-9]\d|20[0-4]\d)\b", re.I
)
RATING = re.compile(r"\b(?:rated|rating)[:\s]*(\d(?:\.\d)?)\s*(?:/|out of)\s*5\b", re.I)
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")


@dataclass(frozen=True)
class PageFacts:
    """What one page says about one vendor. `quotes` are verbatim sentences from the page."""

    gstin: str | None
    email: str | None
    established: int | None
    rating: float | None
    quotes: tuple[str, ...]


def sentences(text: str) -> list[str]:
    """Split page text into trimmed sentences and lines."""
    return [s.strip() for s in _SENTENCE.split(text) if s.strip()]


def sentence_with(text: str, needle: str) -> str | None:
    """The first sentence containing `needle` (case-insensitive), verbatim."""
    low = needle.lower()
    return next((s for s in sentences(text) if low in s.lower()), None)


def extract_facts(name: str, text: str) -> PageFacts:
    """Pull GSTIN, email, founding year and rating, plus the quotes that prove them."""
    quotes: list[str] = []

    def keep(sentence: str | None) -> None:
        if sentence and sentence not in quotes:
            quotes.append(sentence)

    keep(sentence_with(text, name))
    gst = GSTIN.search(text)
    if gst:
        keep(sentence_with(text, gst.group()))
    since = SINCE.search(text)
    if since:
        keep(sentence_with(text, since.group()))
    rating = RATING.search(text)
    if rating:
        keep(sentence_with(text, rating.group()))
    mail = EMAIL.search(text)
    return PageFacts(
        gstin=gst.group() if gst else None,
        email=mail.group() if mail else None,
        established=int(since.group(1)) if since else None,
        rating=float(rating.group(1)) if rating else None,
        quotes=tuple(quotes),
    )


def clean_title(title: str) -> str:
    """'Acme Steel - TMT bars Pune | IndiaMART' -> 'Acme Steel'."""
    title = title.strip()
    prefix = "Sample \u2014 "  # fictional sample vendors keep their marker
    keep = prefix if title.startswith(prefix) else ""
    rest = title.removeprefix(prefix)
    head = re.split(r"\s+[-|\u2013\u2014:]\s+|\s*\|\s*", rest, maxsplit=1)[0]
    return (keep + head).strip()
