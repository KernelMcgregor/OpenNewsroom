"""Memory items and the keyword index (docs/memory.md Part 1, What gets kept, Every item carries
a label; ADR 0075): each kept thing with its labels, findable by keyword (FTS5 on SQLite,
tsvector on Postgres, one interface), entity, beat and date, the same on both backends."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine

from newsroom_memory.db import migrate
from newsroom_memory.items import MemoryIndex, MemoryItem

NOW = datetime(2026, 12, 4, tzinfo=UTC)
TWO_YEARS_AGO = datetime(2024, 11, 2, tzinfo=UTC)


@pytest.fixture
def index(engine: Engine) -> MemoryIndex:
    migrate(engine)
    return MemoryIndex(engine)


def item(ref: str, text: str, **labels: object) -> MemoryItem:
    fields: dict[str, object] = {"kind": "evidence", "ref": ref, "beat": "mma", "title": "",
                                 "text": text, "as_of": NOW}  # fmt: skip
    return MemoryItem(**(fields | labels))  # type: ignore[arg-type]


def test_an_item_keeps_its_labels(index: MemoryIndex) -> None:
    kept = index.put(item("ev_1", "Volkanovsky says the rematch is off", source="@fan_account",
                          trust="low", sourcing=1, cited=False, as_of=TWO_YEARS_AGO,
                          entities=("person/alexander-volkanovski",)), NOW)  # fmt: skip
    got = index.get(kept)
    assert got is not None
    assert (got.item.source, got.item.trust, got.item.sourcing) == ("@fan_account", "low", 1)
    assert got.item.as_of == TWO_YEARS_AGO and got.stored_at == NOW
    assert got.item.entities == ("person/alexander-volkanovski",)
    assert got.item.beat == "mma" and got.item.kind == "evidence" and not got.item.cited


def test_putting_the_same_item_again_replaces_it(index: MemoryIndex) -> None:
    first = index.put(item("st_1", "Old headline", kind="story", entities=("a/x",)), NOW)
    again = index.put(item("st_1", "New headline about the bout", kind="story",
                           entities=("a/y",)), NOW)  # fmt: skip
    assert again == first
    got = index.get(first)
    assert got is not None and got.item.text == "New headline about the bout"
    assert got.item.entities == ("a/y",)
    assert [h.item.ref for h in index.keyword("headline")] == ["st_1"]
    assert index.keyword("old") == []  # the replaced text is out of the index too


def test_keyword_search_ranks_by_the_words_and_finds_uncited_items(index: MemoryIndex) -> None:
    index.put(item("ev_1", "The transit budget vote moves to March 12", cited=True), NOW)
    index.put(item("ev_2", "Parks plan approved after a short hearing"), NOW)
    index.put(item("ev_3", "Transit riders ask about the budgets", cited=False), NOW)
    found = [h.item.ref for h in index.keyword("transit budget")]
    assert set(found) == {"ev_1", "ev_3"}  # stemmed: "budgets" is "budget"
    assert index.keyword("parks")[0].item.ref == "ev_2"


def test_names_and_numbers_match_the_same_on_both_backends(index: MemoryIndex) -> None:
    index.put(item("ev_1", "The committee voted 7-2 on Nov. 17"), NOW)
    index.put(item("ev_2", "Alvarez's office said no"), NOW)
    assert [h.item.ref for h in index.keyword("7-2")] == ["ev_1"]
    assert [h.item.ref for h in index.keyword("Alvarez")] == ["ev_2"]


def test_a_query_is_words_never_syntax(index: MemoryIndex) -> None:
    """Adversarial: FTS5 and tsquery operators in a query are only words, never an error."""
    index.put(item("ev_1", "the transit budget"), NOW)
    for query in ('transit" OR "x', "budget* NEAR(", "transit & !budget | (", "NOT", "", "!!!"):
        index.keyword(query)  # never raises
    assert [h.item.ref for h in index.keyword('"transit" AND budget')] == ["ev_1"]
    assert index.keyword("the of and") == []  # only common words: nothing to look for


def test_filters_by_beat_entity_and_date(index: MemoryIndex) -> None:
    index.put(item("ev_1", "rematch talk", beat="mma", entities=("person/a", "person/b"),
                   as_of=TWO_YEARS_AGO), NOW)  # fmt: skip
    index.put(item("ev_2", "rematch talk again", beat="boxing", entities=("person/a",)), NOW)
    assert [h.item.ref for h in index.keyword("rematch", beats=["mma"])] == ["ev_1"]
    assert [h.item.ref for h in index.keyword("rematch", entities=["person/b"])] == ["ev_1"]
    since = datetime(2026, 1, 1, tzinfo=UTC)
    assert [h.item.ref for h in index.keyword("rematch", since=since)] == ["ev_2"]
    until = datetime(2025, 1, 1, tzinfo=UTC)
    assert [h.item.ref for h in index.keyword("rematch", until=until)] == ["ev_1"]


def test_items_that_name_every_entity(index: MemoryIndex) -> None:
    """The Volkanovsky case: anything with both A and B, newest first, keyword or not."""
    index.put(item("ev_1", "an old one-source post", entities=("person/a", "person/b"),
                   as_of=TWO_YEARS_AGO), NOW)  # fmt: skip
    index.put(item("ev_2", "only A", entities=("person/a",)), NOW)
    index.put(item("ev_3", "both again", entities=("person/b", "person/a")), NOW)
    both = index.with_entities(["person/a", "person/b"])
    assert [s.item.ref for s in both] == ["ev_3", "ev_1"]
    assert [s.item.ref for s in index.with_entities(["person/a"], beats=["other"])] == []
    assert index.with_entities([]) == []


def test_an_item_can_be_removed(index: MemoryIndex) -> None:
    index.put(item("st_1", "a rejected story", kind="story"), NOW)
    assert index.remove("story", "st_1") and not index.remove("story", "st_1")
    assert index.keyword("rejected") == []
    assert index.find("story", "st_1") is None


def test_a_naive_time_is_refused(index: MemoryIndex) -> None:
    with pytest.raises(ValueError, match="time zone"):
        index.put(item("ev_1", "x", as_of=datetime(2026, 1, 1)), NOW)


def test_another_beat_never_takes_an_item_over(index: MemoryIndex) -> None:
    """Review blocker: evidence is shared by URL; a second beat putting it keeps the first's
    beat of origin and that beat's labels (ADR 0073)."""
    first = index.put(item("ev_5", "a post", beat="mma", trust="high", source="@a", sourcing=2,
                           cited=True), NOW)  # fmt: skip
    index.put(item("ev_5", "a post, refetched", beat="boxing", trust="low", source="@b",
                   sourcing=1, entities=("person/b",), as_of=TWO_YEARS_AGO), NOW)  # fmt: skip
    got = index.get(first)
    assert got is not None
    # What another beat's put does change: the text, its date, its entities
    assert (got.item.text, got.item.as_of, got.item.entities) == (
        "a post, refetched", TWO_YEARS_AGO, ("person/b",))  # fmt: skip
    assert (got.item.beat, got.item.trust, got.item.source, got.item.sourcing) == (
        "mma", "high", "@a", 2)  # fmt: skip
    assert got.item.cited  # once used, always used
    index.put(item("ev_5", "a post", beat="mma", trust="medium"), NOW)  # its own beat: updates
    again = index.get(first)
    assert again is not None and again.item.trust == "medium" and again.item.cited


