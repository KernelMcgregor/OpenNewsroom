"""The scout: watchlist posts and RSS entries become evidence and candidate events."""

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine

from newsroom_agents.scout import FixtureXSource, Scout, XPost, _connected
from newsroom_memory.db import create_engine, migrate
from newsroom_memory.entities import EntityIndex
from newsroom_memory.evidence import EvidenceItem, EvidenceStore, Trust
from newsroom_memory.inbox import Inbox
from newsroom_schema.entities import Entity
from newsroom_schema.sources import Sources

SINCE = datetime(2026, 11, 24, 0, 0, tzinfo=UTC)
NOW = datetime(2026, 11, 24, 18, 0, tzinfo=UTC)
INDEX = EntityIndex(
    [
        Entity(id="person/ana-ruiz", name="Ana Ruiz", aliases=["Director Ruiz"]),
        Entity(id="org/parks-board", name="Parks Board"),
    ]
)
SOURCES = Sources.model_validate(
    {
        "x_watchlist": [
            {"handle": "@ParksBoard", "trust": "high"},
            {"handle": "@ParksReporter", "trust": "medium"},
        ],
        "rss": [{"url": "https://example.com/parks.rss", "trust": "medium"}],
    }
)


def post(n: int, handle: str, text: str, hour: int) -> XPost:
    return XPost(str(n), handle, text, datetime(2026, 11, 24, hour, tzinfo=UTC))


class FakeX:
    def __init__(self, posts: list[XPost]) -> None:
        self.posts_ = posts
        self.asked: list[str] = []

    def posts(self, handles: list[str], since: datetime) -> list[XPost]:
        self.asked = handles
        return [p for p in self.posts_ if p.handle in handles and p.created_at >= since]


class FakeFeeds:
    def __init__(self, feeds: dict[str, bytes | Exception]) -> None:
        self.feeds = feeds

    def fetch(self, url: str) -> bytes:
        result = self.feeds[url]
        if isinstance(result, Exception):
            raise result
        return result


RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Parks Daily</title>
<item><title>Parks Board delays pool vote</title><link>https://example.com/pool</link>
<description>&lt;p&gt;The &lt;b&gt;Parks Board&lt;/b&gt; put off its vote.&lt;/p&gt;</description>
<pubDate>Mon, 24 Nov 2026 10:00:00 GMT</pubDate></item>
<item><title>Old news about the Parks Board</title><link>https://example.com/old</link>
<pubDate>Mon, 03 Nov 2026 10:00:00 GMT</pubDate></item>
</channel></rss>"""


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    eng = create_engine(f"sqlite:///{tmp_path / 'scout.db'}")
    migrate(eng)
    yield eng
    eng.dispose()


def scout(engine: Engine, x: FakeX | None = None, feeds: FakeFeeds | None = None) -> Scout:
    return Scout(SOURCES, INDEX, EvidenceStore(engine, beat="city-hall"), x=x, feeds=feeds)


def test_posts_become_evidence_with_watchlist_trust(engine: Engine) -> None:
    x = FakeX([post(1, "@ParksBoard", "The Parks Board meets Tuesday.", 9)])
    result = scout(engine, x=x).sweep(SINCE, NOW)
    assert x.asked == ["@ParksBoard", "@ParksReporter"]
    [candidate] = result.candidates
    stored = EvidenceStore(engine, beat="city-hall").get(candidate.evidence_ids[0])
    assert stored is not None
    assert stored.item.url == "https://x.com/ParksBoard/status/1"
    assert (stored.item.kind, stored.item.trust, stored.item.source) == (
        "x_post",
        "high",
        "@ParksBoard",
    )


def test_items_sharing_an_entity_form_one_candidate(engine: Engine) -> None:
    x = FakeX(
        [
            post(2, "@ParksReporter", "Director Ruiz says the pool vote is off.", 11),
            post(1, "@ParksBoard", "Ana Ruiz will brief the Parks Board.", 9),
            post(3, "@ParksReporter", "The Parks Board meets Tuesday.", 12),
        ]
    )
    [candidate] = scout(engine, x=x).sweep(SINCE, NOW).candidates
    assert candidate.entities == ("org/parks-board", "person/ana-ruiz")
    assert len(candidate.evidence_ids) == 3
    assert (candidate.first_seen.hour, candidate.last_seen.hour) == (9, 12)
    assert candidate.max_trust == "high"


def test_items_sharing_no_entity_stay_apart(engine: Engine) -> None:
    x = FakeX(
        [
            post(1, "@ParksBoard", "The Parks Board meets Tuesday.", 9),
            post(2, "@ParksReporter", "Ana Ruiz toured the new pool.", 12),
        ]
    )
    result = scout(engine, x=x).sweep(SINCE, NOW)
    assert [c.entities for c in result.candidates] == [("org/parks-board",), ("person/ana-ruiz",)]


def test_items_naming_no_entity_are_skipped(engine: Engine) -> None:
    x = FakeX([post(1, "@ParksBoard", "Road closures this weekend.", 9)])
    assert scout(engine, x=x).sweep(SINCE, NOW).candidates == []


def test_rss_entries_become_articles(engine: Engine) -> None:
    feeds = FakeFeeds({"https://example.com/parks.rss": RSS})
    [candidate] = scout(engine, feeds=feeds).sweep(SINCE, NOW).candidates
    stored = EvidenceStore(engine, beat="city-hall").get(candidate.evidence_ids[0])
    assert stored is not None
    item = stored.item
    assert (item.url, item.kind, item.trust, item.source) == (
        "https://example.com/pool",
        "article",
        "medium",
        "Parks Daily",
    )
    assert item.title == "Parks Board delays pool vote"
    assert item.text == "Parks Board delays pool vote\n\nThe Parks Board put off its vote."


def test_a_failing_feed_is_reported_and_the_sweep_goes_on(engine: Engine) -> None:
    x = FakeX([post(1, "@ParksBoard", "The Parks Board meets Tuesday.", 9)])
    feeds = FakeFeeds({"https://example.com/parks.rss": OSError("connection refused")})
    result = scout(engine, x=x, feeds=feeds).sweep(SINCE, NOW)
    assert len(result.candidates) == 1
    assert result.errors == ["https://example.com/parks.rss: connection refused"]


def test_fixture_x_source(tmp_path: Path) -> None:
    path = tmp_path / "x_posts.json"
    path.write_text(
        json.dumps(
            [
                {
                    "id": "1",
                    "handle": "@ParksBoard",
                    "text": "Hi",
                    "created_at": "2026-11-24T09:00:00Z",
                },
                {
                    "id": "2",
                    "handle": "@Someone",
                    "text": "Not watched",
                    "created_at": "2026-11-24T09:00:00Z",
                },
            ]
        )
    )
    posts = FixtureXSource(path).posts(["@ParksBoard"], SINCE)
    assert [(p.id, p.handle) for p in posts] == [("1", "@ParksBoard")]


def test_bad_fixture_is_a_clear_error(tmp_path: Path) -> None:
    path = tmp_path / "x_posts.json"
    path.write_text('[{"id": "1", "handle": "nope", "text": "", "created_at": "soon"}]')
    with pytest.raises(ValueError, match=r"x_posts\.json"):
        FixtureXSource(path)


BAD_LINKS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Parks Daily</title>
<item><title>Parks Board news</title><link>javascript:alert(1)</link>
<pubDate>Mon, 24 Nov 2026 10:00:00 GMT</pubDate></item>
<item><title>Parks Board undated</title><link>https://example.com/undated</link></item>
<item><title>Parks Board from the future</title><link>https://example.com/future</link>
<pubDate>Mon, 24 Nov 2036 10:00:00 GMT</pubDate></item>
</channel></rss>"""


def test_feed_links_must_be_http_and_times_are_sane(engine: Engine) -> None:
    feeds = FakeFeeds({"https://example.com/parks.rss": BAD_LINKS})
    [candidate] = scout(engine, feeds=feeds).sweep(SINCE, NOW).candidates
    hall = EvidenceStore(engine, beat="city-hall")
    urls = [hall.get(ev).item.url for ev in candidate.evidence_ids]  # type: ignore[union-attr]
    assert urls == ["https://example.com/undated", "https://example.com/future"]
    assert candidate.first_seen == candidate.last_seen == NOW  # undated and future: seen now


def test_a_watched_entitys_own_post_is_about_them(engine: Engine) -> None:
    index = EntityIndex([Entity(id="person/ana-ruiz", name="Ana Ruiz", x_handles=["@ParksBoard"])])
    x = FakeX([post(1, "@ParksBoard", "Big news on Tuesday.", 9)])
    sweep = Scout(SOURCES, index, EvidenceStore(engine, beat="city-hall"), x=x).sweep(SINCE, NOW)
    assert [c.entities for c in sweep.candidates] == [("person/ana-ruiz",)]


