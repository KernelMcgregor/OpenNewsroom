"""The evidence store: every fetched post and page, stored once, cleaned, never rewritten."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine, select

from newsroom_memory.db import migrate
from newsroom_memory.evidence import MAX_TEXT_CHARS, EvidenceItem, EvidenceStore, evidence_id
from newsroom_memory.ledger import StoryLedger
from newsroom_memory.tables import beat_evidence
from newsroom_schema import Story

MakeStory = Callable[..., tuple[Story, str]]
NOW = datetime(2026, 11, 24, 14, 0, tzinfo=UTC)
POST = EvidenceItem(
    url="https://x.com/CityCouncil/status/1861000000000000000",
    kind="x_post",
    trust="high",
    text="The full council vote on the transit budget moves to March 12.",
    source="@CityCouncil",
    published_at=datetime(2026, 11, 24, 13, 30, tzinfo=UTC),
)


@pytest.fixture
def store(engine: Engine) -> Iterator[EvidenceStore]:
    migrate(engine)
    yield EvidenceStore(engine, beat="city-hall")


def test_ids_are_stable_and_schema_shaped() -> None:
    assert evidence_id(POST.url) == evidence_id(POST.url)
    assert evidence_id(POST.url).startswith("ev_")
    assert len(evidence_id(POST.url)) == 3 + 16


def test_add_and_get(store: EvidenceStore) -> None:
    ev = store.add(POST, fetched_at=NOW)
    stored = store.get(ev)
    assert stored is not None
    assert (stored.id, stored.item, stored.fetched_at) == (ev, POST, NOW)
    assert store.by_url(POST.url) == ev


def test_same_url_is_stored_once_and_never_rewritten(store: EvidenceStore) -> None:
    first = store.add(POST, fetched_at=NOW)
    edited = EvidenceItem(**{**POST.__dict__, "text": "Edited later."})
    assert store.add(edited, fetched_at=NOW) == first
    stored = store.get(first)
    assert stored is not None and stored.item.text == POST.text


def test_text_is_cleaned_and_capped(store: EvidenceStore) -> None:
    dirty = EvidenceItem(**{**POST.__dict__, "text": "a\x00b\x1bc\td\ne" + "x" * MAX_TEXT_CHARS})
    stored = store.get(store.add(dirty, fetched_at=NOW))
    assert stored is not None
    assert stored.item.text.startswith("abc\td\ne")
    assert len(stored.item.text) == MAX_TEXT_CHARS


def test_unknown_id(store: EvidenceStore) -> None:
    assert store.get("ev_0000000000000000") is None
    assert store.by_url("https://example.com/nothing") is None


def test_a_story_can_cite_stored_evidence(
    store: EvidenceStore, engine: Engine, make_story: MakeStory
) -> None:
    ev = store.add(POST, fetched_at=NOW)
    story, body = make_story(
        sources=[{"id": ev, "url": POST.url, "kind": "x_post", "trust": "high"}],
        claims=[{"text": "The vote moves to March 12", "verdict": "pass", "via": [ev]}],
    )
    StoryLedger(engine).save(story, body)


def test_fetch_fills_a_row_a_story_created_first(
    store: EvidenceStore, engine: Engine, make_story: MakeStory
) -> None:
    ev = evidence_id(POST.url)
    story, body = make_story(
        sources=[{"id": ev, "url": POST.url, "kind": "x_post", "trust": "high"}],
        claims=[{"text": "The vote moves to March 12", "verdict": "pass", "via": [ev]}],
    )
    StoryLedger(engine).save(story, body)  # creates an evidence row with no text yet
    stub = store.get(ev)
    assert stub is not None and stub.item.text == "" and stub.fetched_at is None
    assert store.add(POST, fetched_at=NOW) == ev
    filled = store.get(ev)
    assert filled is not None and (filled.item.text, filled.fetched_at) == (POST.text, NOW)


def test_source_is_cleaned_and_capped(store: EvidenceStore) -> None:
    item = EvidenceItem(**{**POST.__dict__, "source": "Feed\x00" + "x" * 500})
    stored = store.get(store.add(item, fetched_at=NOW))
    assert stored is not None and stored.item.source is not None
    assert stored.item.source.startswith("Feedx") and len(stored.item.source) == 200


def test_a_search_result_never_fills_a_placeholder(store: EvidenceStore) -> None:
    from sqlalchemy import insert

    from newsroom_memory.tables import evidence

    url = "https://news.example/story"
    with store._engine.begin() as conn:  # a story file listed it before anything fetched it
        conn.execute(insert(evidence).values(id=evidence_id(url), url=url, kind="article",
                                             trust="high"))  # fmt: skip
    hit = EvidenceItem(url, "search_result", "low", 'Ruiz said "we are giving up."')
    stored = store.get(store.add(hit, fetched_at=NOW))
    assert stored is not None and (stored.item.kind, stored.item.text) == ("article", "")
    real = EvidenceItem(url, "article", "high", "The article itself.")
    filled = store.get(store.add(real, fetched_at=NOW))
    assert filled is not None and filled.item.text == "The article itself."


def test_a_url_first_found_by_search_stays_a_lead(store: EvidenceStore) -> None:
    url = "https://www.example.com/story"
    store.add(EvidenceItem(url, "search_result", "low", "Snippet."), fetched_at=NOW)
    store.add(EvidenceItem(url, "article", "medium", "The article itself."), fetched_at=NOW)
    stored = store.get(evidence_id(url))
    assert stored is not None and (stored.item.kind, stored.item.text) == ("search_result",
                                                                           "Snippet.")  # fmt: skip


def test_each_beat_keeps_its_own_trust_in_the_same_url(engine: Engine) -> None:
    """Issue #22: two beats rate the same handle differently; each reads its own rating, and
    a change to a beat's rating applies to its next read (ADR 0073)."""
    from dataclasses import replace

    migrate(engine)
    hall = EvidenceStore(engine, beat="city-hall")
    transit = EvidenceStore(engine, beat="transit")
    ev = hall.add(POST, fetched_at=NOW)  # high trust on city-hall
    transit.add(replace(POST, trust="low"), fetched_at=NOW)  # the same post, low on transit
    stored_hall, stored_transit = hall.get(ev), transit.get(ev)
    assert stored_hall is not None and stored_transit is not None
    assert (stored_hall.item.trust, stored_transit.item.trust) == ("high", "low")
    # The text is shared: one fetch, kept once
    assert stored_hall.item.text == stored_transit.item.text
    # sources.yaml changed: the beat's next sweep rates it again, and that's what it reads
    transit.add(replace(POST, trust="medium"), fetched_at=NOW)
    again = transit.get(ev)
    assert again is not None and again.item.trust == "medium"
    # A beat that never rated it reads it as a lead, never as another beat's rating
    other = EvidenceStore(engine, beat="sports").get(ev)
    assert other is not None and other.item.trust == "low"
    # Unbound (a probe, with no beat yet): no rating at all, a lead; a missing binding fails safe
    assert EvidenceStore(engine).get(ev).item.trust == "low"  # type: ignore[union-attr]
    assert EvidenceStore(engine).for_beat("transit").get(ev).item.trust == "medium"  # type: ignore[union-attr]


