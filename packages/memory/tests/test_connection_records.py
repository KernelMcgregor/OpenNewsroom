"""Database connection rows keep each connection's settings, on both backends (ADR 0068)."""

from datetime import UTC, datetime

from sqlalchemy import Engine

from newsroom_memory.connections import ConnectionRecords, ConnectionRow
from newsroom_memory.db import migrate

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)


def test_a_connection_round_trips_and_is_replaced(engine: Engine) -> None:
    migrate(engine)
    records = ConnectionRecords(engine)
    first = ConnectionRow("mma", "postgres", {"host": "db.example", "database": "mma"})
    records.save(first, NOW)
    assert records.get("mma") == first and records.get("nope") is None
    records.save(
        ConnectionRow("mma", "postgres", {"host": "db2.example", "database": "mma"}), LATER
    )
    stored = records.get("mma")
    assert stored is not None and stored.settings["host"] == "db2.example"
    assert stored.updated == LATER


def test_connections_list_oldest_first_and_can_be_removed(engine: Engine) -> None:
    migrate(engine)
    records = ConnectionRecords(engine)
    records.save(ConnectionRow("b", "sqlite", {"path": "/b.db"}), LATER)
    records.save(ConnectionRow("a", "sqlite", {"path": "/a.db"}), NOW)
    assert records.names() == ["a", "b"]
    assert records.remove("a") and not records.remove("a")
    assert records.names() == ["b"] and records.get("a") is None
    records.save(ConnectionRow("a", "sqlite", {"path": "/a.db"}), LATER)  # back again
    assert records.get("a") is not None
