"""Database connections (docs/memory.md Part 3, ADR 0068): made once for the newsroom, their
settings in the database and their secret in the home's private settings.env, read-only by
contract, and tested before they're trusted."""

import os
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from newsroom_connectors.sql.runners import PostgresRunner, SqliteRunner
from newsroom_core.connections import ConnectionProblem, Connections, read_only_role_sql
from newsroom_core.home import Home, open_home
from newsroom_core.settings import KNOWN, read_settings
from newsroom_memory.connections import ConnectionRecords
from newsroom_schema.connection import Connection

LATER = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in [*KNOWN, *(k for k in os.environ if k.startswith("NEWSROOM_DB_"))]:
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def home(tmp_path: Path) -> Home:
    return open_home(tmp_path / "home")


@pytest.fixture
def mma(tmp_path: Path) -> Path:
    path = tmp_path / "mma.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE fighters (id INTEGER PRIMARY KEY, name TEXT)")
        db.execute("CREATE TABLE bouts (id INTEGER PRIMARY KEY, winner INT)")
    return path


def test_a_sqlite_connection_is_kept_and_tested(home: Home, mma: Path) -> None:
    connections = Connections(home)
    connections.add(Connection(name="mma", kind="sqlite", path=str(mma)), None, NOW)
    assert connections.names() == ["mma"]
    assert connections.get("mma").path == str(mma)
    check = connections.test("mma")
    assert check.ok and check.problems == [] and check.tables == ["bouts", "fighters"]
    assert isinstance(connections.runner("mma"), SqliteRunner)


