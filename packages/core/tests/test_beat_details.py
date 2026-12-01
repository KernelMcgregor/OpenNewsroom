"""The rest of a beat, read back and changed later (ADR 0067): its name and description, what
counts as news, its sources, entities and budgets. Every pack check and the data check before
anything is stored; nothing the page doesn't edit is touched."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from newsroom_core.beat_details import Details, change_details, details
from newsroom_core.beatpack import BeatPackError
from newsroom_core.beats import BeatLibrary, StaleBeat
from newsroom_core.home import Home, open_home
from newsroom_memory.beats import BeatRecords

REPO = Path(__file__).parents[3]
CITY_HALL = REPO / "beats" / "examples" / "city-hall"
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
LATER = NOW + timedelta(hours=1)


@pytest.fixture
def home(tmp_path: Path) -> Home:
    return open_home(tmp_path / "home")


@pytest.fixture
def library(home: Home) -> BeatLibrary:
    library = BeatLibrary(home)
    library.import_folder(CITY_HALL, NOW)
    return library


def test_the_beats_details_are_read_as_its_files_hold_them(library: BeatLibrary) -> None:
    shown = details(library, "city-hall")
    pack = library.get("city-hall")
    assert shown.name == "City Hall" and shown.description == (pack.beat.description or "")
    assert shown.news == pack.news
    assert [w["handle"] for w in shown.sources["x_watchlist"]] == [
        w.handle for w in pack.sources.x_watchlist or []
    ]
    assert "x_fixture" not in shown.sources  # a file, not something the page edits
    assert [e["id"] for e in shown.entities] == [e.id for e in pack.entities]
    assert shown.budget == {"x_reads_per_day": 1500, "llm_usd_per_day": 5, "searches_per_day": 20}
    assert shown.updated == NOW


def test_a_change_is_stored_and_nothing_else_touched(library: BeatLibrary) -> None:
    before = library.get("city-hall")
    shown = details(library, "city-hall")
    watch = [*shown.sources["x_watchlist"], {"handle": "@newclerk", "trust": "high"}]
    changed = Details(
        name="City Hall Desk",
        description="The council and the mayor.",
        news=shown.news + "\n- A resignation is news.\n",
        sources={**shown.sources, "x_watchlist": watch, "search_seeds": ["city council vote"]},
        entities=shown.entities,
        budget={**shown.budget, "searches_per_day": 5},
    )
    after, news_changed = change_details(library, "city-hall", changed, LATER, shown.updated)
    assert news_changed
    pack = library.get("city-hall")
    assert (
        pack.beat.name == "City Hall Desk" and pack.beat.description == "The council and the mayor."
    )
    assert (
        pack.sources.x_watchlist and pack.sources.x_watchlist[-1].trust == "high"
    )  # yours: as set
    assert pack.sources.x_fixture == before.sources.x_fixture  # kept
    assert pack.beat.budget.searches_per_day == 5
    assert "A resignation is news." in pack.news
    # The settings and the style are as they were.
    assert pack.style == before.style and pack.beat.schedule == before.beat.schedule
    assert pack.beat.data_connector == before.beat.data_connector
    assert after.updated == LATER


def test_an_entitys_link_to_its_fact_row_travels_with_it(library: BeatLibrary) -> None:
    """Renaming an entity, even its id, keeps its row in the beat's data."""
    keyed = next(e for e in library.get("city-hall").entities if e.data_key is not None)
    shown = details(library, "city-hall")
    renamed = [{**e, "id": f"{keyed.id}-renamed"} if e["id"] == keyed.id else e
               for e in shown.entities]  # fmt: skip
    new = {"id": "person/new-clerk", "name": "Pat Newclerk"}
    change_details(
        library, "city-hall", _with(shown, entities=[*renamed, new]), LATER, shown.updated
    )
    after = {e.id: e.data_key for e in library.get("city-hall").entities}
    assert after[f"{keyed.id}-renamed"] == keyed.data_key
    assert after["person/new-clerk"] is None


