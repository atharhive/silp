"""vendor_discovery: registry first, then web search. Only vendors found in fetched text survive."""

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from silp_adapters.search import FetchedPage, PageFetcher, SearchError, SearchProvider
from silp_core.skills import SkillContext
from silp_core.skills.ports import RegistryVendor, VendorRegistry
from silp_core.trust.grounding import name_in_sources
from silp_schemas import Handoff, SilpEnvelope
from silp_schemas.envelope import CitationKind
from silp_skills.builder import EnvelopeBuilder, breakdown
from silp_skills.config import SkillsConfig
from silp_skills.vendor_discovery.extract import clean_title, extract_facts


class VendorDiscoveryInput(BaseModel):
    """What to buy and where."""

    model_config = ConfigDict(extra="forbid")
    category: str = Field(min_length=2)
    spec: str = ""
    location: str = Field(min_length=2)
    max_results: int = Field(default=5, ge=1, le=20)


class VendorDiscoveryOutput(BaseModel):
    """Vendors with their evidence."""

    model_config = ConfigDict(extra="forbid")
    vendors: list[dict[str, Any]]
    dropped: list[dict[str, str]] = Field(default_factory=list)


@dataclass(frozen=True)
class _Evidence:
    """A verbatim quote and where it came from."""

    kind: CitationKind
    ref: str
    snippet: str
    url: str | None = None
    at: datetime | None = None


@dataclass
class _Candidate:
    vendor_id: str
    name: str
    website: str | None
    city: str
    categories: list[str]
    email: str | None
    is_sample: bool
    registry_rank: int | None = None  # position in the registry result (same city first)
    gstin: str | None = None
    established: int | None = None
    rating: float | None = None
    evidence: list[_Evidence] = field(default_factory=list)


def _order(c: _Candidate) -> tuple[int, int, str]:
    """Registry vendors first in registry order; then web vendors with the most evidence."""
    if c.registry_rank is not None:
        return (0, c.registry_rank, c.name)
    return (1, -len(c.evidence), c.name)


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


class VendorDiscovery:
    """Finds vendors; never outputs one it cannot quote from a source."""

    name = "vendor_discovery"
    version = "1.0.0"
    description = "Find suppliers for a material near a location, with quoted evidence."
    input_model = VendorDiscoveryInput
    output_model = VendorDiscoveryOutput
    irreversible = False
    approval_action: str | None = None
    allowed_tools: list[str] = ["search", "fetch"]  # noqa: RUF012 - read-only

    def __init__(
        self,
        registry: VendorRegistry,
        search: SearchProvider | None = None,
        fetcher: PageFetcher | None = None,
        config: SkillsConfig | None = None,
    ) -> None:
        self._registry, self._search, self._fetcher = registry, search, fetcher
        self._cfg = config or SkillsConfig()

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        assert isinstance(inp, VendorDiscoveryInput)  # noqa: S101 - validated by the executor
        b = EnvelopeBuilder(self.name, self.version, ctx.trace_id, ctx.clock.now())
        now = ctx.clock.now()
        found: dict[str, _Candidate] = {}
        dropped: list[dict[str, str]] = []
        pages_tried = pages_ok = 0

        for rank, rv in enumerate(await self._registry.find(inp.category, inp.location)):
            found[_slug(rv.name)] = _from_registry(rv, rank)

        if self._search and self._fetcher:
            query = " ".join(p for p in (inp.category, inp.spec, "supplier", inp.location) if p)
            try:
                hits = await self._search.search(query, self._cfg.max_pages_per_query)
            except SearchError as exc:
                hits = []
                b.cite("calculation", "search/error", f"search failed: {exc}")
            for hit in hits[: self._cfg.max_pages_per_query]:
                pages_tried += 1
                try:
                    page = await self._fetcher.fetch(hit.url)
                except SearchError:
                    continue
                pages_ok += 1
                name = clean_title(hit.title)
                if not name or not name_in_sources(name, [page.text], threshold=0.9):
                    dropped.append(
                        {"name": name or hit.title, "reason": "name not found in page text"}
                    )
                    continue
                cand = found.setdefault(
                    _slug(name),
                    _Candidate(
                        f"web-{_slug(name)}",
                        name,
                        hit.url,
                        inp.location,
                        [inp.category],
                        None,
                        False,
                    ),
                )
                self._absorb(cand, name, page, inp)

        vendors = [c for c in found.values() if c.evidence or c.is_sample]
        # Registry vendors cite their registry record; web vendors cite quotes from fetched pages.
        out: list[dict[str, Any]] = []
        for cand in sorted(vendors, key=_order)[: inp.max_results]:
            out.append(self._emit(b, cand, len(out), now))
        if not out:
            return b.build(
                data={"vendors": [], "dropped": dropped},
                breakdown=breakdown(0, 1, 1, pages_ok / pages_tried if pages_tried else 0),
                status="needs_human",
                handoff=Handoff(
                    question=f"I found no verifiable {inp.category} suppliers near {inp.location}. "
                    "Can you suggest vendors or widen the area?",
                    options=["Widen the search area", "I will add vendors manually"],
                ),
                warnings=[d["name"] + ": " + d["reason"] for d in dropped],
            )
        candidates = len(found) + len(dropped)
        multi = sum(1 for v in out if len(v["evidence"]) >= 2) / len(out)
        return b.build(
            data={"vendors": out, "dropped": dropped},
            breakdown=breakdown(
                len(out) / max(1, candidates),
                len(found) / max(1, candidates),
                multi,
                pages_ok / pages_tried if pages_tried else 1.0,
            ),
            weights=self._cfg.confidence_for(self.name),
            warnings=[f"dropped {d['name']}: {d['reason']}" for d in dropped],
        )

    @staticmethod
    def _absorb(cand: _Candidate, name: str, page: FetchedPage, inp: VendorDiscoveryInput) -> None:
        facts = extract_facts(name, page.text)
        cand.gstin = cand.gstin or facts.gstin
        cand.email = cand.email or facts.email
        cand.established = cand.established or facts.established
        cand.rating = cand.rating or facts.rating
        if inp.location.lower() in page.text.lower():
            cand.city = inp.location
        for quote in facts.quotes:
            cand.evidence.append(_Evidence("url", page.url, quote, page.url, page.retrieved_at))

    @staticmethod
    def _emit(b: EnvelopeBuilder, c: _Candidate, index: int, now: datetime) -> dict[str, Any]:
        cites: list[str] = []
        evidence: list[dict[str, Any]] = []
        for e in c.evidence:
            cites.append(b.cite(e.kind, e.ref, e.snippet, url=e.url, at=e.at))
            evidence.append({"snippet": e.snippet, "url": e.url})
        b.claim(f"$.vendors[{index}].name", f"{c.name} appears in the cited source", cites)
        years = now.year - c.established if c.established else None
        return {
            "vendor_id": c.vendor_id, "name": c.name, "website": c.website, "city": c.city,
            "categories": c.categories, "email": c.email, "is_sample": c.is_sample,
            "evidence": evidence,
            "prequal": {"gst_found": c.gstin is not None, "gstin": c.gstin,
                        "years_active": years, "reviews": c.rating},
        }  # fmt: skip


def _from_registry(rv: RegistryVendor, rank: int) -> _Candidate:
    cand = _Candidate(
        rv.id, rv.name, rv.website, rv.city, list(rv.categories), rv.email, rv.is_sample,
        registry_rank=rank, gstin=rv.gstin, established=rv.established,
    )  # fmt: skip
    cand.evidence.append(_Evidence("document", f"registry/{rv.id}", rv.evidence))
    return cand