def test_handles_match_regardless_of_case(engine: Engine) -> None:
    x = FakeX([post(1, "@parksboard", "The Parks Board meets Tuesday.", 9)])
    x.posts = lambda handles, since: x.posts_  # type: ignore[method-assign]
    assert len(scout(engine, x=x).sweep(SINCE, NOW).candidates) == 1


def test_one_common_entity_joins_items_into_one_candidate(engine: Engine) -> None:
    # Recorded behaviour: grouping is by shared entity, so a hub entity joins otherwise
    # separate items. The desk editor splits such candidates (slice 4, part C).
    x = FakeX(
        [
            post(1, "@ParksBoard", "The Parks Board meets Tuesday.", 9),
            post(2, "@ParksBoard", "The Parks Board hired Ana Ruiz.", 10),
        ]
    )
    assert len(scout(engine, x=x).sweep(SINCE, NOW).candidates) == 1


def test_http_fetcher_refuses_other_schemes() -> None:
    from newsroom_agents.scout import HttpFeedFetcher

    with pytest.raises(ValueError, match="http"):
        HttpFeedFetcher().fetch("file:///etc/passwd")


def test_http_fetcher_caps_size(monkeypatch: pytest.MonkeyPatch) -> None:
    import io

    from newsroom_agents import scout as scout_module

    class Response(io.BytesIO):
        def __enter__(self) -> "Response":
            return self

        def __exit__(self, *args: object) -> None:
            self.close()

    big = Response(b"x" * (scout_module.MAX_FEED_BYTES + 10))
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: big)
    with pytest.raises(ValueError, match="larger than"):
        scout_module.HttpFeedFetcher().fetch("https://example.com/feed")


def test_fixture_handles_match_regardless_of_case(tmp_path: Path) -> None:
    path = tmp_path / "x_posts.json"
    path.write_text(
        json.dumps(
            [
                {
                    "id": "1",
                    "handle": "@parksboard",
                    "text": "Hi",
                    "created_at": "2026-11-24T09:00:00Z",
                },
            ]
        )
    )
    assert len(FixtureXSource(path).posts(["@ParksBoard"], SINCE)) == 1


