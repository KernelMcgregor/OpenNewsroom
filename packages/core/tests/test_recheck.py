"""The nightly re-check of published claims (ADR 0072): off unless turned on, once a day, a
changed answer under a published story suggested to a person, a model's output never."""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from newsroom_core.connections import Connections
from newsroom_core.home import Home, open_home
from newsroom_core.queries import BeatQueries
from newsroom_core.recheck import recheck, recheck_due
from newsroom_core.storyfile import load_story
from newsroom_memory.beats import BeatRecords, BeatRow
from newsroom_memory.ledger import StoryLedger
from newsroom_memory.suggestions import Suggestions
from newsroom_schema.connection import Connection

NOW = datetime(2026, 12, 3, 2, 0, tzinfo=UTC)
NIGHT = NOW + timedelta(days=1)
REPO = Path(__file__).parents[3]
CITY_HALL_SQL = REPO / "beats/examples/city-hall/data/city-hall.sql"
EXAMPLE = REPO / "packages/schema/examples/transit-budget-vote-delayed.md"
WARD = "SELECT m.name, m.ward FROM members m WHERE m.name = 'Maria Alvarez'"


@pytest.fixture
def home(tmp_path: Path) -> Home:
    home = open_home(tmp_path / "home")
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.executescript(CITY_HALL_SQL.read_text())
    connections = Connections(home)
    connections.add(Connection(name="hall", kind="sqlite", path=str(tmp_path / "hall.db")), None,
                    NOW)  # fmt: skip
    connections.read_schema("hall", NOW)
    connections.set_sampling("hall", True, NOW)
    BeatRecords(home.engine).save(BeatRow("city-hall", {}, {}, [], ""), NOW)
    connections.attach("hall", "city-hall", NOW)
    return home


def _published(home: Home, sql: str, story_id: str = "st_01HZY0K9QX8T2Q4A5B6C7D8E9F") -> str:
    answer = BeatQueries(home, "city-hall").ask("hall", sql, NOW).answer
    story = load_story(EXAMPLE)
    front = story.frontmatter.model_copy(update={
        "id": story_id, "beat": "city-hall", "status": "published", "created": NOW,
        "queries": [answer]})  # fmt: skip
    StoryLedger(home.engine).save(front, story.body)
    return answer.id


def test_a_changed_answer_under_a_published_story_is_suggested_once(
    home: Home, tmp_path: Path
) -> None:
    ref = _published(home, WARD)
    assert recheck(home, "hall", NIGHT) == []  # unchanged: nothing to suggest
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("UPDATE members SET ward = 4 WHERE name = 'Maria Alvarez'")
    [said] = recheck(home, "hall", NIGHT)
    assert "suggests 1 correction" in said
    [suggestion] = Suggestions(home.engine).open()
    assert (suggestion.kind, suggestion.query) == ("correction", ref)
    assert "Alvarez" not in suggestion.detail and "4" not in suggestion.detail.split(ref)[1]
    assert recheck(home, "hall", NIGHT) == []  # still open: not said twice
    Suggestions(home.engine).settle(suggestion.id, "dismissed", NIGHT)
    assert recheck(home, "hall", NIGHT) == []  # settled: the same rows never come back


def test_changing_state_is_a_follow_up_and_a_models_output_is_ignored(
    home: Home, tmp_path: Path
) -> None:
    connections = Connections(home)
    _published(home, WARD)
    connections.describe("hall", "members", NOW, kind="state", description="who sits now")
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("UPDATE members SET ward = 4 WHERE name = 'Maria Alvarez'")
    recheck(home, "hall", NIGHT)
    assert [s.kind for s in Suggestions(home.engine).open()] == ["follow_up"]
    Suggestions(home.engine).settle(Suggestions(home.engine).open()[0].id, "done", NIGHT)
    connections.describe("hall", "members", NOW, kind="model_output",
                         description="a model's guess")  # fmt: skip
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("UPDATE members SET ward = 5 WHERE name = 'Maria Alvarez'")
    recheck(home, "hall", NIGHT)
    assert Suggestions(home.engine).open() == []  # never a fact: a newer run changes nothing


