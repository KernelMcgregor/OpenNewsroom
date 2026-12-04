"""Everything kept is indexed as it's saved (docs/memory.md Part 1, What gets kept; ADR 0075):
stories, their research notes, outlines and questions, every fetched item (cited or not) and
dated facts, in the same transaction as the save, on both backends; `reindex` rebuilds it all."""

from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine, delete

from newsroom_memory.claims import Fact, FactLedger
from newsroom_memory.db import migrate
from newsroom_memory.evidence import EvidenceItem, EvidenceStore, evidence_id
from newsroom_memory.indexing import reindex
from newsroom_memory.items import MemoryIndex
from newsroom_memory.ledger import StoryLedger
from newsroom_memory.research import ResearchStore
from newsroom_memory.tables import memory_item_entities, memory_items
from newsroom_schema import Story

T = datetime(2026, 11, 29, 20, 0, tzinfo=UTC)
COUNCIL = "https://x.com/CityCouncil/status/1861000000000000000"
NOTES = {"sources": [{"id": "ev_123", "takeaways": [{"fact": "The vote moved to March 12.",
                                                     "quotes": []}]}],
         "summary": "The council moved the transit vote.", "dropped_quotes": [],
         "questions": [{"question": "Why did the vote move?", "answered": False},
                       {"question": "Who asked for it?", "answered": True}]}  # fmt: skip
OUTLINE = {"lede": "The vote moves to March 12.",
           "points": [{"text": "The committee cleared it 7-2.", "via": ["ev_123"]}]}  # fmt: skip


@pytest.fixture
def index(engine: Engine) -> MemoryIndex:
    migrate(engine)
    return MemoryIndex(engine)


def refs(hits: list) -> list[str]:  # type: ignore[type-arg]
    return [h.item.ref for h in hits]


def test_a_saved_story_is_indexed_with_its_entities(
    index: MemoryIndex, engine: Engine, make_story: Callable[..., tuple[Story, str]]
) -> None:
    story, body = make_story()
    StoryLedger(engine).save(story, body)
    kept = index.find("story", story.id)
    assert kept is not None
    assert kept.item.title == story.headline and kept.item.beat == "city-hall"
    assert set(kept.item.entities) == set(story.entities) and kept.item.sourcing == 2
    assert story.id in refs(index.keyword("delays transit"))
    # Its sources are evidence it used: cited, linked to it, naming its entities
    used = index.find("evidence", "ev_123")
    assert used is not None and used.item.cited and used.item.story_id == story.id
    assert "event/transit-budget-vote" in used.item.entities


def test_a_rejected_story_leaves_the_index(
    index: MemoryIndex, engine: Engine, make_story: Callable[..., tuple[Story, str]]
) -> None:
    story, body = make_story()
    ledger = StoryLedger(engine)
    ledger.save(story, body)
    ledger.save(story.model_copy(update={"status": "rejected"}), body)
    assert index.find("story", story.id) is None


def test_every_fetched_item_is_indexed_cited_or_not(index: MemoryIndex, engine: Engine) -> None:
    """The 2025 'nothing burger' is never thrown away: findable by keyword and entity."""
    store = EvidenceStore(engine, beat="mma")
    ev = store.add(EvidenceItem(COUNCIL, "x_post", "low", "Volkanovsky rematch is off, sources say",
                                source="@fan", published_at=T), T,
                   entities=("person/alexander-volkanovski",))  # fmt: skip
    kept = index.find("evidence", ev)
    assert kept is not None and not kept.item.cited
    assert (kept.item.beat, kept.item.trust, kept.item.source) == ("mma", "low", "@fan")
    assert refs(index.keyword("rematch")) == [ev]
    assert [s.item.ref for s in index.with_entities(["person/alexander-volkanovski"])] == [ev]
    # Another beat fetching it adds what it names; the first beat's labels stay
    EvidenceStore(engine, beat="boxing").add(
        EvidenceItem(COUNCIL, "x_post", "high", "x"), T, entities=("person/someone",)
    )
    again = index.find("evidence", ev)
    assert again is not None and again.item.trust == "low" and again.item.beat == "mma"
    assert set(again.item.entities) == {"person/alexander-volkanovski", "person/someone"}


def test_research_is_indexed_and_replaced_with_its_story(
    index: MemoryIndex, engine: Engine, make_story: Callable[..., tuple[Story, str]]
) -> None:
    story, body = make_story()
    StoryLedger(engine).save(story, body)
    research = ResearchStore(engine)
    research.save(story.id, T, notes=NOTES, outline=OUTLINE)
    notes = index.find("notes", story.id)
    assert notes is not None and "moved the transit vote" in notes.item.text
    assert set(notes.item.entities) == set(story.entities) and notes.item.story_id == story.id
    outline = index.find("outline", story.id)
    assert outline is not None and "committee cleared it 7-2" in outline.item.text
    assert ("outline", story.id) in {(h.item.kind, h.item.ref)
                                     for h in index.keyword("committee cleared")}  # fmt: skip
    asked = [h.item for h in index.keyword("why vote move")]
    assert any(i.kind == "question" and i.title == "Open question" for i in asked)
    research.save(story.id, T, notes={**NOTES, "questions": []})  # replaced: no questions now
    assert [h for h in index.keyword("why vote move") if h.item.kind == "question"] == []
    assert index.find("outline", story.id) is None


