"""Corroboration (ADR 0030): a story with one outlet looks for the same news at the beat's other
known outlets before it's written."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from newsroom_agents.corroborate import Corroborator
from newsroom_agents.web_search import SearchBudgetExceeded, SearchResult
from newsroom_memory.db import create_engine, migrate
from newsroom_memory.entities import EntityIndex
from newsroom_memory.evidence import EvidenceItem, EvidenceStore, StoredEvidence, evidence_id
from newsroom_schema.entities import Entity
from newsroom_schema.sources import Sources

NOW = datetime(2026, 11, 27, 12, tzinfo=UTC)
INDEX = EntityIndex([Entity(id="person/ana-ruiz", name="Ana Ruiz", aliases=["Director Ruiz"]),
                     Entity(id="org/parks-board", name="Parks Board")])  # fmt: skip
SOURCES = Sources.model_validate({"rss": [
    {"url": "https://www.ledger.example/rss", "trust": "medium"},
    {"url": "https://feeds.herald.example/news.xml", "trust": "high"},
    {"url": "https://gossip.example/feed", "trust": "low"},
    {"url": "https://www.paywalled.example/rss", "trust": "medium", "full_text": False},
]})  # fmt: skip
STORY = "Ana Ruiz will resign as parks director at the end of the year."


class FakeSearch:
    def __init__(self, hits: list[str] | Exception) -> None:
        self.hits, self.asked = hits, []  # type: ignore[var-annotated]

    def search(self, query: str, days: int, domains: list[str] | None = None) -> list[Any]:
        self.asked.append((query, days, domains))
        if isinstance(self.hits, Exception):
            raise self.hits
        return [SearchResult(u, "Ruiz to resign", "snippet", NOW) for u in self.hits]


class FakeArticles:
    def __init__(self, pages: dict[str, str | Exception] | None = None) -> None:
        self.pages, self.read_ = pages or {}, []  # type: ignore[var-annotated]

    def read(self, url: str, feed_url: str) -> str:
        self.read_.append(url)
        page = self.pages.get(url, STORY)
        if isinstance(page, Exception):
            raise page
        return page


@pytest.fixture
def store(tmp_path: Path) -> EvidenceStore:
    engine = create_engine(f"sqlite:///{tmp_path / 'c.db'}")
    migrate(engine)
    return EvidenceStore(engine, beat="city-hall")


def _have(store: EvidenceStore) -> list[StoredEvidence]:
    ev = store.add(EvidenceItem("https://www.ledger.example/ruiz", "article", "medium", STORY,
                                "City Ledger", "Ruiz to resign", NOW), NOW)  # fmt: skip
    stored = store.get(ev)
    assert stored is not None
    return [stored]


def _run(store: EvidenceStore, search: Any, articles: Any, exclude: Any = frozenset()) -> Any:
    c = Corroborator(search, articles, SOURCES, INDEX, store)
    have = _have(store)
    return c.find("Parks Director Ana Ruiz is resigning", ("person/ana-ruiz",), have, NOW,
                  exclude=exclude)  # fmt: skip


def test_the_same_news_at_another_known_outlet_becomes_a_source(store: EvidenceStore) -> None:
    search = FakeSearch(["https://www.herald.example/2026/ruiz-resigns"])
    found = _run(store, search, FakeArticles())
    [ev] = found.evidence_ids
    item = store.get(ev).item  # type: ignore[union-attr]
    assert (item.kind, item.trust, item.source) == ("article", "high", "herald.example")
    assert item.text == STORY  # the page's own words, never the search provider's title
    # One search, only at the beat's known outlets it doesn't already have (not low trust, not
    # full_text off), over the last few days.
    [(query, days, domains)] = search.asked
    assert query == "Parks Director Ana Ruiz is resigning" and days == 3
    assert domains == ["feeds.herald.example", "herald.example"]


@pytest.mark.parametrize("url", [
    "https://unknown.example/ruiz",  # not one of the beat's outlets: never fetched
    "https://www.ledger.example/other-ruiz-story",  # the outlet the story already has
    "https://gossip.example/ruiz",  # a low-trust outlet never counts as a source
])  # fmt: skip
def test_only_other_known_outlets_are_read(store: EvidenceStore, url: str) -> None:
    articles = FakeArticles()
    assert _run(store, FakeSearch([url]), articles).evidence_ids == ()
    assert articles.read_ == []


def test_a_page_that_doesnt_name_the_storys_subject_is_not_a_source(store: EvidenceStore) -> None:
    url = "https://www.herald.example/parks"
    articles = FakeArticles({url: "The Parks Board met on Tuesday about the pool."})
    found = _run(store, FakeSearch([url]), articles)
    assert found.evidence_ids == () and store.by_url(url) is None


def test_failures_are_notes_and_the_story_goes_on(store: EvidenceStore) -> None:
    url = "https://www.herald.example/ruiz"
    found = _run(store, FakeSearch([url]), FakeArticles({url: RuntimeError("returned 403")}))
    assert found.evidence_ids == () and "returned 403" in found.notes[0]
    spent = _run(store, FakeSearch(SearchBudgetExceeded("daily search budget reached")),
                 FakeArticles())  # fmt: skip
    assert spent.evidence_ids == () and "budget" in spent.notes[0]


def test_at_most_two_articles_are_added(store: EvidenceStore) -> None:
    more = Sources.model_validate({"rss": [{"url": f"https://www.o{n}.example/rss",
                                            "trust": "medium"} for n in range(5)]})  # fmt: skip
    hits = [f"https://www.o{n}.example/ruiz" for n in range(5)]
    c = Corroborator(FakeSearch(hits), FakeArticles(), more, INDEX, store)
    found = c.find("Ana Ruiz is resigning", ("person/ana-ruiz",), _have(store), NOW)
    assert len(found.evidence_ids) == 2


def test_a_url_already_stored_as_a_search_lead_is_not_promoted(store: EvidenceStore) -> None:
    """Kind and trust never change once stored (ADR 0015): a lead stays a lead."""
    url = "https://www.herald.example/ruiz"
    store.add(EvidenceItem(url, "search_result", "low", "Ruiz to resign", "herald.example",
                           None, NOW), NOW)  # fmt: skip
    articles = FakeArticles()
    assert _run(store, FakeSearch([url]), articles).evidence_ids == ()
    assert articles.read_ == []


def test_nothing_to_search_when_the_beat_has_no_other_outlets(store: EvidenceStore) -> None:
    only = Sources.model_validate({"rss": [{"url": "https://www.ledger.example/rss",
                                            "trust": "medium"}]})  # fmt: skip
    search = FakeSearch([])
    c = Corroborator(search, FakeArticles(), only, INDEX, store)
    assert (
        c.find("Ana Ruiz is resigning", ("person/ana-ruiz",), _have(store), NOW).evidence_ids == ()
    )
    assert search.asked == []  # no search spent


def test_an_article_the_outlets_feed_already_brought_in_is_reused(store: EvidenceStore) -> None:
    url = "https://www.herald.example/ruiz"
    ev = store.add(EvidenceItem(url, "article", "high", STORY, "Metro Herald", "Ruiz", NOW), NOW)
    articles = FakeArticles()
    assert _run(store, FakeSearch([url]), articles).evidence_ids == (ev,)
    assert articles.read_ == []  # never refetched


def test_an_outlet_the_feeds_already_brought_in_is_found_without_searching(
    store: EvidenceStore,
) -> None:
    """The cheapest second source: another known outlet's recent article, already stored,
    whose opening names who the story is about. No search is spent."""
    other = store.add(EvidenceItem("https://www.herald.example/ruiz-leaving", "article", "high",
                                   f"Ruiz leaving parks job\n\n{STORY}", "Metro Herald",
                                   "Ruiz leaving parks job", NOW), NOW)  # fmt: skip
    passing = store.add(EvidenceItem("https://www.herald.example/budget", "article", "high",
                                     "Budget talks resume\n\n" + "Filler. " * 60 + "Ana Ruiz too.",
                                     "Metro Herald", "Budget talks resume", NOW), NOW)  # fmt: skip
    search = FakeSearch([])
    c = Corroborator(search, FakeArticles(), SOURCES, INDEX, store)
    found = c.find("Parks Director Ana Ruiz is resigning", ("person/ana-ruiz",), _have(store), NOW)
    assert found.evidence_ids == (other,) and passing not in found.evidence_ids
    assert search.asked == []


def test_without_web_search_only_stored_articles_are_checked(store: EvidenceStore) -> None:
    c = Corroborator(None, None, SOURCES, INDEX, store)
    found = c.find("Ana Ruiz is resigning", ("person/ana-ruiz",), _have(store), NOW)
    assert found.evidence_ids == ()


@pytest.mark.parametrize("url", [
    "https://stranger.substack.example/p/ruiz",  # shared hosting: not the outlet's own host
    "https://www.herald.example:6379/ruiz",  # a port the reader refuses for a feed's site
])  # fmt: skip
def test_search_hits_must_be_on_the_outlets_own_hosts(store: EvidenceStore, url: str) -> None:
    sources = Sources.model_validate({"rss": [
        {"url": "https://www.ledger.example/rss", "trust": "medium"},
        {"url": "https://feeds.herald.example/news.xml", "trust": "high"},
        {"url": "https://expert.substack.example/feed", "trust": "medium"},
    ]})  # fmt: skip
    from newsroom_agents.articles import ArticleError, same_site

    class Reader(FakeArticles):
        def read(self, url: str, feed_url: str) -> str:
            if not same_site(url, feed_url):
                raise ArticleError("the link is not on the feed's own site")
            return super().read(url, feed_url)

    c = Corroborator(FakeSearch([url]), Reader(), sources, INDEX, store)
    found = c.find("Ana Ruiz is resigning", ("person/ana-ruiz",), _have(store), NOW)
    assert found.evidence_ids == () and store.by_url(url.split(":6379")[0]) is None


def test_an_article_our_stories_already_cite_cant_corroborate(store: EvidenceStore) -> None:
    cited = store.add(EvidenceItem("https://www.herald.example/ruiz", "article", "high",
                                   f"Ruiz leaving\n\n{STORY}", "Herald", "Ruiz leaving", NOW),
                      NOW)  # fmt: skip
    assert (
        _run(store, FakeSearch([]), FakeArticles(), exclude=frozenset({cited})).evidence_ids == ()
    )


def test_an_old_article_first_read_recently_isnt_recent(store: EvidenceStore) -> None:
    from datetime import timedelta

    store.add(EvidenceItem("https://www.herald.example/old", "article", "high",
                           f"Ruiz leaving\n\n{STORY}", "Herald", "Ruiz leaving",
                           NOW - timedelta(days=30)), NOW)  # fmt: skip
    assert _run(store, FakeSearch([]), FakeArticles()).evidence_ids == ()


def test_a_low_trust_tenant_on_the_same_shared_host_is_never_read(store: EvidenceStore) -> None:
    """Adversarial: two feeds on one shared host, one medium and one low. Pages the low feed
    brought in must not teach corroboration to read its host as the medium outlet's."""
    sources = Sources.model_validate({"rss": [
        {"url": "https://expert.substack.example/feed", "trust": "medium"},
        {"url": "https://gossip.substack.example/feed", "trust": "low"},
    ]})  # fmt: skip
    store.add(EvidenceItem("https://gossip.substack.example/p/old", "article", "low", "Old",
                           "Gossip", "Old", NOW), NOW)  # fmt: skip
    url = "https://gossip.substack.example/p/ruiz"
    search = FakeSearch([url])
    c = Corroborator(search, FakeArticles(), sources, INDEX, store)
    found = c.find("Ana Ruiz is resigning", ("person/ana-ruiz",), _have(store), NOW)
    assert found.evidence_ids == () and store.by_url(url) is None
    assert search.asked[0][2] == ["expert.substack.example"]


