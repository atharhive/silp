"""Web search and page fetching (PRD 8.2). Providers are pluggable; none is called in tests."""

import re
from dataclasses import dataclass
from datetime import datetime
from html.parser import HTMLParser
from typing import ClassVar, Protocol

import httpx

from silp_core.clock import Clock
from silp_core.errors import SilpError


class SearchError(SilpError):
    """A search provider failed or rejected the request."""


@dataclass(frozen=True)
class SearchHit:
    """One search result."""

    title: str
    url: str
    snippet: str


@dataclass(frozen=True)
class FetchedPage:
    """A page's readable text and when it was read (used as the citation timestamp)."""

    url: str
    text: str
    retrieved_at: datetime


class SearchProvider(Protocol):
    """Finds pages for a query."""

    async def search(self, query: str, max_results: int) -> list[SearchHit]:
        """Return up to `max_results` hits, best first."""
        ...


class PageFetcher(Protocol):
    """Reads a page as text."""

    async def fetch(self, url: str) -> FetchedPage:
        """Return the page text or raise SearchError."""
        ...


async def _get_json(
    http: httpx.AsyncClient, method: str, url: str, **kwargs: object
) -> dict[str, object]:
    try:
        resp = await http.request(method, url, timeout=20, **kwargs)  # type: ignore[arg-type]
    except httpx.HTTPError as exc:
        raise SearchError(f"{type(exc).__name__} calling {url.split('?')[0]}") from exc
    if resp.status_code >= 400:
        raise SearchError(f"search provider answered {resp.status_code}")
    try:
        body = resp.json()
    except ValueError as exc:
        raise SearchError("search provider returned invalid JSON") from exc
    if not isinstance(body, dict):
        raise SearchError("search provider returned an unexpected body")
    return body


def _hits(items: object, title: str, url: str, snippet: str, limit: int) -> list[SearchHit]:
    out: list[SearchHit] = []
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict) and item.get(url):
            out.append(
                SearchHit(str(item.get(title, "")), str(item[url]), str(item.get(snippet, "")))
            )
    return out[:limit]


class TavilySearch:
    """Tavily search API. The key goes in the request body and is never logged.
    
    Supports multiple API keys (comma-separated) for round-robin load distribution.
    Example: TavilySearch("key1,key2,key3", http) will rotate through keys.
    """

    def __init__(self, api_key: str, http: httpx.AsyncClient) -> None:
        self._keys = [k.strip() for k in api_key.split(",") if k.strip()]
        self._http = http
        self._current_index = 0
        
        if not self._keys:
            raise ValueError("At least one Tavily API key is required")

    def _next_key(self) -> str:
        """Get the next API key in round-robin fashion."""
        key = self._keys[self._current_index]
        self._current_index = (self._current_index + 1) % len(self._keys)
        return key

    async def search(self, query: str, max_results: int) -> list[SearchHit]:
        # Try with the next key in rotation
        key = self._next_key()
        
        try:
            body = await _get_json(
                self._http, "POST", "https://api.tavily.com/search",
                json={"api_key": key, "query": query, "max_results": max_results},
            )  # fmt: skip
            return _hits(body.get("results"), "title", "url", "content", max_results)
        except SearchError as exc:
            # If we have multiple keys and hit a rate limit, try the next one
            if len(self._keys) > 1 and ("429" in str(exc) or "rate limit" in str(exc).lower()):
                key = self._next_key()
                body = await _get_json(
                    self._http, "POST", "https://api.tavily.com/search",
                    json={"api_key": key, "query": query, "max_results": max_results},
                )  # fmt: skip
                return _hits(body.get("results"), "title", "url", "content", max_results)
            raise


class BraveSearch:
    """Brave Search API."""

    def __init__(self, api_key: str, http: httpx.AsyncClient) -> None:
        self._key, self._http = api_key, http

    async def search(self, query: str, max_results: int) -> list[SearchHit]:
        body = await _get_json(
            self._http, "GET", "https://api.search.brave.com/res/v1/web/search",
            params={"q": query, "count": max_results},
            headers={"X-Subscription-Token": self._key, "Accept": "application/json"},
        )  # fmt: skip
        web = body.get("web")
        results = web.get("results") if isinstance(web, dict) else None
        return _hits(results, "title", "url", "description", max_results)


class SearxngSearch:
    """A self-hosted SearXNG instance (JSON format enabled)."""

    def __init__(self, base_url: str, http: httpx.AsyncClient) -> None:
        self._base, self._http = base_url.rstrip("/"), http

    async def search(self, query: str, max_results: int) -> list[SearchHit]:
        body = await _get_json(
            self._http, "GET", f"{self._base}/search", params={"q": query, "format": "json"}
        )
        return _hits(body.get("results"), "title", "url", "content", max_results)


class FixtureSearch:
    """Sandbox search: returns canned hits for queries containing a keyword. Offline and exact."""

    def __init__(self, hits_by_keyword: dict[str, list[SearchHit]]) -> None:
        self._hits = {k.lower(): v for k, v in hits_by_keyword.items()}

    async def search(self, query: str, max_results: int) -> list[SearchHit]:
        found: list[SearchHit] = []
        for keyword, hits in self._hits.items():
            if keyword in query.lower():
                found.extend(h for h in hits if h not in found)
        return found[:max_results]


class _TextExtractor(HTMLParser):
    _SKIP: ClassVar[frozenset[str]] = frozenset({"script", "style", "noscript", "svg", "head"})

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skipping = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._SKIP:
            self._skipping += 1
        elif tag in {"p", "div", "br", "li", "tr", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP and self._skipping:
            self._skipping -= 1

    def handle_data(self, data: str) -> None:
        if not self._skipping:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    """Readable text from HTML: scripts and styles dropped, whitespace collapsed per line."""
    parser = _TextExtractor()
    parser.feed(html)
    lines = (
        re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in "".join(parser.parts).split("\n")
    )
    return "\n".join(line for line in lines if line)


class HttpPageFetcher:
    """Fetches pages over HTTP. Only http(s) URLs; response size is capped."""

    MAX_BYTES = 2_000_000

    def __init__(self, http: httpx.AsyncClient, clock: Clock) -> None:
        self._http, self._clock = http, clock

    async def fetch(self, url: str) -> FetchedPage:
        if not url.lower().startswith(("http://", "https://")):
            raise SearchError(f"refusing to fetch non-http URL: {url!r}")
        try:
            resp = await self._http.get(url, timeout=20, follow_redirects=True)
        except httpx.HTTPError as exc:
            raise SearchError(f"{type(exc).__name__} fetching {url}") from exc
        if resp.status_code >= 400:
            raise SearchError(f"{url} answered {resp.status_code}")
        body = resp.content[: self.MAX_BYTES].decode(resp.encoding or "utf-8", errors="replace")
        kind = resp.headers.get("content-type", "")
        text = html_to_text(body) if "html" in kind or body.lstrip().startswith("<") else body
        return FetchedPage(url, text, self._clock.now())


class FixturePages:
    """Sandbox fetcher: serves canned page text by URL."""

    def __init__(self, pages: dict[str, str], clock: Clock) -> None:
        self._pages, self._clock = pages, clock

    async def fetch(self, url: str) -> FetchedPage:
        if url not in self._pages:
            raise SearchError(f"no fixture page for {url}")
        return FetchedPage(url, self._pages[url], self._clock.now())