def test_a_fact_is_indexed_with_its_kind_and_entity(index: MemoryIndex, engine: Engine) -> None:
    fact = FactLedger(engine).record(Fact("st_1", 0, "mma", "The bout moved to March 12", "fact",
                                          "event/a-vs-b", "date", "March 12", T), T)  # fmt: skip
    kept = index.find("fact", str(fact.id))
    assert kept is not None and kept.item.claim_kind == "fact" and kept.item.as_of == T
    assert kept.item.entities == ("event/a-vs-b",) and kept.item.story_id == "st_1"


def test_reindex_rebuilds_everything_from_what_is_stored(
    index: MemoryIndex, engine: Engine, make_story: Callable[..., tuple[Story, str]]
) -> None:
    story, body = make_story()
    StoryLedger(engine).save(story, body)
    ResearchStore(engine).save(story.id, T, notes=NOTES, outline=OUTLINE)
    EvidenceStore(engine, beat="city-hall").add(EvidenceItem(COUNCIL, "x_post", "high",
                                                             "the council post"), T)  # fmt: skip
    FactLedger(engine).record(Fact(story.id, 0, "city-hall", "moved", "fact", "event/x", "date",
                                   "March 12", T), T)  # fmt: skip
    before = sorted((h.item.kind, h.item.ref) for h in index.keyword("council transit vote moved"))
    with engine.begin() as conn:  # an empty index, as after an upgrade
        conn.execute(delete(memory_item_entities))
        conn.execute(delete(memory_items))
    counts = reindex(engine, T)
    assert counts["story"] == 1 and counts["evidence"] >= 1 and counts["fact"] == 1
    after = sorted((h.item.kind, h.item.ref) for h in index.keyword("council transit vote moved"))
    assert after == before and before
    used = index.find("evidence", "ev_123")
    assert used is not None and used.item.cited  # the story cites it
    fetched = index.find("evidence", evidence_id(COUNCIL))
    assert fetched is not None and not fetched.item.cited  # fetched, never cited


def test_a_rejected_or_deleted_storys_sources_are_no_longer_cited(
    index: MemoryIndex, engine: Engine, make_story: Callable[..., tuple[Story, str]]
) -> None:
    """Review: cited is worked out from the stories still citing an item."""
    story, body = make_story()
    ledger = StoryLedger(engine)
    ledger.save(story, body)
    ledger.save(story.model_copy(update={"status": "rejected"}), body)
    source = index.find("evidence", "ev_123")
    assert source is not None and not source.item.cited and source.item.story_id is None
    other, _ = make_story(id="st_01JD8K3Q5Z7X9V2B4N6M8P0R2A", status="queued")
    ledger.save(other, body)
    ledger.delete(other.id)  # the pipeline's undo
    again = index.find("evidence", "ev_123")
    assert again is not None and not again.item.cited and again.item.story_id is None
    assert index.find("story", other.id) is None


def test_deleting_a_story_forgets_it_and_its_research(
    index: MemoryIndex, engine: Engine, make_story: Callable[..., tuple[Story, str]]
) -> None:
    story, body = make_story()
    ledger = StoryLedger(engine)
    ledger.save(story, body)
    ResearchStore(engine).save(story.id, T, notes=NOTES, outline=OUTLINE)
    ledger.delete(story.id)
    for kind in ("story", "notes", "outline"):
        assert index.find(kind, story.id) is None
    assert [h for h in index.keyword("why vote move") if h.item.kind == "question"] == []


def test_a_story_with_no_copy_isnt_kept_and_one_that_loses_it_leaves(
    index: MemoryIndex, engine: Engine, make_story: Callable[..., tuple[Story, str]]
) -> None:
    story, body = make_story(status="queued")
    ledger = StoryLedger(engine)
    waiting = story.model_copy(update={"status": "ready_to_write"})
    ledger.save(waiting, "\n")
    assert index.find("story", story.id) is None
    ledger.save(story, body)
    assert index.find("story", story.id) is not None
    ledger.save(waiting, "\n")  # a write that failed: it waits again
    assert index.find("story", story.id) is None


def test_a_resaved_story_names_only_its_entities_now(
    index: MemoryIndex, engine: Engine, make_story: Callable[..., tuple[Story, str]]
) -> None:
    story, body = make_story()
    ledger = StoryLedger(engine)
    ledger.save(story, body)
    ledger.save(story.model_copy(update={"entities": story.entities[:1]}), body)
    kept = index.find("story", story.id)
    assert kept is not None and kept.item.entities == tuple(sorted(story.entities[:1]))


