"""Reading a connection's structure (docs/memory.md Part 3; ADR 0069): tables, views, columns,
types, keys and row counts from the database's own catalog, never a value; and a fingerprint
of the structure, so a change is noticed."""

import os
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from newsroom_connectors.sql.introspect import fingerprint, schema_changes
from newsroom_connectors.sql.runners import PostgresRunner, SqliteRunner
from newsroom_schema.database_schema import DatabaseSchema

FIXTURE = Path(__file__).parents[3] / "beats" / "examples" / "city-hall" / "data" / "city-hall.sql"


@pytest.fixture
def city_hall(tmp_path: Path) -> Path:
    path = tmp_path / "city-hall.db"
    with sqlite3.connect(path) as db:
        db.executescript(FIXTURE.read_text())
    return path


def test_sqlite_structure_is_read_without_a_value(city_hall: Path) -> None:
    schema = SqliteRunner(city_hall).read_schema()
    tables = {t.name: t for t in schema.tables}
    assert set(tables) == {"members", "votes", "member_votes", "vote_tallies"}
    assert tables["vote_tallies"].kind == "view" and tables["members"].kind == "table"
    members = {c.name: c for c in tables["members"].columns}
    assert members["id"].primary_key and not members["name"].nullable
    assert members["email"].type == "TEXT" and members["email"].nullable
    # Never counted: counting reads rows. Unknown until SQLite has statistics of its own.
    assert tables["members"].rows is None and tables["vote_tallies"].rows is None
    bridge = tables["member_votes"]
    assert {(tuple(fk.columns), fk.table, tuple(fk.references)) for fk in bridge.foreign_keys} == {
        (("member_id",), "members", ("id",)),
        (("vote_id",), "votes", ("id",)),
    }
    assert "malvarez" not in schema.model_dump_json()  # never a value


def test_reading_the_structure_never_writes(city_hall: Path) -> None:
    before = city_hall.read_bytes()
    SqliteRunner(city_hall).read_schema()
    assert city_hall.read_bytes() == before


def test_the_fingerprint_changes_with_the_structure_not_the_data(city_hall: Path) -> None:
    runner = SqliteRunner(city_hall)
    first = runner.read_schema()
    with sqlite3.connect(city_hall) as db:
        db.execute("INSERT INTO members (name) VALUES ('New Member')")
    same = runner.read_schema()
    assert fingerprint(same) == fingerprint(first)  # rows changed, structure didn't
    with sqlite3.connect(city_hall) as db:
        db.execute("ALTER TABLE members ADD COLUMN phone TEXT")
    assert fingerprint(runner.read_schema()) != fingerprint(first)


def test_a_change_is_named(city_hall: Path) -> None:
    runner = SqliteRunner(city_hall)
    before = runner.read_schema()
    with sqlite3.connect(city_hall) as db:
        db.execute("ALTER TABLE members ADD COLUMN phone TEXT")
        db.execute("ALTER TABLE votes DROP COLUMN result")
        db.execute("CREATE TABLE wards (id INTEGER PRIMARY KEY)")
        db.execute("DROP VIEW vote_tallies")
    changes = schema_changes(before, runner.read_schema())
    assert changes.added_tables == ["wards"] and changes.removed_tables == ["vote_tallies"]
    assert changes.added_columns == ["members.phone"]
    assert changes.removed_columns == ["votes.result"]
    assert changes.retyped_columns == [] and bool(changes)
    assert not schema_changes(before, before)


def test_a_retyped_column_is_named() -> None:
    def one(kind: str) -> DatabaseSchema:
        return DatabaseSchema.model_validate({"tables": [{"name": "t", "kind": "table",
            "columns": [{"name": "c", "type": kind, "nullable": True, "primary_key": False}],
            "foreign_keys": []}]})  # fmt: skip

    assert schema_changes(one("TEXT"), one("INTEGER")).retyped_columns == ["t.c"]


