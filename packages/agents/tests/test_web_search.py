"""Web search (spec: Sourcing, layer 2): the beat's search seeds through a search provider,
inside a daily search budget. Results are low-trust leads, stored as evidence."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from newsroom_agents.web_search import SearchBudgetExceeded, SearchError, TavilySearch
from newsroom_memory.db import create_engine, migrate
from newsroom_memory.usage import UsageLedger

NOW = datetime(2026, 11, 24, 18, 0, tzinfo=UTC)
KEY = "tvly-secret-key"


class FakePost:
    def __init__(self, replies: list[tuple[int, dict[str, Any]]]) -> None:
        self.replies = replies
        self.calls: list[tuple[str, dict[str, Any], dict[str, str]]] = []

    def __call__(self, url: str, body: dict[str, Any], headers: dict[str, str]) -> Any:
        self.calls.append((url, body, headers))
        return self.replies.pop(0)


@pytest.fixture
def usage(tmp_path: Path) -> UsageLedger:
    engine = create_engine(f"sqlite:///{tmp_path / 's.db'}")
    migrate(engine)
    return UsageLedger(engine)


def tavily(usage: UsageLedger, post: FakePost, per_day: int = 20) -> TavilySearch:
    return TavilySearch(KEY, "city-hall", per_day, usage, now=lambda: NOW, post=post)


RESULT = {
    "title": "Council delays transit vote &amp; more",
    "url": "https://news.example.com/transit",
    "content": "The council moved its transit budget vote to March 12.",
    "published_date": "Mon, 24 Nov 2026 15:00:00 GMT",
}


def test_a_search_returns_recent_news_results(usage: UsageLedger) -> None:
    post = FakePost([(200, {"results": [RESULT, {**RESULT, "url": "ftp://bad", "title": "x"}]})])
    [result] = tavily(usage, post).search("transit budget", days=1)
    assert result.url == "https://news.example.com/transit"
    assert result.title == "Council delays transit vote & more"
    assert result.published_at == datetime(2026, 11, 24, 15, 0, tzinfo=UTC)
    url, body, headers = post.calls[0]
    assert url == "https://api.tavily.com/search"
    assert body["query"] == "transit budget" and body["topic"] == "news" and body["days"] == 1
    assert "api_key" not in body and headers["Authorization"] == f"Bearer {KEY}"
    assert usage.today("city-hall", "searches", NOW) == 1


def test_the_budget_is_checked_before_every_search(usage: UsageLedger) -> None:
    usage.add("city-hall", "searches", 20, NOW)
    post = FakePost([])
    with pytest.raises(SearchBudgetExceeded, match="20 of 20"):
        tavily(usage, post).search("transit budget", days=1)
    assert post.calls == []


def test_errors_never_show_the_key(usage: UsageLedger) -> None:
    post = FakePost([(401, {"detail": {"error": f"bad key {KEY}"}})])
    with pytest.raises(SearchError) as caught:
        tavily(usage, post).search("transit budget", days=1)
    assert KEY not in str(caught.value) and "401" in str(caught.value)
    assert usage.today("city-hall", "searches", NOW) == 1  # a failed call can still be billed


def test_undated_or_odd_results_are_handled(usage: UsageLedger) -> None:
    odd = [{**RESULT, "published_date": "yesterday"}, {"url": "https://a.example/b"}, "junk"]
    results = tavily(usage, FakePost([(200, {"results": odd})])).search("q", days=1)
    assert [r.published_at for r in results] == [None, None]


def test_the_key_is_not_sent_on_redirects(monkeypatch: pytest.MonkeyPatch) -> None:
    import io
    import urllib.request

    from newsroom_agents import web_search

    seen: list[urllib.request.Request] = []

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> Any:
        seen.append(request)
        return io.BytesIO(json.dumps({"results": []}).encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    web_search._http_post("https://api.tavily.com/search", {"query": "q"},
                          {"Authorization": f"Bearer {KEY}"})  # fmt: skip
    [request] = seen
    assert "Authorization" not in request.headers
    assert request.unredirected_hdrs["Authorization"] == f"Bearer {KEY}"


def test_a_key_with_a_stray_newline_is_cleaned(usage: UsageLedger) -> None:
    post = FakePost([(200, {"results": []})])
    TavilySearch(KEY + "\r\n", "city-hall", 20, usage, now=lambda: NOW, post=post).search("q", 1)
    assert post.calls[0][2]["Authorization"] == f"Bearer {KEY}"
    with pytest.raises(SearchError, match="control characters"):
        TavilySearch("tvly-a\nb", "city-hall", 20, usage, now=lambda: NOW, post=post)


def test_transport_errors_say_nothing_of_the_key(usage: UsageLedger) -> None:
    def broken(url: str, body: dict[str, Any], headers: dict[str, str]) -> Any:
        raise ValueError(f"Invalid header value {headers['Authorization']!r}")

    with pytest.raises(SearchError) as caught:
        TavilySearch(KEY, "city-hall", 20, usage, now=lambda: NOW, post=broken).search("q", 1)
    assert "tvly" not in str(caught.value) and "ValueError" in str(caught.value)


def test_replies_are_capped_and_hostless_results_dropped(usage: UsageLedger) -> None:
    many = [{**RESULT, "url": f"https://n.example/{i}", "content": "x" * 50_000} for i in range(50)]
    many.append({**RESULT, "url": "https:///nohost"})
    results = tavily(usage, FakePost([(200, {"results": many})])).search("q", days=1)
    assert len(results) == 10 and all(len(r.content) <= 8_000 for r in results)
