"""Needs you beyond stories (ADR 0072): a connection whose structure changed, unreviewed."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from newsroom_core.connections import Connections
from newsroom_core.home import open_home
from newsroom_core.needs import needs
from newsroom_memory.beats import BeatRecords, BeatRow
from newsroom_schema.connection import Connection

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
CITY_HALL_SQL = Path(__file__).parents[3] / "beats/examples/city-hall/data/city-hall.sql"


def test_a_changed_connection_needs_the_owner_until_reviewed(tmp_path: Path) -> None:
    home = open_home(tmp_path / "home")
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.executescript(CITY_HALL_SQL.read_text())
    connections = Connections(home)
    connections.add(Connection(name="hall", kind="sqlite", path=str(tmp_path / "hall.db")), None,
                    NOW)  # fmt: skip
    connections.read_schema("hall", NOW)
    connections.set_sampling("hall", True, NOW)
    BeatRecords(home.engine).save(BeatRow("city-hall", {}, {}, [], ""), NOW)
    BeatRecords(home.engine).save(BeatRow("transit", {}, {}, [], ""), NOW)
    connections.attach("hall", "city-hall", NOW)
    assert needs(home) == []
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("ALTER TABLE members RENAME COLUMN ward TO district")
    connections.read_schema("hall", LATER)
    [need] = needs(home)
    assert (need.kind, need.title, need.detail) == ("schema_changed", "Schema changed: hall",
                                                     "Review 2 changes")  # fmt: skip
    assert need.href == "/settings/connection?name=hall" and need.at == LATER
    assert needs(home, beat="city-hall") == [need] and needs(home, beat="transit") == []
    assert needs(home, beat="no-such-beat") == []
    # Waiting since the oldest open change, whatever came after
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("ALTER TABLE votes DROP COLUMN result")
    connections.read_schema("hall", LATER.replace(day=5))
    [both] = needs(home)
    assert both.at == LATER and both.detail == "Review 3 changes"
    connections.review_changes("hall", LATER, connections.changes("hall")[0].id)
    assert needs(home) == []


def test_needs_are_oldest_first_across_connections(tmp_path: Path) -> None:
    home = open_home(tmp_path / "home")
    connections = Connections(home)
    for name, found in (("late", LATER), ("early", NOW)):
        path = tmp_path / f"{name}.db"
        with sqlite3.connect(path) as db:
            db.executescript(CITY_HALL_SQL.read_text())
        connections.add(Connection(name=name, kind="sqlite", path=str(path)), None, NOW)
        connections.read_schema(name, NOW)
        with sqlite3.connect(path) as db:
            db.execute("ALTER TABLE votes DROP COLUMN result")
        connections.read_schema(name, found)
    assert [n.connection for n in needs(home)] == ["early", "late"]
