"""Taking samples (ADR 0069): a few distinct values, and min and max for numbers and dates, from
the columns the owner's usage policy leaves usable, never from any other."""

import sqlite3
from pathlib import Path

import pytest

from newsroom_connectors.sql.checker import CheckedQuery
from newsroom_connectors.sql.policy import UsagePolicy, usable
from newsroom_connectors.sql.runners import QueryFailed, QueryResult, SqliteRunner
from newsroom_connectors.sql.sample import take_samples
from newsroom_schema.database_schema import DatabaseSchema

FIXTURE = Path(__file__).parents[3] / "beats" / "examples" / "city-hall" / "data" / "city-hall.sql"


@pytest.fixture
def hall(tmp_path: Path) -> Path:
    path = tmp_path / "hall.db"
    with sqlite3.connect(path) as db:
        db.executescript(FIXTURE.read_text())
    return path


class Spy:
    """A runner that records what it's asked to run."""

    def __init__(self, inner: SqliteRunner, fail: str = "") -> None:
        self.inner, self.fail, self.ran = inner, fail, list[str]()

    def run(self, query: CheckedQuery) -> QueryResult:
        self.ran.append(query.sql)
        if self.fail and self.fail in query.sql:
            raise QueryFailed("the query took longer than 5s")
        return self.inner.run(query)


def test_samples_come_only_from_usable_columns(hall: Path) -> None:
    schema = SqliteRunner(hall).read_schema()
    policy = UsagePolicy(sampling=True, off_columns=frozenset({"members.email"}),
                         excluded_tables=frozenset({"member_votes"}))  # fmt: skip
    can = usable(schema, policy, "sqlite")
    spy = Spy(SqliteRunner(hall, usable=can))
    taken = take_samples(spy, schema, can, "sqlite")
    names = {(c.table, c.column) for c in taken.columns}
    assert ("members", "name") in names and ("votes", "held_on") in names
    assert not any(c == "email" or t in ("member_votes", "vote_tallies") for t, c in names)
    assert not any("email" in sql or "member_votes" in sql for sql in spy.ran)
    by = {(c.table, c.column): c for c in taken.columns}
    assert sorted(by["members", "name"].values) == ["Dev Okafor", "Lena Brooks", "Maria Alvarez"]
    assert (by["votes", "held_on"].min, by["votes", "held_on"].max) == ("2026-11-04", "2026-11-18")
    assert (by["members", "ward"].min, by["members", "ward"].max) == ("1", "5")
    assert by["members", "title"].min is None  # text: no range
    assert by["votes", "result"].values == ["passed"]  # nulls aren't values
    assert taken.fingerprint


def test_nothing_is_sampled_while_sampling_is_off(hall: Path) -> None:
    schema = SqliteRunner(hall).read_schema()
    spy = Spy(SqliteRunner(hall, usable={}))
    assert (
        take_samples(spy, schema, usable(schema, UsagePolicy(), "sqlite"), "sqlite").columns == []
    )
    assert spy.ran == []


def test_values_are_few_and_short_and_a_failure_is_kept_apart(tmp_path: Path) -> None:
    path = tmp_path / "t.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE t (id INTEGER, note TEXT, blob BLOB)")
        db.executemany("INSERT INTO t VALUES (?, ?, ?)",
                       [(n, str(n) + "x" * 300, b"\x00\x01") for n in range(20)])  # fmt: skip
    schema = SqliteRunner(path).read_schema()
    can = usable(schema, UsagePolicy(sampling=True), "sqlite")
    spy = Spy(SqliteRunner(path, usable=can), fail='"id"')
    by = {c.column: c for c in take_samples(spy, schema, can, "sqlite", values=3, width=40).columns}
    assert len(by["note"].values) == 3 and all(len(v) <= 40 for v in by["note"].values)
    assert by["blob"].values == ["<2 bytes>"]
    assert by["id"].failed == "the query took longer than 5s" and by["id"].values == []
    assert by["note"].failed is None


def test_a_column_that_cant_be_compared_is_still_sampled() -> None:
    """Postgres can't DISTINCT a json column: its values are read without it, and deduplicated."""
    doc = {"name": "doc", "type": "json", "nullable": True, "primary_key": False}
    table = {"schema": "p", "name": "t", "kind": "table", "foreign_keys": [], "columns": [doc]}
    schema = DatabaseSchema.model_validate({"tables": [table]})

    class Runner:
        def __init__(self) -> None:
            self.ran = list[str]()

        def run(self, query: CheckedQuery) -> QueryResult:
            self.ran.append(query.sql)
            if "DISTINCT" in query.sql:
                raise QueryFailed("could not identify an equality operator for type json")
            return QueryResult(("doc",), (('{"a": 1}',), ('{"a": 1}',), ("{}",)), False, "")

    runner = Runner()
    taken = take_samples(runner, schema, {"p.t": ["doc"]}, "postgres")
    assert taken.columns[0].values == ['{"a": 1}', "{}"] and taken.columns[0].failed is None
    assert runner.ran[0].startswith("SELECT 1")  # reachable first
    assert all('"p"."t"' in sql for sql in runner.ran[1:])


@pytest.mark.postgres
def test_postgres_samples_keep_case_and_read_nothing_hidden() -> None:
    import os

    import psycopg

    from newsroom_connectors.sql.introspect import fingerprint
    from newsroom_connectors.sql.runners import PostgresRunner

    url = os.environ.get("TEST_DATABASE_URL", "")
    assert url, "TEST_DATABASE_URL must point at a throwaway Postgres database"
    with psycopg.connect(url, autocommit=True) as db:
        db.execute("DROP SCHEMA IF EXISTS samp CASCADE")
        db.execute("CREATE SCHEMA samp")
        db.execute('CREATE TABLE samp."People" ("Name" text, born date, doc json, secret text)')
        db.execute("INSERT INTO samp.\"People\" VALUES ('Ann', '1990-01-02', '{\"a\": 1}', 'x1'), "
                   "('Bo', '1985-05-06', '{\"a\": 1}', 'x2')")  # fmt: skip
    try:
        schema = PostgresRunner(url).read_schema()
        policy = UsagePolicy(sampling=True, off_columns=frozenset({"samp.People.secret"}))
        can = {k: v for k, v in usable(schema, policy, "postgres").items() if k.startswith("samp.")}
        runner = PostgresRunner(url, usable=can, structure=fingerprint(schema))
        by = {c.column: c for c in take_samples(runner, schema, can, "postgres").columns}
        assert set(by) == {"Name", "born", "doc"}
        assert sorted(by["Name"].values) == ["Ann", "Bo"]
        assert (by["born"].min, by["born"].max) == ("1985-05-06", "1990-01-02")
        assert by["doc"].failed is None and len(by["doc"].values) == 1  # json: no DISTINCT
    finally:
        with psycopg.connect(url, autocommit=True) as db:
            db.execute("DROP SCHEMA IF EXISTS samp CASCADE")
