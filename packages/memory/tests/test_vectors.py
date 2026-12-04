"""Vectors for what was used (docs/memory.md Part 1: keep everything, embed what was used; Part
2: embeddings are optional; ADR 0076). Each vector records the model and size that made it, and
a model change re-embeds rather than mixing. sqlite-vec on SQLite, pgvector on Postgres."""

import math
from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine

from newsroom_memory.db import migrate
from newsroom_memory.items import MemoryIndex, MemoryItem
from newsroom_memory.vectors import MAX_CHUNKS, VectorStore, chunks

NOW = datetime(2026, 12, 4, tzinfo=UTC)
OLD = datetime(2024, 11, 2, tzinfo=UTC)


@pytest.fixture
def store(engine: Engine) -> VectorStore:
    migrate(engine)
    return VectorStore(engine)


def put(engine: Engine, ref: str, text: str, **labels: object) -> int:
    fields: dict[str, object] = {"kind": "story", "ref": ref, "beat": "mma", "title": "",
                                 "text": text, "as_of": NOW}  # fmt: skip
    return MemoryIndex(engine).put(MemoryItem(**(fields | labels)), NOW)  # type: ignore[arg-type]


def unit(*values: float) -> list[float]:
    norm = math.sqrt(sum(v * v for v in values))
    return [v / norm for v in values]


def test_only_what_was_used_waits_to_be_embedded(store: VectorStore, engine: Engine) -> None:
    """Stories, research and cited evidence; never uncited evidence or a fact (keyword only)."""
    story = put(engine, "st_1", "the rematch story")
    notes = put(engine, "st_1", "notes on it", kind="notes")
    cited = put(engine, "ev_cited", "a cited post", kind="evidence", cited=True)
    put(engine, "ev_uncited", "a post nobody used", kind="evidence")
    put(engine, "1", "a fact", kind="fact")
    assert {p.item_id for p in store.pending("fake/8")} == {story, notes, cited}


def test_a_vector_records_its_model_and_a_model_change_re_embeds(
    store: VectorStore, engine: Engine
) -> None:
    item = put(engine, "st_1", "the rematch story")
    [waiting] = store.pending("fake/3")
    store.save(waiting.item_id, "fake/3", [unit(1, 0, 0)], waiting.text_hash, NOW)
    assert store.pending("fake/3") == []
    assert store.models() == {"fake/3": 1}
    # Another model: everything waits again, and its vectors replace the old ones
    [again] = store.pending("other/2")
    store.save(again.item_id, "other/2", [unit(1, 0)], again.text_hash, NOW)
    assert store.models() == {"other/2": 1} and item == again.item_id


def test_changed_text_waits_again(store: VectorStore, engine: Engine) -> None:
    put(engine, "st_1", "first copy")
    [waiting] = store.pending("fake/3")
    store.save(waiting.item_id, "fake/3", [unit(1, 0, 0)], waiting.text_hash, NOW)
    put(engine, "st_1", "the corrected copy")
    [changed] = store.pending("fake/3")
    assert changed.text_hash != waiting.text_hash


def test_nearest_by_meaning_within_one_model(store: VectorStore, engine: Engine) -> None:
    near = put(engine, "st_near", "x")
    far = put(engine, "st_far", "y")
    other = put(engine, "st_other_model", "z")
    for item, vector in ((near, unit(1, 0.1, 0)), (far, unit(0, 1, 0))):
        store.save(item, "fake/3", [vector], "h", NOW)
    store.save(other, "big/4", [unit(1, 0, 0, 0)], "h", NOW)
    found = store.nearest(unit(1, 0, 0), "fake/3")
    assert [item for item, _ in found] == [near, far]  # never another model's vectors
    assert found[0][1] < found[1][1]


def test_an_item_in_chunks_is_as_near_as_its_nearest_chunk(
    store: VectorStore, engine: Engine
) -> None:
    long = put(engine, "ev_long", "x", kind="evidence", cited=True)
    plain = put(engine, "st_plain", "y")
    store.save(long, "fake/3", [unit(0, 0, 1), unit(1, 0, 0)], "h", NOW)  # its second chunk
    store.save(plain, "fake/3", [unit(0.5, 1, 0)], "h", NOW)
    assert store.nearest(unit(1, 0, 0), "fake/3")[0][0] == long


def test_nearest_keeps_recalls_filters(store: VectorStore, engine: Engine) -> None:
    mine = put(engine, "st_mine", "x", beat="mma")
    theirs = put(engine, "st_theirs", "y", beat="boxing")
    old = put(engine, "st_old", "z", beat="mma", as_of=OLD)
    uncited = put(engine, "ev_dropped", "w", kind="evidence")  # was cited once, no longer
    for item in (mine, theirs, old, uncited):
        store.save(item, "fake/3", [unit(1, 0, 0)], "h", NOW)
    assert {i for i, _ in store.nearest(unit(1, 0, 0), "fake/3", beats=["mma"])} == {mine, old}
    since = datetime(2026, 1, 1, tzinfo=UTC)
    assert {i for i, _ in store.nearest(unit(1, 0, 0), "fake/3", since=since)} == {mine, theirs}
    assert uncited not in {i for i, _ in store.nearest(unit(1, 0, 0), "fake/3")}