def test_the_title_counts_for_more_on_both_backends(index: MemoryIndex) -> None:
    index.put(item("ev_body", "rematch rematch rematch and more about the card"), NOW)
    index.put(item("ev_title", "a short note", title="Rematch"), NOW)
    assert index.keyword("rematch")[0].item.ref == "ev_title"


def test_common_words_and_accents_behave_the_same_on_both_backends(index: MemoryIndex) -> None:
    index.put(item("ev_1", "Not about José Aldo at all"), NOW)
    assert index.keyword("not about") == []  # common words: left out on both
    assert [h.item.ref for h in index.keyword("José")] == ["ev_1"]
    assert index.keyword("jose") == []  # accents kept on both


def test_an_empty_filter_finds_nothing(index: MemoryIndex) -> None:
    index.put(item("ev_1", "rematch", beat=""), NOW)
    assert index.keyword("rematch", beats=[]) == []
    assert index.keyword("rematch", entities=[]) == []


def test_a_later_put_never_unlinks_or_undates_an_item(index: MemoryIndex) -> None:
    """Code review: a later fetch of cited evidence keeps the story that used it and its date."""
    first = index.put(item("ev_7", "a cited post", story_id="st_1", cited=True,
                           claim_kind="fact", as_of=TWO_YEARS_AGO), NOW)  # fmt: skip
    index.put(item("ev_7", "a cited post", story_id="st_2", as_of=None), NOW)
    got = index.get(first)
    assert got is not None
    assert (got.item.story_id, got.item.as_of, got.item.claim_kind) == (
        "st_1", TWO_YEARS_AGO, "fact")  # fmt: skip


def test_words_are_lowered_never_folded(index: MemoryIndex) -> None:
    index.put(item("ev_1", "Die Straße ist gesperrt"), NOW)
    assert [h.item.ref for h in index.keyword("Straße")] == ["ev_1"]


def test_text_past_the_cap_isnt_kept(index: MemoryIndex) -> None:
    from newsroom_memory.items import MAX_TEXT_CHARS

    kept = index.put(item("ev_big", "word " * (MAX_TEXT_CHARS // 2)), NOW)  # never fails
    got = index.get(kept)
    assert got is not None and len(got.item.text) == MAX_TEXT_CHARS
