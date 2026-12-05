"""Recall (docs/memory.md Part 2; ADR 0075): one service, no model call. Keyword search and entity
links run side by side, merge by reciprocal rank fusion, then weigh recency and trust; each
passage comes back with its labels. One memory, filtered by beat: another beat's item informs
but never corroborates unless this beat trusts its source. The same on both backends."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine

from newsroom_memory.claims import Fact, FactLedger
from newsroom_memory.db import migrate
from newsroom_memory.entities import EntityIndex
from newsroom_memory.evidence import EvidenceItem, EvidenceStore
from newsroom_memory.items import MemoryIndex, MemoryItem
from newsroom_memory.recall import Recall, fuse
from newsroom_schema.entities import Entity

NOW = datetime(2026, 12, 4, tzinfo=UTC)
LAST_WEEK = datetime(2026, 11, 27, tzinfo=UTC)
TWO_YEARS_AGO = datetime(2024, 11, 2, tzinfo=UTC)
A, B = "person/alexander-volkanovski", "person/ilia-topuria"


@pytest.fixture
def recall(engine: Engine) -> Recall:
    migrate(engine)
    return Recall(engine)


def put(engine: Engine, ref: str, text: str, **labels: object) -> None:
    fields: dict[str, object] = {"kind": "evidence", "ref": ref, "beat": "mma", "title": "",
                                 "text": text, "as_of": LAST_WEEK}  # fmt: skip
    MemoryIndex(engine).put(MemoryItem(**(fields | labels)), NOW)  # type: ignore[arg-type]


def test_rank_fusion_rewards_what_several_lists_agree_on() -> None:
    """Cormack et al. 2009: 1 / (60 + rank), summed over the lists an item is in."""
    fused = fuse([[1, 2, 3], [3, 1], [3]])
    assert list(fused)[:2] == [3, 1]
    assert fused[3] == pytest.approx(1 / 63 + 1 / 61 + 1 / 61)
    assert fuse([[1, 2], [2]], weights=[1.0, 2.0])[2] == pytest.approx(1 / 62 + 2 / 61)
    assert fuse([]) == {}


def test_the_old_one_source_item_naming_both_surfaces(recall: Recall, engine: Engine) -> None:
    """The Volkanovsky case (docs/memory.md): a single-source post from two years ago, naming
    both fighters, comes back when both are named, labelled as what it is."""
    put(engine, "ev_old", "Volk camp says a Topuria rematch is off the table", source="@fan",
        trust="low", sourcing=1, as_of=TWO_YEARS_AGO, entities=(A, B))  # fmt: skip
    for n in range(12):  # newer noise naming one of them
        put(engine, f"ev_noise{n}", f"Volkanovski training camp update {n}", entities=(A,))
    found = recall.search("Volkanovski Topuria", entities=[A, B], beat="mma", now=NOW)
    assert "ev_old" in [p.ref for p in found[:10]]
    old = next(p for p in found if p.ref == "ev_old")
    assert (old.source, old.trust, old.sourcing, old.as_of) == ("@fan", "low", 1, TWO_YEARS_AGO)
    assert "entities" in old.found_by
    assert old.informs_only  # a low-trust, one-source post: a lead, never corroboration


def test_keyword_alone_finds_and_recency_and_trust_weigh(recall: Recall, engine: Engine) -> None:
    put(engine, "ev_old", "transit budget vote", as_of=TWO_YEARS_AGO, trust="high")
    put(engine, "ev_new", "transit budget vote", as_of=LAST_WEEK, trust="high")
    put(engine, "ev_low", "transit budget vote", as_of=LAST_WEEK, trust="low")
    found = [p.ref for p in recall.search("transit budget vote", beat="mma", now=NOW)]
    assert found.index("ev_new") < found.index("ev_old")
    assert found.index("ev_new") < found.index("ev_low")


def test_filters_by_beat_date_and_kind(recall: Recall, engine: Engine) -> None:
    put(engine, "ev_1", "rematch talk", beat="mma")
    put(engine, "ev_2", "rematch talk", beat="boxing")
    put(engine, "ev_3", "rematch talk", beat="mma", as_of=TWO_YEARS_AGO)
    put(engine, "st_1", "rematch talk", kind="story", beat="mma")
    assert {p.ref for p in recall.search("rematch", beats=["mma"], beat="mma", now=NOW)} == {
        "ev_1", "ev_3", "st_1"}  # fmt: skip
    since = datetime(2026, 1, 1, tzinfo=UTC)
    assert "ev_3" not in {p.ref for p in recall.search("rematch", since=since, beat="mma", now=NOW)}
    assert {p.ref for p in recall.search("rematch", kinds=["story"], beat="mma", now=NOW)} == {
        "st_1"
    }


def test_imported_coverage_only_ever_informs(recall: Recall, engine: Engine) -> None:
    """Past coverage brought in from a feed (ADR 0078) is the beat's own, but never checked by
    us: found, never corroboration, even for the beat it was imported into."""
    put(engine, "imp_1", "Council sets the transit budget vote", kind="imported")
    put(engine, "st_1", "Council sets the transit budget vote", kind="story")
    found = {p.ref: p for p in recall.search("transit budget vote", NOW, beat="mma")}
    assert found["imp_1"].informs_only and not found["st_1"].informs_only


def test_another_beats_item_informs_but_never_corroborates(recall: Recall, engine: Engine) -> None:
    """ADR 0073 and docs/memory.md: unless this beat trusts the source itself."""
    put(engine, "st_boxing", "the rematch is on", kind="story", beat="boxing")
    boxing = EvidenceStore(engine, beat="boxing")
    trusted = boxing.add(EvidenceItem("https://espn.example/rematch", "article", "high",
                                      "rematch confirmed by the promotion"), NOW)  # fmt: skip
    untrusted = boxing.add(EvidenceItem("https://blog.example/rematch", "article", "high",
                                        "rematch rumours from a blog"), NOW)  # fmt: skip
    mma = EvidenceStore(engine, beat="mma")
    mma.rate(trusted, "high")  # mma trusts this one itself
    mma.rate(untrusted, "low")
    found = {p.ref: p for p in recall.search("rematch", beat="mma", now=NOW)}
    assert found["st_boxing"].informs_only and found["st_boxing"].beat == "boxing"
    assert not found[trusted].informs_only and found[trusted].trust == "high"
    assert found[untrusted].informs_only
    # The asking beat's own items never only inform
    mine = recall.search("rematch", beat="boxing", now=NOW)
    assert not any(p.informs_only for p in mine if p.beat == "boxing")


def test_a_superseded_fact_comes_back_as_history(recall: Recall, engine: Engine) -> None:
    ledger = FactLedger(engine)
    old = ledger.record(Fact("st_1", 0, "mma", "The bout is on March 5", "fact",
                             "event/a-vs-b", "date", "March 5", LAST_WEEK), NOW)  # fmt: skip
    new = ledger.record(Fact("st_2", 0, "mma", "The bout moved to March 12", "fact",
                             "event/a-vs-b", "date", "March 12", NOW), NOW)  # fmt: skip
    current = {p.ref for p in recall.search("bout March", entities=["event/a-vs-b"],
                                            beat="mma", now=NOW)}  # fmt: skip
    assert str(new.id) in current and str(old.id) not in current  # the current version only
    everything = recall.search("bout March", entities=["event/a-vs-b"], beat="mma", now=NOW,
                               include_history=True)  # fmt: skip
    found = {p.ref: p for p in everything}
    assert found[str(old.id)].history and not found[str(new.id)].history
    assert found[str(new.id)].claim_kind == "fact"


def test_names_in_the_query_resolve_through_aliases(recall: Recall, engine: Engine) -> None:
    put(engine, "ev_1", "an unrelated headline", entities=(A, B))
    names = EntityIndex([Entity(id=A, name="Alexander Volkanovski", aliases=["Volk"]),
                         Entity(id=B, name="Ilia Topuria", aliases=["El Matador"])])  # fmt: skip
    found = recall.search("Volk and El Matador", beat="mma", now=NOW, names=names)
    assert [p.ref for p in found] == ["ev_1"]  # no word matches: the entity link found it


def test_a_long_item_comes_back_as_a_snippet_around_the_match(
    recall: Recall, engine: Engine
) -> None:
    put(engine, "ev_long", "filler " * 500 + "the rematch is set " + "filler " * 500)
    [found] = recall.search("rematch", beat="mma", now=NOW)
    assert "rematch is set" in found.snippet and len(found.snippet) <= 700


def test_nothing_asked_finds_nothing(recall: Recall, engine: Engine) -> None:
    put(engine, "ev_1", "rematch")
    assert recall.search("", beat="mma", now=NOW) == []
    with pytest.raises(ValueError, match="time zone"):
        recall.search("rematch", beat="mma", now=datetime(2026, 1, 1))


def test_unrated_or_beatless_evidence_never_counts_for_a_beat(
    recall: Recall, engine: Engine
) -> None:
    """Review blocker: an item no beat rated fails safe: it only informs, weighing as low."""
    unbound = EvidenceStore(engine).add(EvidenceItem("https://x.example/1", "article", "high",
                                                     "rematch rumour"), NOW)  # fmt: skip
    fetched = EvidenceItem("https://y.example/2", "article", "high", "rematch rumour")
    mine = EvidenceStore(engine, beat="mma").add(fetched, NOW)
    found = {p.ref: p for p in recall.search("rematch", beat="mma", now=NOW)}
    assert found[unbound].informs_only and not found[mine].informs_only
    assert recall.search("rematch", beat="mma", now=NOW)[0].ref == mine
    # A source this beat rates medium counts; low never does
    EvidenceStore(engine, beat="mma").rate(unbound, "medium")
    assert not {p.ref: p for p in recall.search("rematch", beat="mma", now=NOW)}[
        unbound].informs_only  # fmt: skip
    EvidenceStore(engine, beat="mma").rate(mine, "low")
    assert {p.ref: p for p in recall.search("rematch", beat="mma", now=NOW)}[mine].informs_only


def test_no_asking_beat_means_everything_only_informs(recall: Recall, engine: Engine) -> None:
    put(engine, "ev_1", "rematch", trust="high")
    assert all(p.informs_only for p in recall.search("rematch", beat=None, now=NOW))


def test_a_kind_filter_reaches_past_many_other_items(recall: Recall, engine: Engine) -> None:
    for n in range(60):
        put(engine, f"ev_{n}", f"budget line {n}")
    put(engine, "st_1", "the budget story", kind="story", as_of=TWO_YEARS_AGO)
    assert [p.ref for p in recall.search("budget", kinds=["story"], beat="mma", now=NOW)] == [
        "st_1"]  # fmt: skip


def test_the_old_post_naming_both_is_a_candidate_under_many_newer_ones(
    recall: Recall, engine: Engine
) -> None:
    """Review: once a bout is booked, many new items name both; the old one still comes back
    when its words are asked for."""
    put(engine, "ev_old", "trash talk from the camp", as_of=TWO_YEARS_AGO, entities=(A, B))
    for n in range(60):
        put(engine, f"ev_new{n}", f"fight booked {n}", entities=(A, B))
    found = recall.search("trash talk", entities=[A, B], beat="mma", now=NOW)
    assert found[0].ref == "ev_old"


def test_an_entity_only_search_and_its_dates(recall: Recall, engine: Engine) -> None:
    put(engine, "ev_old", "x", as_of=TWO_YEARS_AGO, entities=(A, B))
    put(engine, "ev_new", "y", as_of=LAST_WEEK, entities=(A, B))
    assert {p.ref for p in recall.search("", entities=[A, B], beat="mma", now=NOW)} == {
        "ev_old", "ev_new"}  # fmt: skip
    since = datetime(2026, 1, 1, tzinfo=UTC)
    assert [p.ref for p in recall.search("", entities=[A, B], beat="mma", now=NOW,
                                         since=since)] == ["ev_new"]  # fmt: skip


def test_a_snippet_finds_whole_words_in_any_script(recall: Recall, engine: Engine) -> None:
    put(engine, "ev_1", "İ" * 400 + " start " + "x " * 100 + " the rematch is set " + "y " * 300)
    [found] = recall.search("rematch", beat="mma", now=NOW)
    assert "rematch is set" in found.snippet


def test_an_undated_item_is_never_as_fresh_as_today(recall: Recall, engine: Engine) -> None:
    put(engine, "ev_dated", "rematch", as_of=NOW)
    put(engine, "ev_undated", "rematch", as_of=None)
    assert [p.ref for p in recall.search("rematch", beat="mma", now=NOW)] == [
        "ev_dated", "ev_undated"]  # fmt: skip


def test_the_current_fact_is_never_crowded_out_by_its_history(
    recall: Recall, engine: Engine
) -> None:
    """Code review: replaced facts are left out inside each list, before its depth cut."""
    ledger = FactLedger(engine)
    for n in range(60):
        ledger.record(Fact(f"st_{n}", 0, "mma", f"His record is 20-{n}", "fact", "person/a",
                           "record", f"20-{n}", datetime(2025, 1, 1, tzinfo=UTC).replace(
                               day=1 + n % 28, month=1 + n // 28)), NOW)  # fmt: skip
    current = ledger.current(entity="person/a")
    assert len(current) == 1
    found = recall.search("record", beat="mma", now=NOW)
    assert [p.ref for p in found] == [str(current[0].id)]


class Topics:
    """A toy embedder: a text's direction is the topics it touches, so paraphrases meet."""

    model = "topics/3"
    words = ({"rematch", "bout", "fight", "showdown"}, {"budget", "money"}, {"weather"})

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for text in texts:
            seen = set(text.lower().replace(",", " ").split())
            vector = [float(bool(seen & topic)) for topic in self.words]
            out.append(vector if any(vector) else [0.0, 0.0, 1.0])
        return out