def test_a_removed_item_takes_its_vectors_with_it(store: VectorStore, engine: Engine) -> None:
    item = put(engine, "st_1", "x")
    store.save(item, "fake/3", [unit(1, 0, 0)], "h", NOW)
    assert MemoryIndex(engine).remove("story", "st_1")
    assert store.models() == {}


def test_text_is_cut_into_overlapping_chunks() -> None:
    assert chunks("short", "A title") == ["A title\n\nshort"]
    words = " ".join(f"word{n}" for n in range(2000))
    parts = chunks(words, "")
    assert 1 < len(parts) <= MAX_CHUNKS and all(len(p) <= 1300 for p in parts)
    assert parts[0].split()[-1] in parts[1]  # they overlap: nothing is cut off at a seam


def test_mixed_sizes_zeros_or_a_naive_time_are_refused(store: VectorStore, engine: Engine) -> None:
    item = put(engine, "st_1", "x")
    with pytest.raises(ValueError, match="size"):  # one item's vectors are all one size
        store.save(item, "fake/3", [unit(1, 0, 0), [1.0, 0.0]], "h", NOW)
    with pytest.raises(ValueError, match="time zone"):
        store.save(item, "fake/3", [unit(1, 0, 0)], "h", datetime(2026, 1, 1))
    with pytest.raises(ValueError, match="zeros"):
        store.save(item, "fake/3", [[0.0, 0.0, 0.0]], "h", NOW)


def test_a_nan_vector_is_refused_and_a_query_with_no_direction_finds_nothing(
    store: VectorStore, engine: Engine
) -> None:
    """Review: one bad vector must never break every search for its model."""
    item = put(engine, "st_1", "x")
    with pytest.raises(ValueError, match="NaN"):
        store.save(item, "fake/3", [[math.nan, 1.0, 0.0]], "h", NOW)
    store.save(item, "fake/3", [unit(1, 0, 0)], "h", NOW)
    assert store.nearest([0.0, 0.0, 0.0], "fake/3") == []
    assert store.nearest([], "fake/3") == []


def test_blank_text_never_waits(store: VectorStore, engine: Engine) -> None:
    """Review: an item with nothing to embed would block the queue's front for good."""
    put(engine, "st_blank", "   ")
    real = put(engine, "st_real", "the rematch")
    assert [p.item_id for p in store.pending("fake/3")] == [real]
    assert chunks("", "") == [] and chunks("  \n ", "") == []


def test_the_same_model_at_a_new_size_re_embeds(store: VectorStore, engine: Engine) -> None:
    """Review: a model updated under its own name: its old vectors give way, never block."""
    first = put(engine, "st_1", "x")
    second = put(engine, "st_2", "y")
    store.save(first, "ollama/m", [unit(1, 0, 0)], "h", NOW)
    store.save(second, "ollama/m", [unit(1, 0)], "h", NOW)  # the new size
    assert [i for i, _ in store.nearest(unit(1, 0), "ollama/m")] == [second]
    assert first in {p.item_id for p in store.pending("ollama/m")}


def test_pending_stops_at_its_limit(store: VectorStore, engine: Engine) -> None:
    for n in range(5):
        put(engine, f"st_{n}", f"story {n}")
    assert len(store.pending("fake/3", limit=2)) == 2


def test_chunks_without_spaces_and_past_the_cap() -> None:
    from newsroom_memory.vectors import CHUNK_CHARS

    solid = chunks("x" * 3000, "")
    assert len(solid) == 3 and all(len(p) <= CHUNK_CHARS for p in solid)
    huge = chunks(" ".join(["word"] * 50_000), "")
    assert len(huge) == MAX_CHUNKS  # the tail past the cap isn't embedded


def test_without_sqlite_vec_it_says_so_plainly(tmp_path: object) -> None:
    from pathlib import Path

    import sqlalchemy

    engine = sqlalchemy.create_engine(f"sqlite:///{Path(str(tmp_path)) / 'plain.db'}")
    migrate(engine)  # no extension loaded: a Python that can't load them
    item = MemoryIndex(engine).put(MemoryItem(kind="story", ref="st_1", beat="mma", title="",
                                              text="x", as_of=NOW), NOW)  # fmt: skip
    with pytest.raises(RuntimeError, match="sqlite-vec"):
        VectorStore(engine).save(item, "fake/3", [unit(1, 0, 0)], "h", NOW)
    engine.dispose()
