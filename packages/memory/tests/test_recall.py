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
    assert "entities" in old.found_by and not old.informs_only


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
    assert {p.ref for p in recall.search("rematch", beats=["mma"], now=NOW)} == {
        "ev_1", "ev_3", "st_1"}  # fmt: skip
    since = datetime(2026, 1, 1, tzinfo=UTC)
    assert "ev_3" not in {p.ref for p in recall.search("rematch", since=since, now=NOW)}
    assert {p.ref for p in recall.search("rematch", kinds=["story"], now=NOW)} == {"st_1"}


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
    found = {p.ref: p for p in recall.search("bout March", entities=["event/a-vs-b"],
                                             beat="mma", now=NOW)}  # fmt: skip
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
    [found] = recall.search("rematch", now=NOW)
    assert "rematch is set" in found.snippet and len(found.snippet) <= 700


def test_nothing_asked_finds_nothing(recall: Recall, engine: Engine) -> None:
    put(engine, "ev_1", "rematch")
    assert recall.search("", now=NOW) == []
    with pytest.raises(ValueError, match="time zone"):
        recall.search("rematch", now=datetime(2026, 1, 1))