def _embed_all(engine: Engine, embedder: Topics) -> None:
    from newsroom_memory.vectors import VectorStore

    store = VectorStore(engine)
    for item in store.pending(embedder.model):
        store.save(item.item_id, embedder.model, embedder.embed(item.chunks), item.text_hash, NOW)


def test_meaning_finds_a_paraphrase_no_word_matches(recall: Recall, engine: Engine) -> None:
    """#232: a story about the 'showdown' comes back for 'the fight', which no word matches."""
    put(engine, "st_showdown", "Showdown set for March", kind="story")
    put(engine, "st_budget", "The budget passed", kind="story")
    topics = Topics()
    _embed_all(engine, topics)
    assert recall.search("the fight", beat="mma", now=NOW) == []  # keyword alone: nothing
    with_meaning = Recall(engine, embedder=topics)
    found = with_meaning.search("the fight", beat="mma", now=NOW)
    assert [p.ref for p in found] == ["st_showdown"]  # the budget story is nowhere near
    assert found[0].found_by == ("meaning",)


def test_a_query_embedder_that_fails_leaves_keyword_search_standing(
    recall: Recall, engine: Engine
) -> None:
    class Down:
        model = "topics/3"

        def embed(self, texts: list[str]) -> list[list[float]]:
            raise RuntimeError("connection refused")

    put(engine, "st_1", "the rematch is set", kind="story")
    broken = Recall(engine, embedder=Down())
    assert [p.ref for p in broken.search("rematch", beat="mma", now=NOW)] == ["st_1"]
    assert broken.last_note is not None and "RuntimeError" in broken.last_note
    assert "connection refused" not in broken.last_note  # a provider's text can quote a key