SCRIPTED = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Parks Daily</title>
<item><title>Parks Board vote</title><link>https://example.com/s</link>
<description>&lt;style&gt;p{color:red}&lt;/style&gt;&lt;p&gt;The Parks Board voted.&lt;/p&gt;
&lt;script&gt;steal()&lt;/script&gt;</description>
<pubDate>Mon, 24 Nov 2026 10:00:00 GMT</pubDate></item></channel></rss>"""


def test_script_and_style_text_is_dropped(engine: Engine) -> None:
    feeds = FakeFeeds({"https://example.com/parks.rss": SCRIPTED})
    [candidate] = scout(engine, feeds=feeds).sweep(SINCE, NOW).candidates
    stored = EvidenceStore(engine, beat="city-hall").get(candidate.evidence_ids[0])
    assert stored is not None
    assert stored.item.text == "Parks Board vote\n\nThe Parks Board voted."


def test_plain_drops_script_and_style_on_its_own() -> None:
    from newsroom_agents.scout import _plain

    html = "<style>p{}</style><p>Kept <b>text</b></p><script>steal()</script><SCRIPT>x</SCRIPT>"
    assert _plain(html) == "Kept text"


def test_unclosed_script_drops_the_rest() -> None:
    from newsroom_agents.scout import _plain

    assert _plain("Kept <script>never closed, so this and <p>all that follows</p> go") == "Kept"


class FakeSearch:
    def __init__(self, results: dict[str, list[Any]], fail: bool = False) -> None:
        self.results, self.fail = results, fail
        self.asked: list[str] = []

    def search(self, query: str, days: int, domains: list[str] | None = None) -> list[Any]:
        self.asked.append(query)
        if self.fail:
            raise RuntimeError("search provider down")
        return self.results.get(query, [])


def test_search_hits_are_stored_as_leads(engine: Engine) -> None:
    from newsroom_agents.web_search import SearchResult

    hit = SearchResult("https://www.news.example.org/pool", "Parks Board delays <b>pool</b>",
                       "The Parks Board put off its pool vote.", NOW)  # fmt: skip
    other = SearchResult("https://news.example.org/cats", "Cat show", "Cats.", NOW)
    seeded = SOURCES.model_copy(update={"search_seeds": ["pool vote", "parks"]})
    search = FakeSearch({"pool vote": [hit, other]})
    result = Scout(seeded, INDEX, EvidenceStore(engine, beat="city-hall"), search=search).sweep(
        SINCE, NOW
    )
    assert search.asked == ["pool vote", "parks"]
    [candidate] = result.candidates  # the cat show names no entity
    stored = EvidenceStore(engine, beat="city-hall").get(candidate.evidence_ids[0])
    assert stored is not None
    assert (stored.item.kind, stored.item.trust, stored.item.source) == (
        "search_result", "low", "news.example.org")  # fmt: skip
    assert stored.item.text == "Parks Board delays pool\n\nThe Parks Board put off its pool vote."


def test_a_failing_search_is_reported_and_does_not_spoil_the_x_read(engine: Engine) -> None:
    seeded = SOURCES.model_copy(update={"search_seeds": ["pool vote"]})
    x = FakeX([post(1, "@ParksBoard", "The Parks Board meets Tuesday.", 9)])
    result = Scout(seeded, INDEX, EvidenceStore(engine, beat="city-hall"), x=x,
                   search=FakeSearch({}, fail=True)).sweep(SINCE, NOW)  # fmt: skip
    assert result.x_complete and any("search" in e for e in result.errors)
    assert len(result.candidates) == 1


def test_a_spent_search_budget_stops_the_seeds_and_old_or_claimed_hits_are_dropped(
    engine: Engine,
) -> None:
    from datetime import timedelta

    from newsroom_agents.web_search import SearchBudgetExceeded, SearchResult

    class Budgeted(FakeSearch):
        def search(self, query: str, days: int, domains: list[str] | None = None) -> list[Any]:
            self.asked.append(query)
            if query == "flaky":
                raise RuntimeError("timeout")
            if query == "spent":
                raise SearchBudgetExceeded("daily search budget reached (20 of 20)")
            return self.results.get(query, [])

    def hit(url: str, when: datetime | None) -> SearchResult:
        return SearchResult(url, "Parks Board news", "The Parks Board met.", when)

    seeded = SOURCES.model_copy(update={"search_seeds": ["flaky", "pool", "spent", "never"]})
    search = Budgeted({"pool": [
        hit("https://www.news.example/a", NOW),
        hit("https://news.example/old", SINCE - timedelta(days=2)),  # older than the window
        hit("https://x.com/ParksBoard/status/9", NOW),  # X posts come from the X source
        hit("https://example.com/parks-item", NOW),  # a configured feed's own site
        hit("https://blog.example.com/parks", NOW),  # ... or another part of it
        hit("https://news.example/undated", None),  # undated: can't tell if it's news
    ]})  # fmt: skip
    result = Scout(seeded, INDEX, EvidenceStore(engine, beat="city-hall"), search=search).sweep(
        SINCE, NOW
    )
    assert search.asked == ["flaky", "pool", "spent"]
    [candidate] = result.candidates
    [stored] = [EvidenceStore(engine, beat="city-hall").get(e) for e in candidate.evidence_ids]
    assert stored is not None and stored.item.source == "news.example"


class FakeArticles:
    def __init__(self, pages: dict[str, str | Exception]) -> None:
        self.pages = pages
        self.read_: list[tuple[str, str]] = []

    def read(self, url: str, feed_url: str) -> str:
        self.read_.append((url, feed_url))
        page = self.pages.get(url, 'The Parks Board voted 4-3 to delay. "Not yet," Ana Ruiz said.')
        if isinstance(page, Exception):
            raise page
        return page


FEED = "https://example.com/parks.rss"


def with_articles(
    engine: Engine, articles: FakeArticles, sources: Sources = SOURCES, rss: bytes = RSS
) -> Scout:
    hall = EvidenceStore(engine, beat="city-hall")
    return Scout(sources, INDEX, hall, feeds=FakeFeeds({FEED: rss}), articles=articles)


def test_a_new_item_on_the_beat_is_stored_with_its_full_article(engine: Engine) -> None:
    articles = FakeArticles({})
    [candidate] = with_articles(engine, articles).sweep(SINCE, NOW).candidates
    item = EvidenceStore(engine, beat="city-hall").get(candidate.evidence_ids[0]).item  # type: ignore[union-attr]
    assert item.text == ('Parks Board delays pool vote\n\nThe Parks Board voted 4-3 to delay. '
                         '"Not yet," Ana Ruiz said.')  # fmt: skip
    assert item.kind == "article" and item.trust == "medium"
    assert articles.read_ == [("https://example.com/pool", FEED)]  # the old item isn't read


def test_an_article_that_cant_be_read_keeps_the_teaser(engine: Engine) -> None:
    articles = FakeArticles({"https://example.com/pool": RuntimeError("returned 403")})
    result = with_articles(engine, articles).sweep(SINCE, NOW)
    item = EvidenceStore(engine, beat="city-hall").get(result.candidates[0].evidence_ids[0]).item  # type: ignore[union-attr]
    assert item.text == "Parks Board delays pool vote\n\nThe Parks Board put off its vote."
    assert result.errors == ["https://example.com/pool: article not read: returned 403"]


def test_a_page_about_something_else_keeps_the_teaser(engine: Engine) -> None:
    """A link whose page names nothing on the beat (a paywall, a swapped page) isn't trusted
    over the feed's own teaser."""
    articles = FakeArticles({"https://example.com/pool": "Subscribe to keep reading."})
    [candidate] = with_articles(engine, articles).sweep(SINCE, NOW).candidates
    item = EvidenceStore(engine, beat="city-hall").get(candidate.evidence_ids[0]).item  # type: ignore[union-attr]
    assert item.text.endswith("The Parks Board put off its vote.")