# --- research depth (ADR 0060) ---


class QueriedSearch:
    """Hits only for the queries given, so a test sees which searches ran and in what order."""

    def __init__(self, by_query: dict[str, list[str]], fail_after: int | None = None) -> None:
        self.by_query, self.asked, self.fail_after = by_query, [], fail_after  # type: ignore[var-annotated]

    def search(self, query: str, days: int, domains: list[str] | None = None) -> list[Any]:
        if self.fail_after is not None and len(self.asked) >= self.fail_after:
            raise SearchBudgetExceeded("daily search budget reached")
        self.asked.append(query)
        return [SearchResult(u, "Ruiz", "snippet", NOW) for u in self.by_query.get(query, [])]


def test_deep_runs_each_perspective_search_after_the_angle_until_enough(
    store: EvidenceStore,
) -> None:
    search = QueriedSearch({"parks board response": ["https://www.herald.example/ruiz"]})
    c = Corroborator(search, FakeArticles(), SOURCES, INDEX, store)
    more = ("parks board  response", "x" * 400, "never reached")
    found = c.find("Ana Ruiz is resigning", ("person/ana-ruiz",), _have(store), NOW,
                   searches=lambda: more)  # fmt: skip
    assert len(found.evidence_ids) == 1
    # The angle first, then each perspective's search, whitespace tidied; the one outlet it
    # lacked is found, so no more searches are spent.
    assert search.asked == ["Ana Ruiz is resigning", "parks board response"]