def test_meaning_keeps_the_filters_and_the_beat_rules(recall: Recall, engine: Engine) -> None:
    put(engine, "st_mine", "a showdown", kind="story", beat="mma")
    put(engine, "st_theirs", "a showdown", kind="story", beat="boxing")
    topics = Topics()
    _embed_all(engine, topics)
    found = {p.ref: p for p in Recall(engine, embedder=topics).search("the fight", beat="mma",
                                                                       now=NOW)}  # fmt: skip
    assert not found["st_mine"].informs_only and found["st_theirs"].informs_only
    only = Recall(engine, embedder=topics).search("the fight", beat="mma", now=NOW,
                                                  beats=["mma"])  # fmt: skip
    assert [p.ref for p in only] == ["st_mine"]


def test_once_meaning_fails_it_is_never_waited_on_again(recall: Recall, engine: Engine) -> None:
    """Code review: a provider down costs one wait, never one per search in a sweep."""
    calls: list[int] = []

    class Down:
        model = "topics/3"

        def embed(self, texts: list[str]) -> list[list[float]]:
            calls.append(1)
            raise RuntimeError("timed out")

    put(engine, "st_1", "the rematch is set", kind="story")
    broken = Recall(engine, embedder=Down())
    for _ in range(3):
        assert [p.ref for p in broken.search("rematch", beat="mma", now=NOW)] == ["st_1"]
        assert broken.last_note is not None and "RuntimeError" in broken.last_note
    assert len(calls) == 1