def test_a_persons_own_story_is_kept_too(
    index: MemoryIndex, engine: Engine, make_story: Callable[..., tuple[Story, str]]
) -> None:
    """memory.md: all statuses but discarded drafts; ADR 0046 keeps a person's claims out of
    the checks, not their story out of memory."""
    story, body = make_story(status="queued", author="human")
    claims = [c.model_copy(update={"via": [], "verdict": "needs_review"}) for c in story.claims]
    StoryLedger(engine).save(story.model_copy(update={"claims": claims}), body)
    assert index.find("story", story.id) is not None


def test_a_save_whose_indexing_fails_keeps_nothing(
    index: MemoryIndex, engine: Engine, make_story: Callable[..., tuple[Story, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """The ADR's claim: in the same transaction, so a failed index rolls the save back."""
    import newsroom_memory.ledger as ledger_module

    def broken(*args: object, **kwargs: object) -> None:
        raise RuntimeError("the index is broken")

    monkeypatch.setattr(ledger_module, "index_story", broken)
    story, body = make_story()
    with pytest.raises(RuntimeError, match="index is broken"):
        StoryLedger(engine).save(story, body)
    assert StoryLedger(engine).get(story.id) is None


def test_reindex_twice_and_after_a_reject_agrees_with_live_indexing(
    index: MemoryIndex, engine: Engine, make_story: Callable[..., tuple[Story, str]]
) -> None:
    story, body = make_story()
    ledger = StoryLedger(engine)
    ledger.save(story, body)
    ledger.save(story.model_copy(update={"status": "rejected"}), body)
    live = index.find("evidence", "ev_123")
    assert live is not None
    with engine.begin() as conn:
        conn.execute(delete(memory_item_entities))
        conn.execute(delete(memory_items))
    reindex(engine, T, batch=1)
    first = index.find("evidence", "ev_123")
    assert first is not None and not first.item.cited  # kept, as live indexing kept it
    reindex(engine, T, batch=1)
    second = index.find("evidence", "ev_123")
    assert second == first


def test_a_source_a_story_drops_is_no_longer_cited_by_it(
    index: MemoryIndex, engine: Engine, make_story: Callable[..., tuple[Story, str]]
) -> None:
    """Code review: a re-save without a source (a failed write saving the waiting story back)."""
    story, body = make_story()
    ledger = StoryLedger(engine)
    ledger.save(story, body)
    kept = [s for s in story.sources if s.id != "ev_124"]
    claims = [c.model_copy(update={"via": [v for v in c.via if v != "ev_124"] or ["ev_123"]})
              for c in story.claims]  # fmt: skip
    ledger.save(story.model_copy(update={"sources": kept, "claims": claims}), body)
    dropped = index.find("evidence", "ev_124")
    assert dropped is not None and not dropped.item.cited and dropped.item.story_id is None


def test_a_waiting_story_cites_nothing(
    index: MemoryIndex, engine: Engine, make_story: Callable[..., tuple[Story, str]]
) -> None:
    story, _ = make_story()
    StoryLedger(engine).save(story.model_copy(update={"status": "ready_to_write"}), "\n")
    gathered = index.find("evidence", "ev_123")  # never fetched, never cited: not in memory
    assert gathered is None or not gathered.item.cited


def test_a_retracted_fact_leaves_memory_and_reindex_never_brings_it_back(
    index: MemoryIndex, engine: Engine
) -> None:
    ledger = FactLedger(engine)
    fact = ledger.record(Fact("st_1", 0, "mma", "The bout moved to March 12", "fact",
                              "event/a-vs-b", "date", "March 12", T), T)  # fmt: skip
    assert fact.id is not None and ledger.retract(fact.id, T)
    assert index.find("fact", str(fact.id)) is None
    reindex(engine, T)
    assert index.find("fact", str(fact.id)) is None


def test_a_new_rating_reaches_memory(index: MemoryIndex, engine: Engine) -> None:
    store = EvidenceStore(engine, beat="mma")
    ev = store.add(EvidenceItem(COUNCIL, "article", "low", "an article"), T)
    store.rate(ev, "high")  # corroboration raised it
    kept = index.find("evidence", ev)
    assert kept is not None and kept.item.trust == "high"


def test_reindex_skips_a_story_deleted_while_it_runs(
    index: MemoryIndex, engine: Engine, make_story: Callable[..., tuple[Story, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """PR review: a row listed, then deleted (the pipeline's undo), never aborts a reindex."""
    import newsroom_memory.indexing as indexing

    story, body = make_story()
    StoryLedger(engine).save(story, body)
    real = indexing.index_evidence
    deleted: list[bool] = []

    def delete_the_story_first(*args: object, **kwargs: object) -> None:
        if not deleted:
            StoryLedger(engine).delete(story.id)
            deleted.append(True)
        real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(indexing, "index_evidence", delete_the_story_first)
    reindex(engine, T)  # never raises
    assert index.find("story", story.id) is None