def test_a_paywall_showing_the_headline_keeps_the_teaser(engine: Engine) -> None:
    """A paywall page repeats the headline, which names the beat; the rest of it doesn't."""
    paywall = "Parks Board delays pool vote\n\nSubscribe to keep reading."
    articles = FakeArticles({"https://example.com/pool": paywall})
    [candidate] = with_articles(engine, articles).sweep(SINCE, NOW).candidates
    item = EvidenceStore(engine, beat="city-hall").get(candidate.evidence_ids[0]).item  # type: ignore[union-attr]
    assert item.text == "Parks Board delays pool vote\n\nThe Parks Board put off its vote."


def test_the_headline_isnt_stored_twice(engine: Engine) -> None:
    page = "Parks Board delays pool vote\n\nThe Parks Board voted 4-3 to delay."
    articles = FakeArticles({"https://example.com/pool": page})
    [candidate] = with_articles(engine, articles).sweep(SINCE, NOW).candidates
    item = EvidenceStore(engine, beat="city-hall").get(candidate.evidence_ids[0]).item  # type: ignore[union-attr]
    assert item.text == page


def test_items_off_the_beat_and_items_already_stored_are_not_fetched(engine: Engine) -> None:
    off_beat = RSS.replace(b"Parks Board delays", b"Library delays").replace(
        b"&lt;b&gt;Parks Board&lt;/b&gt;", b"library"
    )
    articles = FakeArticles({})
    with_articles(engine, articles, rss=off_beat).sweep(SINCE, NOW)
    assert articles.read_ == []
    with_articles(engine, articles).sweep(SINCE, NOW)
    with_articles(engine, articles).sweep(SINCE, NOW)  # stored now: never fetched again
    assert len(articles.read_) == 1


def test_a_feed_can_turn_full_text_off(engine: Engine) -> None:
    sources = Sources.model_validate(
        {"rss": [{"url": FEED, "trust": "medium", "full_text": False}]}
    )
    articles = FakeArticles({})
    with_articles(engine, articles, sources=sources).sweep(SINCE, NOW)
    assert articles.read_ == []


def test_one_sweep_reads_at_most_so_many_articles(engine: Engine) -> None:
    from newsroom_agents.scout import MAX_ARTICLES_PER_SWEEP

    entries = "".join(
        f"<item><title>Parks Board item {n}</title><link>https://example.com/{n}</link>"
        "<pubDate>Mon, 24 Nov 2026 10:00:00 GMT</pubDate></item>"
        for n in range(MAX_ARTICLES_PER_SWEEP + 5)
    )
    rss = f'<rss version="2.0"><channel><title>P</title>{entries}</channel></rss>'
    articles = FakeArticles({})
    with_articles(engine, articles, rss=rss.encode()).sweep(SINCE, NOW)
    assert len(articles.read_) == MAX_ARTICLES_PER_SWEEP


