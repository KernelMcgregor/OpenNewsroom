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


def test_each_read_of_a_structure_is_kept_and_the_newest_is_current(engine: Engine) -> None:
    from newsroom_memory.connections import SchemaRead, SchemaReads

    migrate(engine)
    reads = SchemaReads(engine)
    assert reads.latest("mma") is None
    reads.add(SchemaRead("mma", NOW, "aaa", {"tables": []}))
    reads.add(SchemaRead("mma", LATER, "bbb", {"tables": [{"name": "t"}]}))
    reads.add(SchemaRead("other", LATER, "ccc", {"tables": []}))
    latest = reads.latest("mma")
    assert latest is not None and latest.fingerprint == "bbb" and latest.taken == LATER


def test_a_policy_starts_closed_and_is_kept_by_name(engine: Engine) -> None:
    from newsroom_memory.connections import ConnectionPolicies, PolicyRow

    migrate(engine)
    policies = ConnectionPolicies(engine)
    assert policies.get("hall") == PolicyRow("hall")  # sampling off, nothing excluded
    chosen = PolicyRow("hall", True, ("member_votes",), ("members.email",), ("wards",), True)
    policies.save(chosen, NOW)
    assert policies.get("hall") == chosen
    policies.forget("hall")
    assert policies.get("hall") == PolicyRow("hall")


def test_only_the_newest_samples_are_kept(engine: Engine) -> None:
    from newsroom_memory.connections import ConnectionSamples, SampleRow

    migrate(engine)
    samples = ConnectionSamples(engine)
    assert samples.get("mma") is None
    samples.save(SampleRow("mma", NOW, {"fingerprint": "a", "columns": []}))
    samples.save(SampleRow("mma", LATER, {"fingerprint": "b", "columns": []}))
    kept = samples.get("mma")
    assert kept is not None and kept.taken == LATER and kept.samples["fingerprint"] == "b"
    samples.forget("mma")
    assert samples.get("mma") is None


def test_a_beats_access_is_kept_and_forgotten_with_its_connection(engine: Engine) -> None:
    from newsroom_memory.connections import AccessRow, BeatConnections

    migrate(engine)
    access = BeatConnections(engine)
    access.save(AccessRow("city-hall", "hall"), NOW)
    access.save(AccessRow("transit", "hall", ("votes", "members")), NOW)
    access.save(AccessRow("city-hall", "mma"), NOW)
    assert access.of_beat("city-hall") == [AccessRow("city-hall", "hall"),
                                           AccessRow("city-hall", "mma")]  # fmt: skip
    assert access.of_connection("hall")[1] == AccessRow("transit", "hall", ("members", "votes"))
    access.save(AccessRow("transit", "hall"), LATER)  # all again
    assert access.of_connection("hall")[1].tables is None
    assert access.remove("city-hall", "mma") and not access.remove("city-hall", "mma")
    access.forget_connection("hall")
    assert access.of_connection("hall") == [] and access.of_beat("city-hall") == []


def test_a_dictionary_save_from_an_older_read_is_refused(engine: Engine) -> None:
    from newsroom_memory.connections import ConnectionDictionaries

    migrate(engine)
    store = ConnectionDictionaries(engine)
    assert store.get("mma") is None
    assert store.save("mma", {"connection": "mma", "tables": []}, 0, NOW)
    assert not store.save("mma", {"connection": "mma", "tables": []}, 0, NOW)  # not new now
    kept = store.get("mma")
    assert kept is not None and kept[0] == 1 and kept[1]["version"] == 1
    assert store.save("mma", {"connection": "mma", "tables": [{"name": "t"}]}, 1, LATER)
    assert not store.save("mma", {"connection": "mma", "tables": []}, 1, LATER)  # stale
    kept = store.get("mma")
    assert kept is not None and kept[0] == 2 and kept[1]["tables"] == [{"name": "t"}]
    store.forget("mma")
    assert store.get("mma") is None


def test_a_structure_change_is_kept_open_until_reviewed(engine: Engine) -> None:
    """Schema drift (ADR 0072): each change found, newest first, open until reviewed."""
    from newsroom_memory.connections import StructureChanges

    migrate(engine)
    changes = StructureChanges(engine)
    changes.add("hall", NOW, "f1", "f2", {"removed_columns": ["votes.result"]})
    changes.add("hall", LATER, "f2", "f3", {"retyped_columns": ["votes.held_on"]})
    changes.add("other", NOW, "a", "b", {"added_tables": ["x"]})
    newest, oldest = changes.history("hall", open_only=True)
    assert newest.changes == {"retyped_columns": ["votes.held_on"]} and newest.found == LATER
    assert (oldest.before, oldest.after, oldest.reviewed) == ("f1", "f2", None)
    # Only what the owner saw: a change found after it stays open
    assert changes.review("hall", LATER, through=oldest.id) == 1
    [still] = changes.history("hall", open_only=True)
    assert still.id == newest.id
    assert changes.review("hall", LATER, through=newest.id) == 1
    assert changes.review("hall", LATER, through=newest.id) == 0
    assert changes.history("hall", open_only=True) == []
    assert [c.reviewed for c in changes.history("hall")] == [LATER, LATER]
    assert len(changes.history("other", open_only=True)) == 1  # another connection's stay open
    changes.forget("hall")
    assert changes.history("hall") == []