def test_perspective_searches_are_capped(store: EvidenceStore) -> None:
    search = QueriedSearch({})
    c = Corroborator(search, FakeArticles(), SOURCES, INDEX, store)
    c.find("Ana Ruiz is resigning", ("person/ana-ruiz",), _have(store), NOW,
           searches=lambda: ("x" * 400,))  # fmt: skip
    assert search.asked == ["Ana Ruiz is resigning", "x" * 300]


def test_a_spent_budget_stops_the_perspective_searches(store: EvidenceStore) -> None:
    search = QueriedSearch({}, fail_after=1)
    c = Corroborator(search, FakeArticles(), SOURCES, INDEX, store)
    found = c.find("Ana Ruiz is resigning", ("person/ana-ruiz",), _have(store), NOW,
                   searches=lambda: ("one", "two", "three"))  # fmt: skip
    assert search.asked == ["Ana Ruiz is resigning"] and "budget" in found.notes[0]


def test_quick_never_searches(store: EvidenceStore) -> None:
    search = QueriedSearch({"Ana Ruiz is resigning": ["https://www.herald.example/ruiz"]})
    c = Corroborator(search, FakeArticles(), SOURCES, INDEX, store)
    found = c.find("Ana Ruiz is resigning", ("person/ana-ruiz",), _have(store), NOW,
                   searches=lambda: ("one",), search=False)  # fmt: skip
    assert search.asked == [] and found.evidence_ids == ()