def test_saving_the_details_as_read_changes_nothing(library: BeatLibrary, home: Home) -> None:
    before = BeatRecords(home.engine).get("city-hall")
    shown = details(library, "city-hall")
    _, news_changed = change_details(library, "city-hall", _with(shown), LATER, shown.updated)
    after = BeatRecords(home.engine).get("city-hall")
    assert not news_changed and after == before


def test_a_change_that_fails_a_check_stores_nothing(library: BeatLibrary, home: Home) -> None:
    before = BeatRecords(home.engine).get("city-hall")
    shown = details(library, "city-hall")
    clash = [*shown.entities, {"id": "person/other", "name": "Other", "aliases": [
        shown.entities[0]["name"]]}]  # fmt: skip
    for bad in (
        _with(shown, name=""),
        _with(shown, entities=clash),  # an alias that names another entity
        _with(
            shown, sources={**shown.sources, "x_watchlist": [{"handle": "nope", "trust": "high"}]}
        ),
        _with(shown, budget={"x_reads_per_day": -1, "llm_usd_per_day": 5}),
    ):
        with pytest.raises(BeatPackError):
            change_details(library, "city-hall", bad, LATER, shown.updated)
    assert BeatRecords(home.engine).get("city-hall") == before


def test_a_change_runs_the_beats_data_check(library: BeatLibrary) -> None:
    """docs/memory.md: every change goes through `newsroom beat validate` before saving."""
    (library.files("city-hall") / "data" / "votes.csv").write_text("no id column\n1\n")
    shown = details(library, "city-hall")
    with pytest.raises(BeatPackError, match="votes"):
        change_details(library, "city-hall", _with(shown, name="Renamed"), LATER, shown.updated)


def test_a_change_on_an_old_read_is_refused(library: BeatLibrary) -> None:
    shown = details(library, "city-hall")
    change_details(library, "city-hall", _with(shown, name="First"), LATER, shown.updated)
    with pytest.raises(StaleBeat):
        change_details(library, "city-hall", _with(shown, name="Second"),
                       LATER + timedelta(hours=1), shown.updated)  # fmt: skip
    assert library.get("city-hall").beat.name == "First"


def test_the_profile_and_import_are_kept(library: BeatLibrary, home: Home) -> None:
    profile = {"settings": {"voice": "wire"}}
    library.save(library.source("city-hall"), LATER, profile=profile, imported_from="/packs/ch")
    shown = details(library, "city-hall")
    change_details(library, "city-hall", _with(shown, name="Renamed"),
                   LATER + timedelta(hours=1), shown.updated)  # fmt: skip
    row = BeatRecords(home.engine).get("city-hall")
    assert row is not None and row.profile == profile and row.imported_from == "/packs/ch"


def _with(shown: Details, **changes: Any) -> Details:
    base = Details(shown.name, shown.description, shown.news, shown.sources, shown.entities,
                   shown.budget)  # fmt: skip
    return replace(base, **changes)


def test_whitespace_alone_isnt_a_change_to_news(library: BeatLibrary) -> None:
    shown = details(library, "city-hall")
    _, news_changed = change_details(library, "city-hall", _with(shown, news=shown.news + "\n\n"),
                                     LATER, shown.updated)  # fmt: skip
    assert not news_changed and library.get("city-hall").news == shown.news


def test_a_stale_save_is_said_to_be_stale_before_any_other_problem(library: BeatLibrary) -> None:
    shown = details(library, "city-hall")
    change_details(library, "city-hall", _with(shown, name="First"), LATER, shown.updated)
    with pytest.raises(StaleBeat):
        change_details(library, "city-hall", _with(shown, name=""), LATER, shown.updated)


def test_a_link_to_a_row_the_data_doesnt_have_is_refused(library: BeatLibrary) -> None:
    shown = details(library, "city-hall")
    wrong = [{**e, "data_key": "no-such-row"} if e.get("data_key") is not None else e
             for e in shown.entities]  # fmt: skip
    with pytest.raises(BeatPackError, match="no-such-row"):
        change_details(library, "city-hall", _with(shown, entities=wrong), LATER, shown.updated)