def test_full_articles_are_grouped_by_who_they_are_about_not_every_name_in_them(
    engine: Engine,
) -> None:
    """A full article names many people in passing; grouping by every name would chain a
    whole beat into one candidate. Items group by the names in their headline and lede."""
    filler = "Background paragraph about the city's budget process and its history. " * 12
    pool = ("Parks Board delays pool vote\n\nThe Parks Board put off its pool vote on Monday.\n\n"
            f"{filler}\n\nDirector Ana Ruiz was not at the meeting.")  # fmt: skip
    ruiz = ("Director Ruiz to present parks plan\n\nAna Ruiz will present a parks plan in "
            f"March.\n\n{filler}\n\nThe Parks Board has not seen the plan.")  # fmt: skip
    store = EvidenceStore(engine, beat="city-hall")
    for url, text in (("https://example.com/pool", pool), ("https://example.com/plan", ruiz)):
        title = text.split("\n\n")[0]
        store.add(EvidenceItem(url, "article", "medium", text, "Parks Daily", title, NOW), NOW)
    inbox = Inbox(engine)
    inbox.add("parks", [store.by_url("https://example.com/pool") or "",
                        store.by_url("https://example.com/plan") or ""], NOW)  # fmt: skip
    candidates = Scout(SOURCES, INDEX, store, inbox=(inbox, "parks")).sweep(SINCE, NOW).candidates
    assert sorted(c.entities for c in candidates) == [("org/parks-board",), ("person/ana-ruiz",)]


def test_an_item_whose_lede_names_no_one_groups_by_everything_it_names(engine: Engine) -> None:
    text = "Weekend roundup\n\n" + "Nothing to see. " * 60 + "\n\nAna Ruiz spoke on Friday."
    store = EvidenceStore(engine, beat="city-hall")
    ev = store.add(EvidenceItem("https://example.com/r", "article", "medium", text, "Parks Daily",
                                "Weekend roundup", NOW), NOW)  # fmt: skip
    inbox = Inbox(engine)
    inbox.add("parks", [ev], NOW)
    [candidate] = Scout(SOURCES, INDEX, store, inbox=(inbox, "parks")).sweep(SINCE, NOW).candidates
    assert candidate.entities == ("person/ana-ruiz",)


def test_one_shared_name_doesnt_chain_items_about_different_things() -> None:
    def item(n: int, *entities: str) -> tuple[frozenset[str], datetime, str, Trust]:
        return (frozenset(entities), NOW, f"ev_{n}", "medium")

    found = [
        item(1, "person/a", "person/b"),  # A vs B
        item(2, "person/b", "person/c"),  # B vs C: shares only B with the first
        item(3, "person/c", "person/d"),  # C vs D: would chain all three before
        item(4, "person/a", "person/b", "event/x"),  # A vs B at event X: same story as 1
        item(5, "person/d"),  # only about D: joins the C-vs-D story
    ]
    groups = sorted(sorted(i[2] for i in g) for g in _connected(found))
    assert groups == [["ev_1", "ev_4"], ["ev_2"], ["ev_3", "ev_5"]]


def test_an_item_with_no_subjects_links_to_nothing() -> None:
    medium: Trust = "medium"
    found = [(frozenset({"person/a", "person/b"}), NOW, "ev_1", medium),
             (frozenset({"person/c", "person/d"}), NOW, "ev_2", medium),
             (frozenset[str](), NOW, "ev_3", medium)]  # fmt: skip
    assert len(_connected(found)) == 3


def test_a_candidate_names_everyone_its_items_name(engine: Engine) -> None:
    text = "Parks Board delays pool vote\n\n" + "Background. " * 40 + "\n\nAna Ruiz was absent."
    store = EvidenceStore(engine, beat="city-hall")
    ev = store.add(EvidenceItem("https://example.com/p", "article", "medium", text, "Daily",
                                "Parks Board delays pool vote", NOW), NOW)  # fmt: skip
    inbox = Inbox(engine)
    inbox.add("parks", [ev], NOW)
    [candidate] = Scout(SOURCES, INDEX, store, inbox=(inbox, "parks")).sweep(SINCE, NOW).candidates
    assert candidate.entities == ("org/parks-board",)
    assert candidate.named == ("org/parks-board", "person/ana-ruiz")