def test_the_perspective_step_is_asked_only_when_a_search_will_run(store: EvidenceStore) -> None:
    """Stored articles that corroborate, or no search provider: no model call is spent."""
    asked: list[str] = []

    def perspectives() -> tuple[str, ...]:
        asked.append("asked")
        return ("one",)

    no_search = Corroborator(None, FakeArticles(), SOURCES, INDEX, store)
    no_search.find("Ana Ruiz is resigning", ("person/ana-ruiz",), _have(store), NOW,
                   searches=perspectives)  # fmt: skip
    assert asked == []
    search = QueriedSearch({})
    c = Corroborator(search, FakeArticles(), SOURCES, INDEX, store)
    found = c.find("Ana Ruiz is resigning", ("person/ana-ruiz",), _have(store), NOW,
                   searches=perspectives)  # fmt: skip
    assert asked == ["asked"] and found.searched == ("Ana Ruiz is resigning", "one")


def test_a_stored_article_corroborates_as_this_beat_rates_its_outlet(tmp_path: Path) -> None:
    """Issue #22 (ADR 0073), the reviewer's case: city-hall stored an article from an outlet it
    rates high; transit rates that outlet medium. Transit's corroboration reads it as medium,
    never as city-hall's high, so it can't pass a claim alone on another beat's say-so."""
    engine = create_engine(f"sqlite:///{tmp_path / 'c.db'}")
    migrate(engine)
    herald = EvidenceItem("https://feeds.herald.example/ruiz", "article", "high", STORY,
                          "Herald", "Ruiz to resign", NOW)  # fmt: skip
    ev = EvidenceStore(engine, beat="city-hall").add(herald, NOW)
    transit_sources = Sources.model_validate({"rss": [
        {"url": "https://www.ledger.example/rss", "trust": "medium"},
        {"url": "https://feeds.herald.example/news.xml", "trust": "medium"}]})  # fmt: skip
    transit = EvidenceStore(engine, beat="transit")
    assert transit.get(ev).item.trust == "low"  # type: ignore[union-attr]  # never rated: a lead
    c = Corroborator(FakeSearch([]), FakeArticles(), transit_sources, INDEX, transit)
    found = c.find("Parks Director Ana Ruiz is resigning", ("person/ana-ruiz",), _have(transit),
                   NOW)  # fmt: skip
    assert found.evidence_ids == (ev,)
    assert transit.get(ev).item.trust == "medium"  # type: ignore[union-attr]
    assert EvidenceStore(engine, beat="city-hall").get(ev).item.trust == "high"  # type: ignore[union-attr]