@pytest.fixture
def postgres() -> Iterator[str]:
    url = os.environ.get("TEST_DATABASE_URL", "")
    assert url, "TEST_DATABASE_URL must point at a throwaway Postgres database"
    import psycopg

    with psycopg.connect(url, autocommit=True) as db:
        db.execute("DROP SCHEMA IF EXISTS hall CASCADE")
        db.execute("CREATE SCHEMA hall")
        db.execute("CREATE TABLE hall.members (id int PRIMARY KEY, name text NOT NULL, "
                   "email text)")  # fmt: skip
        db.execute("COMMENT ON COLUMN hall.members.email IS 'work email'")
        db.execute("CREATE TABLE hall.votes (id int PRIMARY KEY, held_on date)")
        db.execute(
            "CREATE TABLE hall.member_votes (member_id int REFERENCES hall.members, "
            "vote_id int REFERENCES hall.votes, PRIMARY KEY (member_id, vote_id))"
        )
        db.execute("INSERT INTO hall.members VALUES (1, 'Maria Alvarez', 'm@city.example')")
    yield url
    with psycopg.connect(url, autocommit=True) as db:
        db.execute("DROP SCHEMA IF EXISTS hall CASCADE")


@pytest.mark.postgres
def test_postgres_structure_is_read_with_schemas_keys_and_comments(postgres: str) -> None:
    schema = PostgresRunner(postgres).read_schema()
    tables = {(t.schema_, t.name): t for t in schema.tables}
    members = tables[("hall", "members")]
    columns = {c.name: c for c in members.columns}
    assert columns["id"].primary_key and not columns["name"].nullable
    assert columns["email"].comment == "work email"
    bridge = tables[("hall", "member_votes")]
    assert {fk.table for fk in bridge.foreign_keys} == {"members", "votes"}
    assert all(fk.schema_ == "hall" for fk in bridge.foreign_keys)
    assert "m@city.example" not in schema.model_dump_json()
    import psycopg

    with psycopg.connect(postgres, autocommit=True) as db:
        db.execute("CREATE VIEW hall.who AS SELECT m.name FROM hall.members m")
    views = {t.name: t for t in PostgresRunner(postgres).read_schema().tables}
    assert views["who"].kind == "view" and views["who"].reads == ["hall.members"]
    with psycopg.connect(postgres, autocommit=True) as db:
        # A function of the owner's can read anything, unseen: the view is never usable.
        db.execute("CREATE FUNCTION hall.peek() RETURNS text LANGUAGE sql AS 'SELECT 1::text'")
        db.execute("CREATE VIEW hall.peeks AS SELECT hall.peek() AS p, upper('x') AS u")
    views = {t.name: t for t in PostgresRunner(postgres).read_schema().tables}
    assert views["peeks"].reads == ["?"]
    with psycopg.connect(postgres, autocommit=True) as db:
        # A built-in that runs SQL reads what it likes, unseen, too.
        db.execute("CREATE VIEW hall.xml AS SELECT query_to_xml('SELECT 1', true, true, '') AS x")
        # A table others inherit from reads their rows: it's usable only while they are.
        db.execute("CREATE TABLE hall.notes (id int)")
        db.execute("CREATE TABLE hall.private_notes (who text) INHERITS (hall.notes)")
    found = {t.name: t for t in PostgresRunner(postgres).read_schema().tables}
    assert found["xml"].reads == ["?"]
    with psycopg.connect(postgres, autocommit=True) as db:
        db.execute("CREATE VIEW hall.words AS SELECT w.word FROM "
                   "ts_stat('SELECT to_tsvector(name) FROM hall.members') w")  # fmt: skip
        db.execute("CREATE TABLE hall.g (id int, secret text, "
                   "up text GENERATED ALWAYS AS (upper(secret)) STORED)")  # fmt: skip
    found = {t.name: t for t in PostgresRunner(postgres).read_schema().tables}
    assert found["words"].reads == ["?"]
    assert [c.generated for c in found["g"].columns] == [False, False, True]
    assert found["notes"].reads == ["hall.private_notes"]
    assert found["private_notes"].reads is None
    from newsroom_connectors.sql.policy import UsagePolicy, usable

    schema = PostgresRunner(postgres).read_schema()
    on = usable(schema, UsagePolicy(sampling=True), "postgres")
    assert "hall.notes" in on
    hidden = UsagePolicy(sampling=True, excluded_tables=frozenset({"hall.private_notes"}))
    assert "hall.notes" not in usable(schema, hidden, "postgres")


@pytest.mark.postgres
def test_postgres_says_zero_rows_only_once_it_knows(postgres: str) -> None:
    import psycopg

    with psycopg.connect(postgres, autocommit=True) as db:
        db.execute("CREATE TABLE hall.empty (id int)")
    unknown = {t.name: t for t in PostgresRunner(postgres).read_schema().tables}
    assert unknown["empty"].rows is None  # never analysed: unknown, not zero
    with psycopg.connect(postgres, autocommit=True) as db:
        db.execute("ANALYZE hall.empty")
    known = {t.name: t for t in PostgresRunner(postgres).read_schema().tables}
    assert known["empty"].rows == 0