def test_off_unless_turned_on_and_once_a_day(home: Home, tmp_path: Path) -> None:
    connections = Connections(home)
    _published(home, WARD)
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("UPDATE members SET ward = 4 WHERE name = 'Maria Alvarez'")
    assert recheck_due(home, NIGHT) == [] and Suggestions(home.engine).open() == []  # off
    assert connections.set_recheck("hall", True, NOW).recheck is True
    # An edit of the connection that doesn't say keeps it on
    connections.add(Connection(name="hall", kind="sqlite", path=str(tmp_path / "hall.db")), None,
                    NOW)  # fmt: skip
    assert connections.get("hall").recheck is True
    assert len(recheck_due(home, NIGHT)) == 1 and len(Suggestions(home.engine).open()) == 1
    assert Suggestions(home.engine).last_ran("hall") == NIGHT
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("UPDATE members SET ward = 6 WHERE name = 'Maria Alvarez'")
    assert recheck_due(home, NIGHT + timedelta(hours=2)) == []  # ran today already
    connections.set_recheck("hall", False, NOW)
    assert recheck_due(home, NIGHT + timedelta(days=1)) == []


def test_an_old_story_and_one_whose_answer_cant_be_read_are_said_never_suggested(
    home: Home, tmp_path: Path
) -> None:
    _published(home, WARD)
    assert recheck(home, "hall", NOW + timedelta(days=40)) == []  # older than a month
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("ALTER TABLE members RENAME COLUMN ward TO district")
    [said] = recheck(home, "hall", NIGHT)
    assert said == "hall: 1 published answer(s) couldn't be read again"
    assert Suggestions(home.engine).open() == []


def test_a_drafted_kind_never_drops_a_correction(home: Home, tmp_path: Path) -> None:
    """Only the owner's confirmed kind counts: a model's guess of model output doesn't."""
    from newsroom_connectors.dictionary import merge_draft
    from newsroom_schema.dictionary import Dictionary, TableMeaning

    _published(home, WARD)
    draft = Dictionary(connection="hall", version=0, tables=[TableMeaning(
        name="members", state="inferred", kind="model_output", columns=[])])  # fmt: skip
    Connections(home).change_dictionary("hall", lambda d: merge_draft(d, draft, True), NOW)
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("UPDATE members SET ward = 4 WHERE name = 'Maria Alvarez'")
    recheck(home, "hall", NIGHT)
    assert [s.kind for s in Suggestions(home.engine).open()] == ["correction"]


def test_a_story_drafted_long_ago_and_published_lately_is_read_again(
    home: Home, tmp_path: Path
) -> None:
    from newsroom_schema.story import ChannelState

    _published(home, WARD)
    ledger = StoryLedger(home.engine)
    row = ledger.recent(["published"])[0]
    went_out = {"site_markdown": ChannelState(status="published", published_at=NOW)}
    front = row.frontmatter.model_copy(
        update={"created": NOW - timedelta(days=60), "channels": went_out}
    )
    ledger.save(front, row.body)
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("UPDATE members SET ward = 4 WHERE name = 'Maria Alvarez'")
    recheck(home, "hall", NIGHT)
    assert len(Suggestions(home.engine).open()) == 1


def test_rows_back_as_published_close_the_suggestion(home: Home, tmp_path: Path) -> None:
    _published(home, WARD)
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("UPDATE members SET ward = 4 WHERE name = 'Maria Alvarez'")
    recheck(home, "hall", NIGHT)
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("UPDATE members SET ward = 3 WHERE name = 'Maria Alvarez'")
    recheck(home, "hall", NIGHT + timedelta(days=1))
    assert Suggestions(home.engine).open() == []


def test_a_failed_run_waits_a_day_and_a_manual_one_waits_for_the_sweeps(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    from newsroom_core import recheck as module

    Connections(home).set_recheck("hall", True, NOW)

    def broken(*args: object) -> list[str]:
        raise RuntimeError("boom")

    monkeypatch.setattr(module, "recheck", broken)
    assert recheck_due(home, NIGHT) == ["hall: the nightly re-check failed (RuntimeError)"]
    assert recheck_due(home, NIGHT + timedelta(hours=1)) == []  # not at every sweep
    with module._newsroom_lock(home) as held:
        assert held and module.recheck_now(home, "hall", NIGHT) is None


def test_removing_a_connection_forgets_its_rechecks(home: Home) -> None:
    Suggestions(home.engine).ran("hall", NOW)
    Connections(home).remove("hall")
    assert Suggestions(home.engine).last_ran("hall") is None
