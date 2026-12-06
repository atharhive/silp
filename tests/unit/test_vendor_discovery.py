"""vendor_discovery: registry first, web second, nothing without a quote from a source."""

from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from silp_adapters.registry import YamlVendorRegistry
from silp_adapters.search import (
    FixturePages,
    FixtureSearch,
    SearchHit,
    SearchProvider,
    TavilySearch,
)
from silp_core.trust import enforce_citations
from silp_skills.vendor_discovery import (
    VendorDiscovery,
    VendorDiscoveryInput,
    VendorDiscoveryOutput,
)
from silp_skills.vendor_discovery.extract import clean_title, extract_facts
from support import StepClock
from support_pipeline import context

REGISTRY = Path(__file__).resolve().parents[2] / "data/samples/vendors/registry.yaml"
CLOCK = StepClock(step=timedelta(0))
ASK = VendorDiscoveryInput(category="TMT bars", spec="Fe500D", location="Pune", max_results=10)

ACME = "https://tmt-pune.example/acme"
GHOST = "https://tmt-pune.example/ghost"
DEAD = "https://tmt-pune.example/dead"
PAGES = {
    ACME: "Welcome. Acme Metals Pvt Ltd supplies Fe500D TMT bars across Pune. "
    "Established in 2009. GSTIN 27ABCDE1234F1Z5. Rated 4.2/5 by 120 customers. "
    "Write to sales@acmemetals.example for quotes.",
    GHOST: "Cheap steel deals. Contact us today. Pune delivery available.",
}
HITS = [
    SearchHit("Acme Metals Pvt Ltd - TMT bars Pune | Directory", ACME, "TMT"),
    SearchHit("Phantom Metals - best TMT", GHOST, "TMT"),
    SearchHit("Dead Link Traders", DEAD, "TMT"),
]


def skill(
    search: SearchProvider | None = None, pages: FixturePages | None = None
) -> VendorDiscovery:
    return VendorDiscovery(
        YamlVendorRegistry(REGISTRY),
        search or FixtureSearch({"tmt": HITS}),
        pages or FixturePages(PAGES, CLOCK),
    )


async def discover(s: VendorDiscovery, inp: VendorDiscoveryInput = ASK):  # type: ignore[no-untyped-def]
    return await s.run(context(clock=CLOCK), inp)


async def test_registry_vendors_come_first_flagged_as_samples_with_their_record_as_evidence() -> (
    None
):
    env = await discover(skill())
    VendorDiscoveryOutput.model_validate(env.data)  # T-SCHEMA-01
    enforce_citations(env)
    names = [v["name"] for v in env.data["vendors"]]
    assert names[:3] == [
        "Sample — Acme Steel Traders",
        "Sample — City Building Supply",
        "Sample — Budget Bars Co",
    ]  # Pune ones first, then Pimpri-Chinchwad
    first = env.data["vendors"][0]
    assert first["is_sample"] and first["email"] == "sales@acme-steel.example"
    assert first["prequal"]["gst_found"] and first["prequal"]["gstin"] == "27AAAAA0000A1Z5"
    assert first["prequal"]["years_active"] == CLOCK.now().year - 2004
    assert "GSTIN 27AAAAA0000A1Z5" in first["evidence"][0]["snippet"]


async def test_web_vendor_gets_verbatim_quotes_and_facts_from_the_page() -> None:
    env = await discover(skill())
    web = next(v for v in env.data["vendors"] if v["vendor_id"].startswith("web-"))
    assert web["name"] == "Acme Metals Pvt Ltd" and web["is_sample"] is False
    assert web["email"] == "sales@acmemetals.example"
    assert web["prequal"] == {"gst_found": True, "gstin": "27ABCDE1234F1Z5",
                              "years_active": CLOCK.now().year - 2009, "reviews": 4.2}  # fmt: skip
    quotes = [e["snippet"] for e in web["evidence"]]
    assert all(q in PAGES[ACME] for q in quotes)  # every snippet is verbatim page text
    assert any("27ABCDE1234F1Z5" in q for q in quotes)
    assert {c.url for c in env.citations if c.kind == "url"} == {ACME}


async def test_a_vendor_name_not_in_the_page_is_stripped_and_flagged() -> None:  # T-GROUND-01
    env = await discover(skill())
    assert "Phantom Metals" not in [v["name"] for v in env.data["vendors"]]
    assert env.data["dropped"] == [
        {"name": "Phantom Metals", "reason": "name not found in page text"}
    ]
    assert any("Phantom Metals" in w for w in env.warnings)


async def test_unreachable_pages_lower_parse_quality_but_do_not_fail_the_skill() -> None:
    env = await discover(skill())
    assert env.status == "ok"
    assert env.confidence_breakdown.parse_quality == pytest.approx(2 / 3)  # DEAD has no page


async def test_a_failing_search_provider_falls_back_to_the_registry() -> None:
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    env = await discover(skill(search=TavilySearch("key", http)))
    assert env.status == "ok" and all(v["is_sample"] for v in env.data["vendors"])


async def test_max_results_caps_the_list() -> None:
    env = await discover(skill(), ASK.model_copy(update={"max_results": 2}))
    assert len(env.data["vendors"]) == 2


async def test_nothing_verifiable_asks_a_human() -> None:
    nothing = VendorDiscoveryInput(category="helicopters", location="Pune")
    env = await discover(skill(search=FixtureSearch({})), nothing)
    assert env.status == "needs_human" and env.handoff is not None
    assert "helicopters" in env.handoff.question and env.data["vendors"] == []


def test_title_cleaning_keeps_the_sample_marker_and_drops_site_suffixes() -> None:
    assert clean_title("Acme Metals Pvt Ltd - TMT bars Pune | Directory") == "Acme Metals Pvt Ltd"
    assert clean_title("Sample — Acme Steel — TMT bars") == "Sample — Acme Steel"
    assert clean_title("City Supply") == "City Supply"


def test_facts_are_quoted_not_paraphrased() -> None:
    facts = extract_facts("Acme Metals Pvt Ltd", PAGES[ACME])
    assert facts.gstin == "27ABCDE1234F1Z5" and facts.established == 2009 and facts.rating == 4.2
    assert all(q in PAGES[ACME] for q in facts.quotes)
    empty = extract_facts("Nobody", "No facts here.")
    assert empty.gstin is None and empty.established is None and empty.quotes == ()