@pytest.mark.postgres
def test_postgres_lists_only_what_the_login_can_read(postgres: str) -> None:
    from urllib.parse import urlsplit, urlunsplit

    import psycopg

    with psycopg.connect(postgres, autocommit=True) as db:
        db.execute("DROP ROLE IF EXISTS hall_reader")
        db.execute("CREATE ROLE hall_reader LOGIN PASSWORD 'reader'")
        db.execute("GRANT USAGE ON SCHEMA hall TO hall_reader")
        db.execute("GRANT SELECT ON hall.votes TO hall_reader")
    parts = urlsplit(postgres)
    reader = urlunsplit(parts._replace(netloc=f"hall_reader:reader@{parts.hostname}:{parts.port}"))
    try:
        seen = {(t.schema_, t.name) for t in PostgresRunner(reader).read_schema().tables}
        assert ("hall", "votes") in seen and ("hall", "members") not in seen
    finally:
        with psycopg.connect(postgres, autocommit=True) as db:
            db.execute("DROP OWNED BY hall_reader")
            db.execute("DROP ROLE hall_reader")


def test_a_changed_fingerprint_always_names_a_change(city_hall: Path) -> None:
    """Whatever moves the fingerprint is named: keys, nullability, a table become a view."""
    runner = SqliteRunner(city_hall)
    alterations = [
        "CREATE TABLE extra (id INTEGER PRIMARY KEY)",
        "DROP VIEW vote_tallies; CREATE TABLE vote_tallies (vote_id INT)",
        "CREATE TABLE m2 (a INT REFERENCES votes (id)); ",
    ]
    for sql in alterations:
        before = runner.read_schema()
        with sqlite3.connect(city_hall) as db:
            db.executescript(sql)
        after = runner.read_schema()
        assert fingerprint(after) != fingerprint(before)
        assert schema_changes(before, after), sql


def test_keys_and_nullability_changes_are_named() -> None:
    def one(nullable: bool, keyed: bool) -> DatabaseSchema:
        keys = [{"columns": ["c"], "table": "o", "references": ["id"]}] if keyed else []
        return DatabaseSchema.model_validate({"tables": [{"name": "t", "kind": "table",
            "columns": [{"name": "c", "type": "INT", "nullable": nullable,
                         "primary_key": False}], "foreign_keys": keys}]})  # fmt: skip

    assert schema_changes(one(True, False), one(False, False)).changed_columns == ["t.c"]
    assert schema_changes(one(True, False), one(True, True)).changed_tables == ["t"]


def test_a_key_without_its_column_points_at_the_primary_key(tmp_path: Path) -> None:
    path = tmp_path / "k.db"
    with sqlite3.connect(path) as db:
        db.executescript("CREATE TABLE members (id INTEGER PRIMARY KEY);"
                         "CREATE TABLE notes (m INT REFERENCES members)")  # fmt: skip
    notes = next(t for t in SqliteRunner(path).read_schema().tables if t.name == "notes")
    assert notes.foreign_keys[0].references == ["id"]


def test_row_counts_come_only_from_the_databases_own_statistics(city_hall: Path) -> None:
    with sqlite3.connect(city_hall) as db:
        db.execute("CREATE INDEX members_ward ON members (ward)")
        db.execute("ANALYZE")
    tables = {t.name: t for t in SqliteRunner(city_hall).read_schema().tables}
    assert tables["members"].rows == 3


def test_a_stale_view_never_stops_the_read(tmp_path: Path) -> None:
    path = tmp_path / "stale.db"
    with sqlite3.connect(path) as db:
        db.executescript("CREATE TABLE t (a INT); CREATE TABLE kept (b INT);"
                         "CREATE VIEW v AS SELECT a FROM t; DROP TABLE t;")  # fmt: skip
    tables = {t.name: t for t in SqliteRunner(path).read_schema().tables}
    assert tables["v"].columns == [] and tables["kept"].columns


def test_a_view_says_which_tables_it_reads(city_hall: Path) -> None:
    tables = {t.name: t for t in SqliteRunner(city_hall).read_schema().tables}
    assert tables["vote_tallies"].reads == ["member_votes"]
    assert tables["members"].reads is None