def test_a_beats_own_rating_of_a_stored_article_stands(tmp_path: Path) -> None:
    """ADR 0073, review findings: a low tenant the beat stored itself on a shared host is never
    promoted; an article the beat rated high is never lowered by a sibling feed; a page with no
    text yet is never touched."""
    engine = create_engine(f"sqlite:///{tmp_path / 'c.db'}")
    migrate(engine)
    store = EvidenceStore(engine, beat="transit")
    sources = Sources.model_validate({"rss": [
        {"url": "https://expert.substack.example/feed", "trust": "medium"},
        {"url": "https://gossip.substack.example/feed", "trust": "low"}]})  # fmt: skip
    gossip = store.add(EvidenceItem("https://gossip.substack.example/p/ruiz", "article", "low",
                                    STORY, "Gossip", None, NOW), NOW)  # fmt: skip
    c = Corroborator(FakeSearch([]), FakeArticles(), sources, INDEX, store)
    found = c.find("Ana Ruiz is resigning", ("person/ana-ruiz",), _have(store), NOW)
    assert gossip not in found.evidence_ids and store.get(gossip).item.trust == "low"  # type: ignore[union-attr]
    # Rated high by the beat itself: a sibling feed's medium never lowers it
    two = Sources.model_validate({"rss": [
        {"url": "https://www.bbc.example/sport/rss", "trust": "medium"},
        {"url": "https://feeds.bbc.example/news/rss", "trust": "high"}]})  # fmt: skip
    news = store.add(EvidenceItem("https://www.bbc.example/news/ruiz", "article", "high", STORY,
                                  "BBC", None, NOW), NOW)  # fmt: skip
    Corroborator(FakeSearch([]), FakeArticles(), two, INDEX, store).find(
        "Ana Ruiz is resigning", ("person/ana-ruiz",), _have(store), NOW)  # fmt: skip
    assert store.get(news).item.trust == "high"  # type: ignore[union-attr]