def test_a_story_on_another_beat_may_cite_a_url_another_beat_rated_differently(
    engine: Engine, make_story: MakeStory
) -> None:
    """The ledger used to refuse it (first writer's trust); a story keeps the trust its beat
    gave the source, and the beat's rating is what's recorded for it."""
    migrate(engine)
    EvidenceStore(engine, beat="transit").add(POST, fetched_at=NOW)  # high on transit
    story, body = make_story()
    low = [
        s.model_copy(update={"trust": "low", "id": evidence_id(POST.url)})
        if str(s.url) == POST.url
        else s
        for s in story.sources
    ]
    story = story.model_copy(update={"sources": low})
    StoryLedger(engine).save(story, body)  # never refused for the other beat's rating
    on_story_beat = EvidenceStore(engine, beat=story.beat).get(evidence_id(POST.url))
    assert on_story_beat is not None and on_story_beat.item.trust == "low"


def test_a_search_hit_never_lowers_a_beats_rating_of_an_article(engine: Engine) -> None:
    from dataclasses import replace

    migrate(engine)
    hall = EvidenceStore(engine, beat="city-hall")
    article = replace(POST, url="https://herald.example/x", kind="article")
    ev = hall.add(article, fetched_at=NOW)
    hall.add(replace(article, kind="search_result", trust="low"), fetched_at=NOW)
    assert hall.get(ev).item.trust == "high"  # type: ignore[union-attr]
    EvidenceStore(engine, beat="other").rate(ev, "medium")
    assert EvidenceStore(engine, beat="other").get(ev).item.trust == "medium"  # type: ignore[union-attr]
    assert hall.get(ev).item.trust == "high"  # type: ignore[union-attr]  # another beat's rating
    # A search hit never gives a beat a rating of a stored article it hadn't rated
    lead = EvidenceStore(engine, beat="leads")
    lead.add(replace(article, kind="search_result", trust="low"), fetched_at=NOW)
    with engine.connect() as conn:
        rows = conn.execute(select(beat_evidence.c.beat).where(beat_evidence.c.evidence_id == ev))
        assert {r.beat for r in rows} == {"city-hall", "other"}
