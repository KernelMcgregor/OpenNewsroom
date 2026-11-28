"""Web search (spec: Sourcing, layer 2; ADR 0014): the beat's search seeds through a search
provider, inside a hard daily search budget. Pluggable: anything with `search(query, days)`.

Tavily is the built-in provider. Every call is counted before it's made (a failed call can still
be billed), a spent budget makes no call, and the key goes only in an Authorization header that
isn't forwarded on a redirect; it never appears in an error. Results are untrusted, low-trust
leads: the scout stores them as evidence like any other article.
"""

import html
import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Protocol

from newsroom_memory.usage import UsageLedger

TAVILY = "https://api.tavily.com/search"
MAX_RESULTS = 10
MAX_REPLY_BYTES = 5 * 1024 * 1024

Post = Callable[[str, dict[str, Any], dict[str, str]], tuple[int, Any]]
MAX_CONTENT_CHARS = 8_000


@dataclass(frozen=True)
class SearchResult:
    url: str
    title: str
    content: str
    published_at: datetime | None


class WebSearch(Protocol):
    def search(
        self, query: str, days: int, domains: list[str] | None = None
    ) -> list[SearchResult]: ...


class SearchError(RuntimeError):
    pass


class SearchBudgetExceeded(SearchError):
    pass


def _http_post(url: str, body: dict[str, Any], headers: dict[str, str]) -> tuple[int, Any]:
    request = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST")
    request.add_header("Content-Type", "application/json")
    for name, value in headers.items():
        request.add_unredirected_header(name, value)  # never forwarded to a redirect's host
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return getattr(response, "status", 200), json.loads(response.read(MAX_REPLY_BYTES))
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read(64 * 1024))
        except ValueError:
            return exc.code, {}


class TavilySearch:
    def __init__(
        self,
        key: str,
        beat: str,
        searches_per_day: int,
        usage: UsageLedger,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        post: Post | None = None,
    ) -> None:
        key = key.strip()  # a CRLF .env leaves "\r"; urllib's error would then echo the key
        if any(ord(c) < 32 or ord(c) == 127 for c in key):
            raise SearchError("TAVILY_API_KEY contains control characters")
        self._key, self._beat, self._budget = key, beat, searches_per_day
        self._usage, self._now, self._post = usage, now, post or _http_post

    def search(self, query: str, days: int, domains: list[str] | None = None) -> list[SearchResult]:
        """Recent news for `query`, only on `domains` when given (corroboration, ADR 0030)."""
        now = self._now()
        spent = int(self._usage.today(self._beat, "searches", now))
        if spent >= self._budget:
            raise SearchBudgetExceeded(f"daily search budget reached ({spent} of {self._budget})")
        self._usage.add(self._beat, "searches", 1, now)
        body: dict[str, Any] = {"query": query, "topic": "news", "days": days,
                                "max_results": MAX_RESULTS}  # fmt: skip
        if domains:
            body["include_domains"] = list(domains)
        try:
            status, reply = self._post(TAVILY, body, {"Authorization": f"Bearer {self._key}"})
        except Exception as exc:  # report the kind only: messages can echo the request headers
            raise SearchError(f"search failed ({type(exc).__name__})") from exc
        if status != 200:
            detail = reply.get("detail", "error") if isinstance(reply, dict) else "error"
            raise SearchError(f"Tavily returned {status}: {self._masked(str(detail))[:300]}")
        results = reply.get("results") if isinstance(reply, dict) else None
        items = results[:MAX_RESULTS] if isinstance(results, list) else []
        return [r for r in map(_result, items) if r]

    def _masked(self, text: str) -> str:
        return text.replace(self._key, "***")


def _result(item: Any) -> SearchResult | None:
    if not isinstance(item, dict):
        return None
    url = str(item.get("url") or "")
    if not url.startswith(("https://", "http://")) or not urllib.parse.urlsplit(url).hostname:
        return None
    title = html.unescape(str(item.get("title") or ""))[:MAX_CONTENT_CHARS]
    content = html.unescape(str(item.get("content") or ""))[:MAX_CONTENT_CHARS]
    return SearchResult(url, title, content, _date(item.get("published_date")))


def _date(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            when = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return when.astimezone(UTC) if when.tzinfo else when.replace(tzinfo=UTC)
