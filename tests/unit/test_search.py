"""Search providers and page fetching, against mocked HTTP only."""

import json
from collections.abc import Callable
from datetime import timedelta

import httpx
import pytest

from silp_adapters.search import (
    BraveSearch,
    FixturePages,
    FixtureSearch,
    HttpPageFetcher,
    SearchError,
    SearchHit,
    SearxngSearch,
    TavilySearch,
    html_to_text,
)
from support import StepClock

Handler = Callable[[httpx.Request], httpx.Response]
ACME = {"title": "Acme Steel", "url": "https://acme.example", "content": "TMT bars"}


def client(handler: Handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_tavily_sends_the_query_and_maps_results() -> None:
    seen: dict[str, object] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.update(json.loads(req.content))
        return httpx.Response(200, json={"results": [ACME, {"title": "no url"}]})

    hits = await TavilySearch("tvly-key", client(handler)).search("tmt pune", 5)
    assert hits == [SearchHit("Acme Steel", "https://acme.example", "TMT bars")]
    assert seen["query"] == "tmt pune" and seen["max_results"] == 5


async def test_tavily_rotates_through_multiple_keys() -> None:
    """Test that multiple comma-separated keys are used in round-robin."""
    keys_used: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        keys_used.append(body["api_key"])
        return httpx.Response(200, json={"results": [ACME]})

    searcher = TavilySearch("key1,key2,key3", client(handler))
    
    # First three searches should use different keys in order
    await searcher.search("q1", 5)
    await searcher.search("q2", 5)
    await searcher.search("q3", 5)
    
    assert keys_used == ["key1", "key2", "key3"]
    
    # Fourth search should wrap around to key1
    await searcher.search("q4", 5)
    assert keys_used[-1] == "key1"


async def test_brave_uses_the_token_header_and_nested_results() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["x-subscription-token"] == "brave-key"
        assert req.url.params["q"] == "cement pune"
        item = {"title": "T", "url": "https://t.example", "description": "d"}
        return httpx.Response(200, json={"web": {"results": [item] * 3}})

    hits = await BraveSearch("brave-key", client(handler)).search("cement pune", 2)
    assert len(hits) == 2 and hits[0].snippet == "d"


async def test_searxng_requests_json_from_the_given_instance() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.host == "searx.local" and req.url.params["format"] == "json"
        item = {"title": "T", "url": "https://t.example", "content": "c"}
        return httpx.Response(200, json={"results": [item]})

    hits = await SearxngSearch("http://searx.local/", client(handler)).search("x", 3)
    assert [h.url for h in hits] == ["https://t.example"]


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401, json={"error": "bad key"}),
        httpx.Response(200, text="<html>"),
        httpx.Response(200, json=[1]),
    ],
)
async def test_provider_failures_become_search_errors_without_leaking_the_key(
    response: httpx.Response,
) -> None:
    with pytest.raises(SearchError) as info:
        await TavilySearch("tvly-SECRET", client(lambda r: response)).search("q", 3)
    assert "tvly-SECRET" not in str(info.value)


async def test_network_errors_become_search_errors() -> None:
    def boom(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    with pytest.raises(SearchError, match="ConnectError"):
        await BraveSearch("k", client(boom)).search("q", 3)


def test_html_to_text_drops_scripts_and_keeps_visible_text() -> None:
    html = (
        "<html><head><title>x</title></head><body><script>var a=1</script>"
        "<h1>Acme</h1><p>GSTIN  27ABCDE1234F1Z5</p><style>p{}</style></body></html>"
    )
    assert html_to_text(html) == "Acme\nGSTIN 27ABCDE1234F1Z5"


async def test_fetcher_reads_html_stamps_the_clock_and_refuses_other_schemes() -> None:
    clock = StepClock(step=timedelta(0))
    fetcher = HttpPageFetcher(
        client(lambda r: httpx.Response(200, html="<p>Acme, Pune</p>")), clock
    )
    got = await fetcher.fetch("https://acme.example")
    assert got.text == "Acme, Pune" and got.retrieved_at == clock.now()
    with pytest.raises(SearchError, match="non-http"):
        await fetcher.fetch("file:///etc/passwd")
    missing = HttpPageFetcher(client(lambda r: httpx.Response(404)), clock)
    with pytest.raises(SearchError, match="404"):
        await missing.fetch("https://gone.example")


async def test_fixture_search_and_pages_are_offline_and_exact() -> None:
    acme = SearchHit("Acme", "https://acme.example", "TMT")
    beta = SearchHit("Beta", "https://beta.example", "OPC")
    search = FixtureSearch({"tmt": [acme], "cement": [beta]})
    assert await search.search("TMT bars Pune", 5) == [acme]
    assert await search.search("sand", 5) == []
    pages = FixturePages({"https://acme.example": "Acme Steel"}, StepClock())
    assert (await pages.fetch("https://acme.example")).text == "Acme Steel"
    with pytest.raises(SearchError):
        await pages.fetch("https://other.example")
