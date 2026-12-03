"""What the nightly re-check suggests (ADR 0072), on both backends."""

from datetime import UTC, datetime

from sqlalchemy import Engine

from newsroom_memory.db import migrate
from newsroom_memory.suggestions import Suggestions

NOW = datetime(2026, 12, 3, 2, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 4, 2, 0, tzinfo=UTC)


def test_a_suggestion_waits_once_until_settled(engine: Engine) -> None:
    migrate(engine)
    kept = Suggestions(engine)
    q = "q_0123456789abcdef"
    assert kept.add("st_a", "correction", "hall", q, "h2", NOW, "its rows changed")
    assert not kept.add("st_a", "correction", "hall", q, "h3", LATER, "again")  # still open
    assert kept.add("st_b", "follow_up", "hall", q, "h2", LATER, "moved on")
    first, second = kept.open()
    assert (first.story_id, first.kind, first.found) == ("st_a", "correction", NOW)
    assert [s.story_id for s in kept.open("st_b")] == ["st_b"] and second.kind == "follow_up"
    assert kept.settle(first.id, "dismissed", LATER) and not kept.settle(first.id, "done", LATER)
    assert [s.story_id for s in kept.open()] == ["st_b"]
    # Settled: the same rows never come back; rows that change again do
    assert not kept.add("st_a", "correction", "hall", q, "h2", LATER, "again")
    assert kept.add("st_a", "correction", "hall", q, "h3", LATER, "changed again")


def test_when_each_connection_last_ran_is_kept(engine: Engine) -> None:
    migrate(engine)
    kept = Suggestions(engine)
    assert kept.last_ran("hall") is None
    kept.ran("hall", NOW)
    kept.ran("hall", LATER)
    assert kept.last_ran("hall") == LATER and kept.last_ran("other") is None


def test_rows_back_as_published_settle_it_and_a_removed_connection_takes_its_own(
    engine: Engine,
) -> None:
    migrate(engine)
    kept = Suggestions(engine)
    kept.add("st_a", "correction", "hall", "q_0123456789abcdef", "h2", NOW, "changed")
    kept.add("st_b", "correction", "other", "q_fedcba9876543210", "h2", NOW, "changed")
    kept.ran("hall", NOW)
    assert kept.settle_unchanged("st_a", "q_0123456789abcdef", LATER) == 1
    assert [s.story_id for s in kept.open()] == ["st_b"]
    kept.forget_connection("hall")
    assert kept.last_ran("hall") is None and [s.connection for s in kept.open()] == ["other"]