def test_a_relative_sqlite_path_is_kept_whole_and_a_missing_file_refused(
    home: Home, mma: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(mma.parent)
    connections = Connections(home)
    connections.add(Connection(name="mma", kind="sqlite", path="mma.db"), None, NOW)
    assert connections.get("mma").path == str(mma.resolve())
    with pytest.raises(ConnectionProblem, match="no database file"):
        connections.add(Connection(name="gone", kind="sqlite", path="gone.db"), None, NOW)
    assert not (mma.parent / "gone.db").exists()


def test_a_postgres_connection_keeps_its_password_out_of_the_database(home: Home) -> None:
    connections = Connections(home)
    settings = Connection(name="ufc", kind="postgres", host="db.example", database="ufc",
                          user="reader", secret="password")  # fmt: skip
    connections.add(settings, "hunter2-long", NOW)
    row = ConnectionRecords(home.engine).get("ufc")
    assert row is not None and "hunter2" not in str(row.settings)
    assert read_settings(home.root)["NEWSROOM_DB_UFC_PASSWORD"] == "hunter2-long"
    assert "NEWSROOM_DB_UFC_PASSWORD" not in os.environ
    assert isinstance(connections.runner("ufc"), PostgresRunner)


@pytest.mark.parametrize(
    ("settings", "why"),
    [
        (Connection(name="a", kind="postgres", host="h", user="u", secret="password"), "database"),
        (Connection(name="a", kind="postgres", database="d", user="u", secret="password"), "host"),
        (Connection(name="a", kind="postgres", host="h", database="d", secret="password"), "user"),
        (Connection(name="a", kind="sqlite"), "path"),
        (Connection(name="a", kind="sqlite", path="/x.db", host="h"), "only a path"),
        (Connection(name="a", kind="postgres", secret="url", host="h"), "the URL holds"),
    ],
)
def test_a_connection_missing_what_its_kind_needs_is_refused(
    home: Home, settings: Connection, why: str
) -> None:
    with pytest.raises(ConnectionProblem, match=why):
        Connections(home).add(settings, "x", NOW)
    assert Connections(home).names() == []


def test_a_postgres_secret_is_asked_for_when_its_kind_needs_one(home: Home) -> None:
    by_url = Connection(name="u", kind="postgres", secret="url")
    with pytest.raises(ConnectionProblem, match="URL"):
        Connections(home).add(by_url, None, NOW)
    with pytest.raises(ConnectionProblem, match="postgres"):
        Connections(home).add(by_url, "mysql://x", NOW)


def test_removing_a_connection_forgets_its_secret(home: Home) -> None:
    connections = Connections(home)
    connections.add(Connection(name="u", kind="postgres", secret="url"),
                    "postgresql://reader:pw-long@db/x", NOW)  # fmt: skip
    assert connections.remove("u") and not connections.remove("u")
    assert "NEWSROOM_DB_U_URL" not in read_settings(home.root)
    with pytest.raises(ConnectionProblem, match="no connection"):
        connections.get("u")


def test_a_failed_test_says_why_without_the_password(home: Home) -> None:
    connections = Connections(home)
    connections.add(Connection(name="down", kind="postgres", host="nowhere.invalid",
                               database="x", user="reader", secret="password"),
                    "secret-pw-123", NOW)  # fmt: skip
    check = connections.test("down", timeout_seconds=2)
    assert not check.ok and check.problems
    assert "secret-pw-123" not in " ".join(check.problems)


def test_the_read_only_role_sql_grants_only_select() -> None:
    sql = read_only_role_sql(Connection(name="ufc", kind="postgres", host="h", database="ufc",
                                        user="newsroom_reader", secret="password"))  # fmt: skip
    assert 'CREATE ROLE "newsroom_reader"' in sql and "GRANT SELECT" in sql
    assert "INSERT" not in sql and "UPDATE" not in sql
    assert "PASSWORD '" not in sql and "\\password" in sql  # never a guessable one to paste
    reserved_names = Connection(
        name="x", kind="postgres", host="h", database="order", user="user", secret="password"
    )
    reserved = read_only_role_sql(reserved_names)
    assert 'CREATE ROLE "user" LOGIN' in reserved and 'DATABASE "order"' in reserved
    odd = read_only_role_sql(Connection(name="x", kind="postgres", host="h", database="My DB",
                                        user='r"; DROP ROLE x; --', secret="password"))  # fmt: skip
    assert 'GRANT CONNECT ON DATABASE "My DB"' in odd
    assert 'CREATE ROLE "r""; DROP ROLE x; --" LOGIN' in odd


@pytest.fixture
def postgres() -> Iterator[str]:
    url = os.environ.get("TEST_DATABASE_URL", "")
    assert url, "TEST_DATABASE_URL must point at a throwaway Postgres database"
    import psycopg

    with psycopg.connect(url, autocommit=True) as db:
        db.execute("DROP SCHEMA IF EXISTS conn_test CASCADE")
        db.execute("CREATE SCHEMA conn_test")
        db.execute("CREATE TABLE conn_test.fighters (id int)")
    yield url
    with psycopg.connect(url, autocommit=True) as db:
        db.execute("DROP SCHEMA IF EXISTS conn_test CASCADE")


@pytest.mark.postgres
def test_a_postgres_test_lists_what_it_sees_and_says_it_could_write(
    home: Home, postgres: str
) -> None:
    connections = Connections(home)
    connections.add(Connection(name="pg", kind="postgres", secret="url"), postgres, NOW)
    check = connections.test("pg")
    assert "conn_test.fighters" in check.tables
    assert not check.ok and any("superuser" in p for p in check.problems)  # the test login is


def test_a_secret_from_the_environment_is_noted_and_never_shown(
    home: Home, mma: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connections = Connections(home)
    connections.add(Connection(name="down", kind="postgres", host="nowhere.invalid",
                               database="x", user="reader", secret="password"),
                    "saved-pw-1234", NOW)  # fmt: skip
    monkeypatch.setenv("NEWSROOM_DB_DOWN_PASSWORD", "env-pw-5678")
    check = connections.test("down", timeout_seconds=2)
    assert any("environment" in note for note in check.notes)
    assert "env-pw-5678" not in " ".join(check.problems + check.notes)


def test_saving_again_without_a_secret_keeps_the_saved_one(home: Home) -> None:
    connections = Connections(home)
    settings = Connection(name="ufc", kind="postgres", host="db.example", database="ufc",
                          user="reader", secret="password")  # fmt: skip
    connections.add(settings, "kept-password-1", NOW)
    connections.add(settings.model_copy(update={"database": "ufc2"}), None, NOW)
    assert read_settings(home.root)["NEWSROOM_DB_UFC_PASSWORD"] == "kept-password-1"
    connections.add(settings, "", NOW)  # cleared on purpose
    assert "NEWSROOM_DB_UFC_PASSWORD" not in read_settings(home.root)


def test_a_saved_password_goes_only_where_it_went_before(home: Home) -> None:
    connections = Connections(home)
    settings = Connection(name="ufc", kind="postgres", host="db.example", database="ufc",
                          user="reader", secret="password")  # fmt: skip
    connections.add(settings, "kept-password-1", NOW)
    with pytest.raises(ConnectionProblem, match="give the password again"):
        connections.add(settings.model_copy(update={"host": "elsewhere.example"}), None, NOW)
    assert connections.get("ufc").host == "db.example"
    connections.add(settings.model_copy(update={"host": "elsewhere.example"}), "new-pw-22", NOW)
    assert read_settings(home.root)["NEWSROOM_DB_UFC_PASSWORD"] == "new-pw-22"


def test_saving_again_never_copies_a_secret_from_the_environment(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    connections = Connections(home)
    settings = Connection(name="ufc", kind="postgres", host="db.example", database="ufc",
                          user="reader", secret="password")  # fmt: skip
    connections.add(settings, "", NOW)  # none saved
    monkeypatch.setenv("NEWSROOM_DB_UFC_PASSWORD", "from-the-environment")
    connections.add(settings.model_copy(update={"database": "ufc2"}), None, NOW)
    assert "NEWSROOM_DB_UFC_PASSWORD" not in read_settings(home.root)


def test_saving_a_url_connection_again_keeps_its_url(home: Home) -> None:
    connections = Connections(home)
    url = Connection(name="pg", kind="postgres", secret="url")
    connections.add(url, "postgresql://reader:pw-long@db.example/x", NOW)
    connections.add(url, None, NOW)
    assert (
        read_settings(home.root)["NEWSROOM_DB_PG_URL"] == "postgresql://reader:pw-long@db.example/x"
    )


CITY_HALL_SQL = (Path(__file__).parents[3] / "beats" / "examples" / "city-hall" / "data"
                 / "city-hall.sql")  # fmt: skip


def test_a_connections_structure_is_read_kept_and_compared(home: Home, tmp_path: Path) -> None:
    """ADR 0069: each read is kept with its fingerprint; the next says what changed."""
    path = tmp_path / "hall.db"
    with sqlite3.connect(path) as db:
        db.executescript(CITY_HALL_SQL.read_text())
    connections = Connections(home)
    connections.add(Connection(name="hall", kind="sqlite", path=str(path)), None, NOW)
    first = connections.read_schema("hall", NOW)
    assert first.changes is None  # nothing to compare with yet
    assert {t.name for t in first.schema.tables} >= {"members", "votes", "member_votes"}
    same = connections.read_schema("hall", NOW)
    assert same.changes is not None and not same.changes
    assert same.fingerprint == first.fingerprint
    with sqlite3.connect(path) as db:
        db.execute("ALTER TABLE members ADD COLUMN phone TEXT")
    changed = connections.read_schema("hall", NOW)
    assert changed.changes is not None and changed.changes.added_columns == ["members.phone"]
    assert connections.schema("hall") == changed.schema  # the newest read, kept


def test_a_connection_that_cant_be_read_says_why(home: Home, tmp_path: Path) -> None:
    path = tmp_path / "gone.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE t (a int)")
    connections = Connections(home)
    connections.add(Connection(name="gone", kind="sqlite", path=str(path)), None, NOW)
    path.unlink()
    with pytest.raises(ConnectionProblem, match="no database file"):
        connections.read_schema("gone", NOW)
    assert connections.schema("gone") is None


def test_looking_doesnt_move_the_baseline_and_removing_forgets_the_history(
    home: Home, tmp_path: Path
) -> None:
    path = tmp_path / "hall.db"
    with sqlite3.connect(path) as db:
        db.executescript(CITY_HALL_SQL.read_text())
    connections = Connections(home)
    connections.add(Connection(name="hall", kind="sqlite", path=str(path)), None, NOW)
    connections.read_schema("hall", NOW)
    with sqlite3.connect(path) as db:
        db.execute("ALTER TABLE members ADD COLUMN phone TEXT")
    looked = connections.read_schema("hall", NOW, keep=False)
    assert looked.changes is not None and looked.changes.added_columns == ["members.phone"]
    checked = connections.read_schema("hall", NOW)  # still sees the change
    assert checked.changes is not None and checked.changes.added_columns == ["members.phone"]
    connections.remove("hall")
    connections.add(Connection(name="hall", kind="sqlite", path=str(path)), None, NOW)
    assert connections.schema("hall") is None
    assert connections.read_schema("hall", NOW).changes is None  # a first read again


def test_a_check_keeps_a_read_only_when_the_structure_changed(home: Home, tmp_path: Path) -> None:
    from newsroom_memory.connections import SchemaReads

    path = tmp_path / "hall.db"
    with sqlite3.connect(path) as db:
        db.executescript(CITY_HALL_SQL.read_text())
    connections = Connections(home)
    connections.add(Connection(name="hall", kind="sqlite", path=str(path)), None, NOW)
    first = connections.read_schema("hall", NOW)
    connections.read_schema("hall", NOW.replace(hour=13))
    latest = SchemaReads(home.engine).latest("hall")
    assert latest is not None and latest.taken == NOW and latest.fingerprint == first.fingerprint


@pytest.fixture
def hall(home: Home, tmp_path: Path) -> Connections:
    path = tmp_path / "hall.db"
    with sqlite3.connect(path) as db:
        db.executescript(CITY_HALL_SQL.read_text())
    connections = Connections(home)
    connections.add(Connection(name="hall", kind="sqlite", path=str(path)), None, NOW)
    connections.read_schema("hall", NOW)
    return connections


def test_nothing_is_read_until_sampling_is_turned_on(hall: Connections) -> None:
    from newsroom_connectors.sql.checker import UnsafeQuery, check_query

    usage = hall.usage("hall")
    assert not usage.policy.sampling and usage.usable == {}
    assert any("turn on sampling" in note.lower() for note in usage.notes)
    with pytest.raises(UnsafeQuery, match="turn on sampling"):
        hall.runner("hall").run(check_query("SELECT name FROM members", "sqlite"))
    hall.set_sampling("hall", True, NOW)
    assert hall.runner("hall").run(check_query("SELECT name FROM members", "sqlite")).rows


def test_choices_are_kept_and_enforced(hall: Connections) -> None:
    from newsroom_connectors.sql.checker import UnsafeQuery, check_query

    hall.set_sampling("hall", True, NOW)
    hall.switch_column("hall", "members.email", False, NOW)
    hall.exclude_table("hall", "member_votes", NOW)
    usage = hall.usage("hall")
    assert "email" not in usage.usable["members"] and "member_votes" not in usage.usable
    assert usage.broken_joins == ["members and votes can no longer be joined through member_votes"]
    runner = hall.runner("hall")
    for sql in ("SELECT email FROM members", "SELECT count(*) FROM member_votes"):
        with pytest.raises(UnsafeQuery):
            runner.run(check_query(sql, "sqlite"))
    hall.include_table("hall", "member_votes", NOW)
    hall.switch_column("hall", "members.email", True, NOW)
    assert "member_votes" in hall.usage("hall").usable


def test_an_unknown_name_is_refused(hall: Connections) -> None:
    with pytest.raises(ConnectionProblem, match="no table"):
        hall.exclude_table("hall", "nope", NOW)
    with pytest.raises(ConnectionProblem, match="no column"):
        hall.switch_column("hall", "members.nope", False, NOW)


def test_names_found_after_sampling_wait_for_review_and_choices_outlive_changes(
    hall: Connections, tmp_path: Path
) -> None:
    hall.set_sampling("hall", True, NOW)
    hall.switch_column("hall", "members.email", False, NOW)
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("ALTER TABLE members ADD COLUMN phone TEXT")
        db.execute("CREATE TABLE wards (id INTEGER PRIMARY KEY)")
    hall.read_schema("hall", NOW)
    usage = hall.usage("hall")
    assert set(usage.policy.pending) == {"members.phone", "wards"}
    assert "phone" not in usage.usable["members"] and "wards" not in usage.usable
    assert "email" not in usage.usable["members"]  # still off after the change
    hall.switch_column("hall", "members.phone", True, NOW)  # reviewed: on
    hall.exclude_table("hall", "wards", NOW)  # reviewed: excluded
    after = hall.usage("hall")
    assert after.policy.pending == frozenset() and "phone" in after.usable["members"]


def test_removing_a_connection_forgets_its_policy(hall: Connections) -> None:
    hall.set_sampling("hall", True, NOW)
    hall.remove("hall")
    assert not hall._policies.get("hall").sampling


def test_sampling_needs_the_structure_read_first(home: Home, mma: Path) -> None:
    connections = Connections(home)
    connections.add(Connection(name="mma", kind="sqlite", path=str(mma)), None, NOW)
    with pytest.raises(ConnectionProblem, match="read its structure first"):
        connections.set_sampling("mma", True, NOW)


def test_names_found_while_sampling_is_paused_still_wait_for_review(
    hall: Connections, tmp_path: Path
) -> None:
    hall.set_sampling("hall", True, NOW)
    hall.set_sampling("hall", False, NOW)  # paused
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("ALTER TABLE members ADD COLUMN ssn TEXT")
    hall.read_schema("hall", NOW)
    hall.set_sampling("hall", True, NOW)
    usage = hall.usage("hall")
    assert "members.ssn" in usage.policy.pending and "ssn" not in usage.usable["members"]


def test_a_waiting_name_since_dropped_can_still_be_cleared(
    hall: Connections, tmp_path: Path
) -> None:
    hall.set_sampling("hall", True, NOW)
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("CREATE TABLE wards (id INTEGER PRIMARY KEY)")
    hall.read_schema("hall", NOW)
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("DROP TABLE wards")
    hall.read_schema("hall", NOW)
    hall.exclude_table("hall", "wards", NOW)  # still allowed: it's a kept name
    assert hall.usage("hall").policy.pending == frozenset()


def test_samples_are_taken_only_from_whats_usable_and_dropped_when_hidden(
    hall: Connections,
) -> None:
    with pytest.raises(ConnectionProblem, match="sampling is off"):
        hall.take_samples("hall", NOW)
    assert hall.samples("hall") is None
    hall.set_sampling("hall", True, NOW)
    hall.switch_column("hall", "members.email", False, NOW)
    taken = hall.take_samples("hall", NOW)
    names = {(c.table, c.column) for c in taken.columns}
    assert ("members", "name") in names and ("members", "email") not in names
    kept = hall.samples("hall")
    assert kept is not None and kept[0] == NOW and kept[1] == taken
    # Hidden later: its samples are dropped, not just left unshown
    hall.exclude_table("hall", "votes", NOW)
    stored = hall._samples.get("hall")
    assert stored is not None
    assert not any(c["table"] == "votes" for c in stored.samples["columns"])
    hall.set_sampling("hall", False, NOW)  # off: nothing is read, nothing kept
    assert hall.samples("hall") is None


def test_nothing_usable_means_nothing_to_sample(hall: Connections) -> None:
    hall.set_sampling("hall", True, NOW)
    for table in ("members", "votes", "member_votes"):
        hall.exclude_table("hall", table, NOW)
    with pytest.raises(ConnectionProblem, match="nothing is usable"):
        hall.take_samples("hall", NOW)


def test_removing_a_connection_forgets_its_samples(hall: Connections) -> None:
    hall.set_sampling("hall", True, NOW)
    hall.take_samples("hall", NOW)
    hall.remove("hall")
    assert hall._samples.get("hall") is None


def test_a_column_switched_off_or_gone_loses_its_samples(hall: Connections, tmp_path: Path) -> None:
    hall.set_sampling("hall", True, NOW)
    hall.take_samples("hall", NOW)
    hall.switch_column("hall", "members.email", False, NOW)
    stored = hall._samples.get("hall")
    assert stored is not None
    assert not any(c["column"] == "email" for c in stored.samples["columns"])
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("ALTER TABLE votes DROP COLUMN result")
    hall.read_schema("hall", NOW)
    stored = hall._samples.get("hall")
    assert stored is not None
    assert not any((c["table"], c["column"]) == ("votes", "result")
                   for c in stored.samples["columns"])  # fmt: skip


def test_a_database_that_cant_be_reached_keeps_the_last_samples(
    hall: Connections, tmp_path: Path
) -> None:
    hall.set_sampling("hall", True, NOW)
    first = hall.take_samples("hall", NOW)
    (tmp_path / "hall.db").rename(tmp_path / "gone.db")
    with pytest.raises(ConnectionProblem, match="no database file"):
        hall.take_samples("hall", NOW)
    kept = hall.samples("hall")
    assert kept is not None and kept[1] == first


def test_a_retyped_column_loses_its_samples(hall: Connections, tmp_path: Path) -> None:
    """Same name, other meaning: samples of what it was aren't shown as what it is."""
    hall.set_sampling("hall", True, NOW)
    hall.take_samples("hall", NOW)
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.executescript("ALTER TABLE members RENAME COLUMN ward TO old_ward;"
                         "ALTER TABLE members ADD COLUMN ward TEXT;")  # fmt: skip
    hall.read_schema("hall", NOW)
    kept = hall.samples("hall")
    assert kept is not None
    names = {(c.table, c.column) for c in kept[1].columns}
    assert ("members", "ward") not in names and ("members", "name") in names


def _beat(home: Home, slug: str) -> None:
    from newsroom_memory.beats import BeatRecords, BeatRow

    BeatRecords(home.engine).save(BeatRow(slug, {}, {}, [], ""), NOW)


def test_a_beat_uses_only_what_its_attached_to_and_chose(hall: Connections, home: Home) -> None:
    from newsroom_connectors.sql.checker import UnsafeQuery, check_query

    _beat(home, "city-hall")
    _beat(home, "transit")
    with pytest.raises(ConnectionProblem, match="turn on sampling for at least one table"):
        hall.attach("hall", "city-hall", NOW)
    hall.set_sampling("hall", True, NOW)
    with pytest.raises(ConnectionProblem, match="no beat"):
        hall.attach("hall", "nope", NOW)
    with pytest.raises(ConnectionProblem, match="isn't attached"):
        hall.beat_runner("city-hall", "hall")
    everything = hall.attach("hall", "city-hall", NOW)
    assert everything.tables is None and "members" in everything.usable
    narrow = hall.attach("hall", "transit", NOW, tables=["Votes"])  # SQLite folds names
    assert narrow.tables == ("votes",) and list(narrow.usable) == ["votes"]
    runner = hall.beat_runner("transit", "hall")
    assert runner.run(check_query("SELECT title FROM votes", "sqlite")).rows
    with pytest.raises(UnsafeQuery):
        runner.run(check_query("SELECT name FROM members", "sqlite"))
    assert [a.beat for a in hall.beats("hall")] == ["city-hall", "transit"]
    with pytest.raises(ConnectionProblem, match=r"members\.email isn't usable"):
        hall.attach("hall", "transit", NOW, tables=["members.email"])


def test_a_beat_never_reads_more_than_the_policy(hall: Connections, home: Home) -> None:
    """The owner hides a table a beat chose: the beat loses it too, without being asked."""
    from newsroom_connectors.sql.checker import UnsafeQuery, check_query

    _beat(home, "transit")
    hall.set_sampling("hall", True, NOW)
    hall.attach("hall", "transit", NOW, tables=["votes", "members"])
    hall.switch_column("hall", "members.email", False, NOW)
    hall.exclude_table("hall", "votes", NOW)
    (access,) = hall.access("transit")
    assert list(access.usable) == ["members"] and "email" not in access.usable["members"]
    for sql in ("SELECT title FROM votes", "SELECT email FROM members"):
        with pytest.raises(UnsafeQuery):
            hall.beat_runner("transit", "hall").run(check_query(sql, "sqlite"))
    assert hall.detach("hall", "transit") and hall.access("transit") == []


def test_removing_a_connection_detaches_it_from_every_beat(hall: Connections, home: Home) -> None:
    _beat(home, "city-hall")
    hall.set_sampling("hall", True, NOW)
    hall.attach("hall", "city-hall", NOW)
    hall.remove("hall")
    assert hall.access("city-hall") == []


def test_a_chosen_view_never_shows_a_table_not_chosen(hall: Connections, home: Home) -> None:
    """vote_tallies reads member_votes: a beat that chose only the view would read the bridge."""
    _beat(home, "transit")
    hall.set_sampling("hall", True, NOW)
    with pytest.raises(ConnectionProblem, match="vote_tallies reads tables not chosen"):
        hall.attach("hall", "transit", NOW, tables=["vote_tallies"])
    both = hall.attach("hall", "transit", NOW, tables=["vote_tallies", "member_votes"])
    assert set(both.usable) == {"vote_tallies", "member_votes"}
    with pytest.raises(ConnectionProblem, match="choose at least one table"):
        hall.attach("hall", "transit", NOW, tables=[])
    with pytest.raises(ConnectionProblem, match="no schemas"):
        hall.attach("hall", "transit", NOW, schemas=["main"])


def test_a_removed_beat_uses_nothing(hall: Connections, home: Home) -> None:
    from newsroom_memory.beats import BeatRecords

    _beat(home, "transit")
    hall.set_sampling("hall", True, NOW)
    hall.attach("hall", "transit", NOW)
    BeatRecords(home.engine).remove("transit")
    assert hall.beats("hall") == [] and hall.access("transit") == []
    with pytest.raises(ConnectionProblem, match="isn't attached"):
        hall.beat_runner("transit", "hall")
    _beat(home, "transit")  # back: its access comes back with it
    assert [a.beat for a in hall.beats("hall")] == ["transit"]


@pytest.mark.postgres
def test_a_postgres_beat_reads_only_its_schemas_and_tables(home: Home, postgres: str) -> None:
    import psycopg

    from newsroom_connectors.sql.checker import UnsafeQuery, check_query

    with psycopg.connect(postgres, autocommit=True) as db:
        db.execute("CREATE TABLE conn_test.secrets (id int, note text)")
        db.execute("INSERT INTO conn_test.secrets VALUES (1, 'LEAKED')")
        db.execute("CREATE VIEW conn_test.peek AS SELECT id, note FROM conn_test.secrets")
        db.execute("DROP SCHEMA IF EXISTS conn_other CASCADE")
        db.execute("CREATE SCHEMA conn_other")
        db.execute("CREATE TABLE conn_other.bouts (id int)")
    try:
        _beat(home, "cage")
        connections = Connections(home)
        connections.add(Connection(name="pg", kind="postgres", secret="url"), postgres, NOW)
        connections.read_schema("pg", NOW)
        connections.set_sampling("pg", True, NOW)
        with pytest.raises(ConnectionProblem, match="name its schema"):
            connections.attach("pg", "cage", NOW, tables=["fighters"])
        with pytest.raises(ConnectionProblem, match="isn't usable"):
            connections.attach("pg", "cage", NOW, tables=["CONN_TEST.FIGHTERS"])  # case kept
        with pytest.raises(ConnectionProblem, match="reads tables not chosen"):
            connections.attach("pg", "cage", NOW, tables=["conn_test.peek"])
        connections.exclude_table("pg", "conn_other.bouts", NOW)
        with pytest.raises(ConnectionProblem, match="nothing cage chose is usable"):
            connections.attach("pg", "cage", NOW, schemas=["conn_other"])
        connections.include_table("pg", "conn_other.bouts", NOW)
        with psycopg.connect(postgres, autocommit=True) as db:  # in the schema, reading out of it
            db.execute("CREATE VIEW conn_other.peek AS SELECT note FROM conn_test.secrets")
        connections.read_schema("pg", NOW)
        connections.include_everything("pg", NOW)
        chose = connections.attach("pg", "cage", NOW, tables=["conn_test.fighters"],
                                   schemas=["conn_other"])  # fmt: skip
        assert "conn_other.peek" not in chose.usable
        assert chose.notes == ("conn_other.peek is left out: it reads tables not chosen for cage",)
        runner = connections.beat_runner("cage", "pg")
        runner.run(check_query("SELECT id FROM conn_other.bouts", "postgres"))
        for sql in ("SELECT note FROM conn_test.peek", "SELECT note FROM conn_test.secrets"):
            with pytest.raises(UnsafeQuery):
                runner.run(check_query(sql, "postgres"))
        # A table added to a chosen schema later follows it
        with psycopg.connect(postgres, autocommit=True) as db:
            db.execute("CREATE TABLE conn_other.events (id int)")
        connections.read_schema("pg", NOW)
        connections.include_everything("pg", NOW)  # reviewed: the new table is in
        (access,) = connections.access("cage")
        assert "conn_other.events" in access.usable and "conn_test.secrets" not in access.usable
    finally:
        with psycopg.connect(postgres, autocommit=True) as db:
            db.execute("DROP SCHEMA IF EXISTS conn_other CASCADE")


def test_a_runner_holds_access_as_built_and_a_new_one_sees_a_change(
    hall: Connections, home: Home
) -> None:
    from newsroom_connectors.sql.checker import UnsafeQuery, check_query

    _beat(home, "transit")
    hall.set_sampling("hall", True, NOW)
    hall.attach("hall", "transit", NOW)
    hall.beat_runner("transit", "hall")
    hall.exclude_table("hall", "votes", NOW)
    with pytest.raises(UnsafeQuery):
        hall.beat_runner("transit", "hall").run(check_query("SELECT title FROM votes", "sqlite"))


def test_on_sqlite_choices_are_kept_by_the_catalogs_name(hall: Connections) -> None:
    hall.set_sampling("hall", True, NOW)
    assert hall.exclude_table("hall", "MEMBERS", NOW).excluded_tables == frozenset({"members"})
    assert hall.include_table("hall", "Members", NOW).excluded_tables == frozenset()
    assert hall.switch_column("hall", "Members.EMAIL", False, NOW).off_columns == frozenset(
        {"members.email"}
    )
    assert hall.switch_column("hall", "MEMBERS.email", True, NOW).off_columns == frozenset()


def test_a_column_hidden_while_sampling_runs_is_never_stored(
    hall: Connections, monkeypatch: pytest.MonkeyPatch
) -> None:
    import newsroom_core.connections as module
    from newsroom_connectors.sql.sample import take_samples as real

    def owner_hides_email_meanwhile(*args: object, **kwargs: object) -> object:
        taken = real(*args, **kwargs)  # type: ignore[arg-type]
        hall.switch_column("hall", "members.email", False, NOW)
        return taken

    hall.set_sampling("hall", True, NOW)
    monkeypatch.setattr(module, "take_samples", owner_hides_email_meanwhile)
    hall.take_samples("hall", NOW)
    stored = hall._samples.get("hall")
    assert stored is not None
    assert not any(c["column"] == "email" for c in stored.samples["columns"])


def test_meanings_are_kept_versioned_and_exported(hall: Connections, home: Home) -> None:
    import yaml

    from newsroom_core.connections import StaleDictionary

    assert hall.dictionary("hall").version == 0 and hall.dictionary("hall").tables == []
    d = hall.describe("hall", "Members.ward", NOW, meaning="council ward number")
    ward = d.tables[0].columns[0]
    assert (d.tables[0].name, ward.name, ward.state) == ("members", "ward", "confirmed")
    assert d.version == 1
    d = hall.describe("hall", "members", NOW, version=1, kind="records")
    assert d.version == 2 and d.tables[0].kind == "records"
    with pytest.raises(StaleDictionary):
        hall.describe("hall", "votes", NOW, version=1, description="council votes")
    with pytest.raises(ConnectionProblem, match=r"no column members\.nope"):
        hall.describe("hall", "members.nope", NOW, meaning="x")
    with pytest.raises(ConnectionProblem, match="no meaning yet"):
        hall.confirm_meaning("hall", "votes.held_on", NOW)
    exported = yaml.safe_load(hall.dictionary_file("hall").read_text())
    assert exported["version"] == 2 and exported["tables"][0]["name"] == "members"
    assert hall.dictionary_file("hall") == home.root / "connections" / "hall" / "dictionary.yaml"


def test_a_dictionary_file_is_imported_back_only_with_names_it_has(
    hall: Connections, tmp_path: Path
) -> None:
    import yaml

    held = {"name": "held_on", "meaning": "the day of the vote", "state": "confirmed"}
    votes = {"name": "votes", "state": "confirmed", "description": "council votes",
             "kind": "records", "columns": [held]}  # fmt: skip
    good = {"connection": "hall", "version": 9, "tables": [votes]}
    (tmp_path / "d.yaml").write_text(yaml.safe_dump(good))
    d = hall.import_dictionary("hall", tmp_path / "d.yaml", NOW)
    assert d.version == 1 and d.tables[0].columns[0].meaning == "the day of the vote"
    bad = {**good, "tables": [{"name": "votes", "state": "inferred",
                               "columns": [{"name": "nope", "state": "inferred"}]}]}  # fmt: skip
    (tmp_path / "bad.yaml").write_text(yaml.safe_dump(bad))
    with pytest.raises(ConnectionProblem, match=r"no column votes\.nope"):
        hall.import_dictionary("hall", tmp_path / "bad.yaml", NOW)
    (tmp_path / "other.yaml").write_text(yaml.safe_dump({**good, "connection": "mma"}))
    with pytest.raises(ConnectionProblem, match="dictionary of mma"):
        hall.import_dictionary("hall", tmp_path / "other.yaml", NOW)


def test_a_schema_change_drops_a_confirmed_meaning_back_to_inferred(
    hall: Connections, tmp_path: Path
) -> None:
    hall.describe("hall", "members.ward", NOW, meaning="council ward number")
    hall.describe("hall", "members.email", NOW, meaning="work email")
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.executescript("ALTER TABLE members DROP COLUMN email;"
                         "ALTER TABLE members RENAME COLUMN ward TO old_ward;"
                         "ALTER TABLE members ADD COLUMN ward TEXT;")  # fmt: skip
    hall.read_schema("hall", NOW)
    (members,) = hall.dictionary("hall").tables
    assert [c.name for c in members.columns] == ["ward"]  # email is gone, and its meaning
    assert members.columns[0].state == "inferred" and members.columns[0].flag
    hall.remove("hall")
    assert hall._dictionaries.get("hall") is None


def test_a_meaning_past_the_contracts_limits_is_refused_before_it_is_kept(
    hall: Connections,
) -> None:
    with pytest.raises(ConnectionProblem, match="at most 500"):
        hall.describe("hall", "members.ward", NOW, meaning="x" * 600)
    assert hall.dictionary("hall").version == 0  # nothing kept, and it still reads


def test_a_schema_change_keeps_its_read_only_with_its_meanings_dropped_back(
    hall: Connections, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import newsroom_core.connections as module

    hall.describe("hall", "members.ward", NOW, meaning="council ward number")
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.executescript("ALTER TABLE members RENAME COLUMN ward TO old_ward;"
                         "ALTER TABLE members ADD COLUMN ward TEXT;")  # fmt: skip
    before = hall._reads.latest("hall")

    def broken(*_: object, **__: object) -> object:
        raise ConnectionProblem(["the dictionary couldn't be changed"])

    monkeypatch.setattr(module, "after_change", broken)
    with pytest.raises(ConnectionProblem):
        hall.read_schema("hall", NOW)
    assert hall._reads.latest("hall") == before  # not kept: the next check finds it again
    monkeypatch.undo()
    # Another process saved between the read and the drop: read again, drop again
    real_save = hall._dictionaries.save
    raced: list[bool] = []

    def save_after_another(*args: object, **kwargs: object) -> bool:
        if not raced:
            raced.append(True)
            hall.describe("hall", "members", NOW, description="council members")
        return real_save(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(hall._dictionaries, "save", save_after_another)
    hall.read_schema("hall", NOW)
    (members,) = hall.dictionary("hall").tables
    assert members.description == "council members"
    assert {c.name: c.state for c in members.columns}["ward"] == "inferred"


def test_the_file_follows_the_row_which_stays_the_truth(
    hall: Connections, monkeypatch: pytest.MonkeyPatch
) -> None:
    import newsroom_core.connections as module

    hall.describe("hall", "members.ward", NOW, meaning="ward")
    path = hall.dictionary_file("hall")
    path.write_text("connection: hall\nversion: 99\ntables: []\n")  # another process, newer
    hall.describe("hall", "members.name", NOW, meaning="full name")
    assert "version: 99" in path.read_text()

    def unwritable(*_: object) -> None:
        raise OSError("read-only file system")

    monkeypatch.setattr(module, "_write_yaml", unwritable)
    path.unlink()
    kept = hall.describe("hall", "members.title", NOW, meaning="their title")
    assert kept.version == 3  # kept, though the file couldn't be written


def test_an_import_is_kept_by_the_catalogs_names_once_and_says_something(
    hall: Connections, tmp_path: Path
) -> None:
    import yaml

    def write(tables: Any) -> Path:
        path = tmp_path / "d.yaml"
        path.write_text(yaml.safe_dump({"connection": "hall", "version": 1, "tables": tables}))
        return path

    ward = {"name": "WARD", "meaning": "council ward", "state": "confirmed"}
    d = hall.import_dictionary("hall", write([{"name": "Members", "state": "inferred",
                                                "columns": [ward]}]), NOW)  # fmt: skip
    assert (d.tables[0].name, d.tables[0].columns[0].name) == ("members", "ward")
    twice = [{"name": "members", "state": "inferred", "columns": [ward, ward]}]
    with pytest.raises(ConnectionProblem, match="in it twice"):
        hall.import_dictionary("hall", write(twice), NOW)
    empty = [{"name": "votes", "state": "confirmed", "columns": []}]
    with pytest.raises(ConnectionProblem, match="confirmed but says nothing"):
        hall.import_dictionary("hall", write(empty), NOW)
    long = [{"name": "votes", "state": "inferred", "description": "x" * 600, "columns": []}]
    with pytest.raises(ConnectionProblem, match=r"tables\.0\.description"):
        hall.import_dictionary("hall", write(long), NOW)


def test_postgres_targets_name_their_schema(home: Home) -> None:
    from newsroom_memory.connections import SchemaRead

    connections = Connections(home)
    connections.add(Connection(name="pg", kind="postgres", secret="url"),
                    "postgresql://reader:pw-long@db/x", NOW)  # fmt: skip
    snapshot = {"tables": [{"schema": "public", "name": "members", "kind": "table",
                            "foreign_keys": [], "columns": [
                                {"name": "Ward", "type": "int", "nullable": True,
                                 "primary_key": False}]}]}  # fmt: skip
    connections._reads.add(SchemaRead("pg", NOW, "f", snapshot))
    d = connections.describe("pg", "public.members", NOW, description="council members")
    d = connections.describe("pg", "public.members.Ward", NOW, meaning="ward")
    assert d.tables[0].name == "public.members" and d.tables[0].columns[0].name == "Ward"
    with pytest.raises(ConnectionProblem, match="no table members"):
        connections.describe("pg", "members.Ward", NOW, meaning="x")
    with pytest.raises(ConnectionProblem, match="no column"):
        connections.describe("pg", "public.members.ward", NOW, meaning="x")  # case kept


def test_a_removed_connections_file_is_set_aside_for_the_next_of_its_name(
    home: Home, tmp_path: Path
) -> None:
    path = tmp_path / "hall.db"
    with sqlite3.connect(path) as db:
        db.executescript(CITY_HALL_SQL.read_text())
    connections = Connections(home)
    for meaning in ("a", "b", "c"):
        if "hall" not in connections.names():
            connections.add(Connection(name="hall", kind="sqlite", path=str(path)), None, NOW)
            connections.read_schema("hall", NOW)
        connections.describe("hall", "members.ward", NOW, meaning=meaning)
    connections.remove("hall")
    folder = home.root / "connections" / "hall"
    assert not (folder / "dictionary.yaml").exists()
    assert len(list(folder.glob("dictionary.removed-*.yaml"))) == 1
    connections.add(Connection(name="hall", kind="sqlite", path=str(path)), None, NOW)
    connections.read_schema("hall", NOW)
    connections.describe("hall", "members.ward", NOW, meaning="new meaning")
    assert "new meaning" in (folder / "dictionary.yaml").read_text()


def test_a_file_that_cant_be_set_aside_never_half_removes_a_connection(
    hall: Connections, home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    hall.describe("hall", "members.ward", NOW, meaning="ward")

    def stuck(*_: object) -> None:
        raise OSError("read-only file system")

    monkeypatch.setattr(Path, "rename", stuck)
    assert hall.remove("hall")
    assert "hall" not in hall.names() and hall._dictionaries.get("hall") is None


def test_meanings_are_drafted_from_whats_usable_and_never_overwrite_the_owners(
    hall: Connections,
) -> None:
    from newsroom_agents.models import ModelTask, ScriptedModel

    def reply(task: ModelTask) -> dict[str, Any]:
        cols = {"id": "member id", "name": "full name", "title": "their role on the council",
                "ward": "council ward"}  # fmt: skip
        return {"tables": [{"name": "members", "description": "One row per council member",
                            "kind": "records", "flag": None, "columns": [
                                {"name": n, "meaning": m, "unit": None, "null_means": None,
                                 "flag": None} for n, m in cols.items()]}]}  # fmt: skip

    model = ScriptedModel({"connect.describe": reply})
    with pytest.raises(ConnectionProblem, match="turn on sampling first"):
        hall.draft_meanings("hall", model, NOW)
    hall.set_sampling("hall", True, NOW)
    hall.switch_column("hall", "members.email", False, NOW)
    hall.describe("hall", "members.ward", NOW, meaning="ward the member represents")
    d, described = hall.draft_meanings("hall", model, NOW)
    assert hall.samples("hall") is not None  # sampled first, having none
    shown = " ".join(block.text for task in model.tasks for block in task.data)
    assert "email" not in shown and "city.example" not in shown
    members = next(t for t in d.tables if t.name == "members")
    by = {c.name: c for c in members.columns}
    assert by["name"].meaning == "full name" and by["name"].state == "inferred"
    assert by["ward"].meaning == "ward the member represents" and by["ward"].state == "confirmed"
    assert by["ward"].suggested is not None and by["ward"].suggested.meaning == "council ward"
    assert "votes" in described.missing  # the scripted model left it out, and it's said


def test_what_the_owner_hides_while_the_model_drafts_gets_no_meaning(hall: Connections) -> None:
    from newsroom_agents.models import ModelTask, ScriptedModel

    hall.set_sampling("hall", True, NOW)

    def reply(task: ModelTask) -> dict[str, Any]:
        hall.switch_column("hall", "members.title", False, NOW)  # meanwhile, in the desk
        cols = [{"name": n, "meaning": f"the {n}", "unit": None, "null_means": None,
                 "flag": None} for n in ("id", "name", "title")]  # fmt: skip
        return {"tables": [{"name": "members", "description": "council members",
                            "kind": "records", "flag": None, "columns": cols}]}  # fmt: skip

    d, _ = hall.draft_meanings("hall", ScriptedModel({"connect.describe": reply}), NOW)
    members = next(t for t in d.tables if t.name == "members")
    assert [c.name for c in members.columns] == ["id", "name"]


def test_a_reinterpretation_redrafts_only_what_a_change_touched_and_its_neighbours(
    hall: Connections, tmp_path: Path
) -> None:
    """ADR 0072: after a change, what it touched and the tables joined to it are drafted again;
    a confirmed meaning only gets a suggestion; a table far from the change isn't shown."""
    import sqlite3

    from newsroom_agents.models import ModelTask, ScriptedModel

    def reply(task: ModelTask) -> dict[str, Any]:
        return {"tables": [{"name": "votes", "description": "council votes", "kind": "records",
                            "flag": None, "columns": [
            {"name": "held_on", "meaning": "the day of the vote, as text", "unit": None,
             "null_means": None, "flag": None}]}]}  # fmt: skip

    hall.set_sampling("hall", True, NOW)
    hall.describe("hall", "votes.held_on", NOW, meaning="the day the council voted")
    hall.describe("hall", "members.name", NOW, meaning="full name")
    assert hall.reinterpret_scope("hall") == {}  # nothing changed: nothing to redo
    with sqlite3.connect(tmp_path / "hall.db") as db:  # votes.held_on retyped
        db.executescript(
            "CREATE TABLE v2 (id INTEGER PRIMARY KEY, title TEXT NOT NULL, held_on TEXT,"
            " result TEXT); INSERT INTO v2 SELECT * FROM votes; PRAGMA foreign_keys=OFF;"
            " DROP TABLE votes; ALTER TABLE v2 RENAME TO votes;"
        )
    hall.read_schema("hall", LATER)
    scope = hall.reinterpret_scope("hall")
    # votes, and member_votes, which a foreign key joins to it; never members, two hops away
    assert set(scope) == {"votes", "member_votes"}
    model = ScriptedModel({"connect.describe": reply})
    result = hall.reinterpret("hall", model, LATER)
    assert result is not None
    shown = " ".join(block.text for task in model.tasks for block in task.data)
    assert "member_votes" in shown and '"members"' not in shown
    votes = next(t for t in result[0].tables if t.name == "votes")
    held = next(c for c in votes.columns if c.name == "held_on")
    # Dropped back by the change, the owner's words stay, flagged; the redraft waits beside
    # them, the before and after, for the owner to accept
    assert held.state == "inferred" and held.meaning == "the day the council voted"
    assert held.flag and held.suggested is not None
    assert held.suggested.meaning == "the day of the vote, as text"
    members = next(t for t in result[0].tables if t.name == "members")
    assert next(c for c in members.columns if c.name == "name").state == "confirmed"
    hall.review_changes("hall", LATER, hall.changes("hall")[0].id)
    assert hall.reinterpret("hall", model, LATER) is None  # reviewed: nothing open to redo