def test_a_placeholder_is_never_filled_by_corroboration(tmp_path: Path) -> None:
    from sqlalchemy import select

    from newsroom_memory.tables import evidence

    engine = create_engine(f"sqlite:///{tmp_path / 'c.db'}")
    migrate(engine)
    url = "https://feeds.herald.example/ruiz"
    with engine.begin() as conn:  # a row a story made before anything was fetched
        conn.execute(evidence.insert().values(id=evidence_id(url), url=url, kind="article",
                                              trust="high"))  # fmt: skip
    store = EvidenceStore(engine, beat="transit")
    c = Corroborator(FakeSearch([url]), FakeArticles(), SOURCES, INDEX, store)
    c.find("Parks Director Ana Ruiz is resigning", ("person/ana-ruiz",), _have(store), NOW)
    with engine.connect() as conn:
        assert conn.execute(select(evidence.c.raw_text).where(
            evidence.c.id == evidence_id(url))).scalar() is None  # fmt: skip


def test_corroboration_rates_by_what_the_beats_feeds_say_now(tmp_path: Path) -> None:
    """ADR 0073: a host the beat's feeds all rate the same takes that rating, so lowering an
    outlet in sources.yaml applies to articles stored before; a host feeds of different trust
    share keeps the beat's stored rating; a rating the beat gave on its own host stands when
    its feed still says so."""
    engine = create_engine(f"sqlite:///{tmp_path / 'c.db'}")
    migrate(engine)
    store = EvidenceStore(engine, beat="transit")
    herald = store.add(EvidenceItem("https://feeds.herald.example/ruiz", "article", "high", STORY,
                                    "Herald", None, NOW), NOW)  # fmt: skip
    lowered = Sources.model_validate({"rss": [
        {"url": "https://www.ledger.example/rss", "trust": "medium"},
        {"url": "https://feeds.herald.example/news.xml", "trust": "medium"}]})  # fmt: skip
    found = Corroborator(FakeSearch([]), FakeArticles(), lowered, INDEX, store).find(
        "Ana Ruiz is resigning", ("person/ana-ruiz",), _have(store), NOW)  # fmt: skip
    assert found.evidence_ids == (herald,)
    assert store.get(herald).item.trust == "medium"  # type: ignore[union-attr]  # lowered applies
    # Feeds of different trust on one host: the stored rating stands, even the beat's own low
    shared = Sources.model_validate({"rss": [
        {"url": "https://substack.example/expert/feed", "trust": "medium"},
        {"url": "https://substack.example/gossip/feed", "trust": "low"}]})  # fmt: skip
    gossip = store.add(EvidenceItem("https://substack.example/gossip/ruiz", "article", "low",
                                    STORY, "Gossip", None, NOW), NOW)  # fmt: skip
    found = Corroborator(FakeSearch([]), FakeArticles(), shared, INDEX, store).find(
        "Ana Ruiz is resigning", ("person/ana-ruiz",), _have(store), NOW)  # fmt: skip
    assert gossip not in found.evidence_ids
    assert store.get(gossip).item.trust == "low"  # type: ignore[union-attr]


def test_a_feed_removed_since_never_lends_its_old_rating(tmp_path: Path) -> None:
    """Re-review (ADR 0073): the owner replaced a high feed with a medium one on the same site;
    an article stored under the old feed's host corroborates at medium, never high."""
    engine = create_engine(f"sqlite:///{tmp_path / 'c.db'}")
    migrate(engine)
    store = EvidenceStore(engine, beat="transit")
    old = store.add(EvidenceItem("https://news.herald.example/ruiz", "article", "high", STORY,
                                 "Herald", None, NOW), NOW)  # fmt: skip
    now = Sources.model_validate({"rss": [
        {"url": "https://www.ledger.example/rss", "trust": "medium"},
        {"url": "https://herald.example/sport.rss", "trust": "medium"}]})  # fmt: skip
    found = Corroborator(FakeSearch([]), FakeArticles(), now, INDEX, store).find(
        "Ana Ruiz is resigning", ("person/ana-ruiz",), _have(store), NOW)  # fmt: skip
    assert found.evidence_ids == (old,)
    assert store.get(old).item.trust == "medium"  # type: ignore[union-attr]
