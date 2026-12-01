"""Beat rows keep each beat's configuration, on both backends."""

from datetime import UTC, datetime

from sqlalchemy import Engine

from newsroom_memory.beats import BeatRecords, BeatRow
from newsroom_memory.db import migrate

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
LATER = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)


def row(slug: str, style: str = "Short sentences.") -> BeatRow:
    return BeatRow(
        slug=slug,
        beat={"beat": slug, "name": slug.title(), "schedule": "0 * * * *"},
        sources={"x_watchlist": [{"handle": "@a", "trust": "high"}]},
        entities=[{"id": "person/a", "name": "A"}],
        style=style,
        news="Votes are news.",
        templates={"brief": "One paragraph."},
        profile={"name_pitch": {"state": "confirmed"}},
        imported_from="/beats/x",
    )


def test_a_beat_round_trips(engine: Engine) -> None:
    migrate(engine)
    records = BeatRecords(engine)
    records.save(row("city-hall"), NOW)
    assert records.get("city-hall") == row("city-hall")
    assert records.get("nope") is None


def test_saving_again_replaces_the_configuration(engine: Engine) -> None:
    migrate(engine)
    records = BeatRecords(engine)
    records.save(row("city-hall"), NOW)
    records.save(row("city-hall", style="Long sentences."), LATER)
    stored = records.get("city-hall")
    assert stored is not None and stored.style == "Long sentences."
    assert records.slugs() == ["city-hall"]


def test_beats_list_oldest_first_and_can_be_removed(engine: Engine) -> None:
    migrate(engine)
    records = BeatRecords(engine)
    records.save(row("transit"), LATER)
    records.save(row("city-hall"), NOW)
    assert records.slugs() == ["city-hall", "transit"]
    assert records.remove("transit") and not records.remove("transit")
    assert records.slugs() == ["city-hall"]
    assert records.slugs(removed=True) == ["city-hall", "transit"]  # remembered as removed
    assert records.get("transit") is None
    records.save(row("transit"), LATER)  # saving it again brings it back
    assert records.slugs() == ["city-hall", "transit"]


def test_a_beat_row_says_when_it_was_last_changed(engine: Engine) -> None:
    migrate(engine)
    records = BeatRecords(engine)
    records.save(row("city-hall"), NOW)
    assert records.get("city-hall").updated == NOW  # type: ignore[union-attr]
    records.save(row("city-hall", style="Long sentences."), LATER)
    assert records.get("city-hall").updated == LATER  # type: ignore[union-attr]
