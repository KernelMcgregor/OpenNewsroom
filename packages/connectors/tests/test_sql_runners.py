"""The read-only runners (docs/memory.md, Part 3; ADR 0068): a checked query runs on a
connection that can't write, with a timeout and a row cap. `run` checks every query again; each
database's own locks are tested alone through `_execute`, with SQL the checker never saw."""

import os
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from newsroom_connectors.sql.checker import MAX_ROWS, CheckedQuery, UnsafeQuery, check_query
from newsroom_connectors.sql.runners import (
    PostgresRunner,
    QueryFailed,
    SqliteRunner,
)


def forged(sql: str, dialect: str = "sqlite") -> CheckedQuery:
    """A CheckedQuery that never went through the checker: `run` must check it anyway."""
    return CheckedQuery(sql, frozenset(), dialect)  # type: ignore[arg-type]


@pytest.fixture
def fighters(tmp_path: Path) -> Path:
    path = tmp_path / "mma.db"
    with sqlite3.connect(path) as db:
        db.execute(
            "CREATE TABLE fighters (id INTEGER PRIMARY KEY, name TEXT, wins INT, email TEXT)"
        )
        db.executemany(
            "INSERT INTO fighters (name, wins, email) VALUES (?, ?, ?)",
            [(f"Fighter {n}", n, f"f{n}@example.com") for n in range(300)],
        )
    return path


def test_a_checked_query_runs_and_says_what_it_read(fighters: Path) -> None:
    runner = SqliteRunner(fighters)
    result = runner.run(check_query("SELECT name, wins FROM fighters WHERE wins = 7", "sqlite"))
    assert result.columns == ("name", "wins")
    assert result.rows == (("Fighter 7", 7),)
    assert not result.truncated
    assert len(result.rows_hash) == 64  # sha256 of what was read: a re-run can tell a change


def test_parameters_are_bound_never_pasted_in(fighters: Path) -> None:
    runner = SqliteRunner(fighters)
    query = check_query("SELECT wins FROM fighters WHERE name = ?", "sqlite")
    assert runner.run(query, ("Fighter 3",)).rows == ((3,),)
    assert runner.run(query, ("x' OR '1'='1",)).rows == ()


def test_a_long_answer_is_cut_and_says_so(fighters: Path) -> None:
    result = SqliteRunner(fighters).run(check_query("SELECT id FROM fighters", "sqlite"))
    assert len(result.rows) == MAX_ROWS and result.truncated


def test_the_same_rows_hash_the_same_and_different_rows_dont(fighters: Path) -> None:
    runner = SqliteRunner(fighters)
    query = check_query("SELECT name FROM fighters WHERE wins < 3", "sqlite")
    first = runner.run(query)
    assert runner.run(query).rows_hash == first.rows_hash
    with sqlite3.connect(fighters) as db:
        db.execute("UPDATE fighters SET name = 'Changed' WHERE wins = 1")
    assert runner.run(query).rows_hash != first.rows_hash


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM fighters",
        "UPDATE fighters SET wins = 0",
        "INSERT INTO fighters (name) VALUES ('x')",
        "DROP TABLE fighters",
        "CREATE TABLE x (a int)",
        "PRAGMA query_only = OFF",
        "ATTACH DATABASE ':memory:' AS other",
    ],
)
def test_the_sqlite_connection_cant_write_even_unchecked(fighters: Path, sql: str) -> None:
    with pytest.raises(QueryFailed):
        SqliteRunner(fighters)._execute(sql)  # the engine's own locks, without the checker
    with pytest.raises((QueryFailed, UnsafeQuery)):
        SqliteRunner(fighters).run(forged(sql))
    with sqlite3.connect(fighters) as db:
        assert db.execute("SELECT COUNT(*) FROM fighters").fetchone() == (300,)
        assert [r[0] for r in db.execute("SELECT name FROM sqlite_master")] == ["fighters"]


def test_a_function_that_could_reach_outside_is_refused_by_the_engine(fighters: Path) -> None:
    with pytest.raises(QueryFailed):
        SqliteRunner(fighters)._execute("SELECT load_extension('x')")


def test_a_query_that_runs_too_long_is_stopped(fighters: Path) -> None:
    forever = (
        "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT COUNT(*) FROM n"
    )
    with pytest.raises(QueryFailed, match="took longer"):
        SqliteRunner(fighters, timeout_seconds=0.2)._execute(forever)


def test_the_engine_enforces_which_tables_and_columns_may_be_read(fighters: Path) -> None:
    """The allow-list as a backstop inside SQLite itself (step 3 sets it per beat)."""
    no_email = SqliteRunner(fighters, usable={"fighters": ["id", "name", "wins"]})
    assert no_email.run(check_query("SELECT name FROM fighters LIMIT 1", "sqlite")).rows
    with pytest.raises((QueryFailed, UnsafeQuery), match="email"):
        no_email.run(check_query("SELECT email FROM fighters", "sqlite"))
    with pytest.raises(QueryFailed, match="email"):  # the engine alone, without the checker
        no_email._execute("SELECT * FROM fighters")
    # A table the beat can't see can't even be counted.
    hidden = SqliteRunner(fighters, usable={"other": ["id"]})
    for sql in ("SELECT count(*) FROM fighters", "SELECT 1 FROM fighters LIMIT 1"):
        with pytest.raises((QueryFailed, UnsafeQuery), match="fighters can't be read"):
            hidden.run(check_query(sql, "sqlite"))
        with pytest.raises(QueryFailed, match="fighters can't be read"):
            hidden._execute(sql)


def test_a_forged_checked_query_is_checked_again(fighters: Path) -> None:
    with pytest.raises(UnsafeQuery):
        SqliteRunner(fighters).run(forged("SELECT 1; DELETE FROM fighters"))


def test_the_rows_hash_doesnt_depend_on_their_order(fighters: Path) -> None:
    runner = SqliteRunner(fighters)
    up = runner.run(check_query("SELECT name FROM fighters WHERE wins < 5 ORDER BY wins", "sqlite"))
    down = runner.run(
        check_query("SELECT name FROM fighters WHERE wins < 5 ORDER BY wins DESC", "sqlite")
    )
    assert up.rows != down.rows and up.rows_hash == down.rows_hash


def test_a_locked_database_waits_only_as_long_as_the_time_limit(fighters: Path) -> None:
    import time

    writer = sqlite3.connect(fighters)
    writer.execute("BEGIN EXCLUSIVE")
    try:
        started = time.monotonic()
        with pytest.raises(QueryFailed):
            SqliteRunner(fighters, timeout_seconds=0.3).run(
                check_query("SELECT 1 FROM fighters", "sqlite")
            )
        assert time.monotonic() - started < 2  # not SQLite's default five seconds
    finally:
        writer.rollback()
        writer.close()


@pytest.mark.parametrize("bad", [0, -1, 10_000])
def test_a_time_limit_must_be_a_real_one(fighters: Path, bad: float) -> None:
    with pytest.raises(ValueError, match="timeout"):
        SqliteRunner(fighters, timeout_seconds=bad)
    with pytest.raises(ValueError, match="timeout"):
        PostgresRunner("postgresql://localhost/x", timeout_seconds=bad)


def test_a_mistyped_address_never_comes_back_with_its_password() -> None:
    runner = PostgresRunner("postgress://bob:hunter2@localhost/db")
    with pytest.raises(QueryFailed) as failed:
        runner.run(check_query("SELECT 1", "postgres"))
    assert "hunter2" not in str(failed.value) and "postgress://" not in str(failed.value)


def test_a_missing_file_is_never_created(tmp_path: Path) -> None:
    missing = tmp_path / "nope.db"
    with pytest.raises(QueryFailed, match="no database"):
        SqliteRunner(missing).run(check_query("SELECT 1", "sqlite"))
    assert not missing.exists()


def test_a_query_meant_for_another_database_is_refused(fighters: Path) -> None:
    with pytest.raises(QueryFailed, match="postgres"):
        SqliteRunner(fighters).run(check_query("SELECT 1", "postgres"))


# Postgres: a throwaway database (TEST_DATABASE_URL), deselected by default.


@pytest.fixture
def postgres() -> Iterator[str]:
    url = os.environ.get("TEST_DATABASE_URL", "")
    assert url, "TEST_DATABASE_URL must point at a throwaway Postgres database"
    import psycopg

    with psycopg.connect(url, autocommit=True) as db:
        db.execute("DROP SCHEMA IF EXISTS mma CASCADE")
        db.execute("DROP ROLE IF EXISTS newsroom_reader")
        db.execute("CREATE SCHEMA mma")
        db.execute("CREATE TABLE mma.fighters (id serial PRIMARY KEY, name text, wins int)")
        db.execute("INSERT INTO mma.fighters (name, wins) SELECT 'Fighter ' || n, n "
                   "FROM generate_series(0, 299) n")  # fmt: skip
        db.execute("CREATE ROLE newsroom_reader LOGIN PASSWORD 'reader'")
        db.execute("GRANT USAGE ON SCHEMA mma TO newsroom_reader")
        db.execute("GRANT SELECT ON ALL TABLES IN SCHEMA mma TO newsroom_reader")
    yield url
    with psycopg.connect(url, autocommit=True) as db:
        db.execute("DROP SCHEMA IF EXISTS mma CASCADE")
        db.execute("DROP ROLE IF EXISTS newsroom_reader")


def _as_reader(url: str) -> str:
    from urllib.parse import urlsplit, urlunsplit

    parts = urlsplit(url)
    host = parts.hostname or "localhost"
    port = f":{parts.port}" if parts.port else ""
    return urlunsplit(parts._replace(netloc=f"newsroom_reader:reader@{host}{port}"))


@pytest.mark.postgres
def test_postgres_runs_a_checked_query_with_bound_parameters(postgres: str) -> None:
    runner = PostgresRunner(_as_reader(postgres))
    query = check_query("SELECT wins FROM mma.fighters WHERE name = %s", "postgres")
    assert runner.run(query, ("Fighter 9",)).rows == ((9,),)
    cut = runner.run(check_query("SELECT id FROM mma.fighters", "postgres"))
    assert len(cut.rows) == MAX_ROWS and cut.truncated
    # A literal % beside a bound parameter stays itself.
    like = check_query(
        "SELECT wins FROM mma.fighters WHERE name LIKE 'Fighter 1%' AND wins > %s", "postgres"
    )
    assert len(runner.run(like, (150,)).rows) == 49  # Fighter 151..199
    # So does a modulo, and a named placeholder.
    odd = check_query(
        "SELECT wins FROM mma.fighters WHERE wins % 2 = 1 AND wins < %(below)s", "postgres"
    )
    assert runner.run(odd, {"below": 10}).rows == ((1,), (3,), (5,), (7,), (9,))


@pytest.mark.postgres
@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM mma.fighters",
        "UPDATE mma.fighters SET wins = 0",
        "CREATE TABLE mma.x (a int)",
        "SET TRANSACTION READ WRITE",
        "SELECT 1; DELETE FROM mma.fighters",
        "COMMIT; DELETE FROM mma.fighters",
    ],
)
def test_postgres_cant_write_even_unchecked_or_as_its_owner(postgres: str, sql: str) -> None:
    """The owner's own login (a superuser in the test database) still can't write: the
    read-only transaction and the one-statement protocol hold without the checker."""
    with pytest.raises(QueryFailed):
        PostgresRunner(postgres)._execute(sql)
    import psycopg

    with psycopg.connect(postgres) as db:
        assert db.execute("SELECT COUNT(*), SUM(wins) FROM mma.fighters").fetchone() == (300, 44850)
        assert db.execute("SELECT to_regclass('mma.x')").fetchone() == (None,)


@pytest.mark.postgres
def test_postgres_stops_a_query_that_runs_too_long(postgres: str) -> None:
    with pytest.raises(QueryFailed, match="took longer"):
        PostgresRunner(postgres, timeout_seconds=0.2)._execute("SELECT pg_sleep(5)")


@pytest.mark.postgres
def test_postgres_reads_strings_the_standard_way(postgres: str) -> None:
    """standard_conforming_strings is on for every query, whatever the server says."""
    import psycopg

    with psycopg.connect(postgres, autocommit=True) as db:
        db.execute("ALTER ROLE newsroom_reader SET standard_conforming_strings = off")
    result = PostgresRunner(_as_reader(postgres))._execute("SELECT 'a\\'")
    assert result.rows == (("a\\",),)


@pytest.mark.postgres
def test_postgres_says_when_the_user_could_write(postgres: str) -> None:
    """Test connection: the owner is told when the login isn't read-only (ADR 0068)."""
    assert PostgresRunner(_as_reader(postgres)).write_access() == []
    owner = PostgresRunner(postgres).write_access()
    assert owner and any("superuser" in problem for problem in owner)
    import psycopg

    with psycopg.connect(postgres, autocommit=True) as db:  # write access through a role
        db.execute("DROP ROLE IF EXISTS newsroom_writers")
        db.execute("CREATE ROLE newsroom_writers")
        db.execute("GRANT UPDATE ON mma.fighters TO newsroom_writers")
        db.execute("GRANT newsroom_writers TO newsroom_reader")
    try:
        through_role = PostgresRunner(_as_reader(postgres)).write_access()
        assert any("can change 1 table " in problem for problem in through_role)
    finally:
        with psycopg.connect(postgres, autocommit=True) as db:
            db.execute("DROP OWNED BY newsroom_writers")
            db.execute("DROP ROLE newsroom_writers")


@pytest.mark.postgres
def test_postgres_never_runs_copy_to_a_program_however_it_arrives(postgres: str) -> None:
    """A read-only transaction allows COPY TO, so `run` checks every query itself."""
    with pytest.raises(UnsafeQuery):
        PostgresRunner(postgres).run(forged("COPY (SELECT 1) TO PROGRAM 'true'", "postgres"))


@pytest.mark.postgres
def test_postgres_says_when_the_user_can_create_or_move_sequences(postgres: str) -> None:
    import psycopg

    with psycopg.connect(postgres, autocommit=True) as db:
        db.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        db.execute("CREATE SEQUENCE mma.ids")
        db.execute("GRANT UPDATE ON SEQUENCE mma.ids TO newsroom_reader")
        db.execute("GRANT CREATE ON SCHEMA mma TO newsroom_reader")
    reader = PostgresRunner(_as_reader(postgres)).write_access()
    assert any("move 1 sequence" in problem for problem in reader)
    assert any("create tables or schemas" in problem for problem in reader)


def test_a_huge_value_is_refused_not_built(fighters: Path) -> None:
    query = check_query("SELECT printf('%.*c', 300000000, 'x') FROM fighters LIMIT 1", "sqlite")
    with pytest.raises(QueryFailed):
        SqliteRunner(fighters).run(query)


def test_a_number_and_its_text_never_hash_the_same(fighters: Path) -> None:
    runner = SqliteRunner(fighters)
    number = runner.run(check_query("SELECT 1", "sqlite"))
    text = runner.run(check_query("SELECT '1'", "sqlite"))
    assert number.rows_hash != text.rows_hash


def test_a_quoted_password_never_comes_back_in_part() -> None:
    runner = PostgresRunner("host=nowhere.invalid password='a b c' connect_timeout=1")
    with pytest.raises(QueryFailed) as failed:
        runner.run(check_query("SELECT 1", "postgres"))
    assert "a b c" not in str(failed.value) and "b c" not in str(failed.value)


def test_an_answer_too_big_in_all_is_refused_as_it_comes(fighters: Path) -> None:
    """200 rows of 100 KB each would be 20 MB: refused while fetching, not after."""
    query = check_query("SELECT printf('%.*c', 100000, 'x') FROM fighters", "sqlite")
    with pytest.raises(QueryFailed, match="bigger than"):
        SqliteRunner(fighters).run(query)


def test_a_refusal_after_the_time_limit_is_still_called_a_refusal(fighters: Path) -> None:
    import time

    slow = SqliteRunner(fighters, timeout_seconds=0.05)
    original = slow._authorizer

    def slow_authorizer(refused: list[str]):  # type: ignore[no-untyped-def]
        inner = original(refused)

        def authorize(action: int, *args: object) -> int:
            if action == sqlite3.SQLITE_READ and args[1] == "email":
                time.sleep(0.1)  # the deadline passes during the check itself
                refused.append("fighters.email can't be read under the connection's usage policy")
                return sqlite3.SQLITE_DENY
            return inner(action, *args)

        return authorize

    slow._authorizer = slow_authorizer  # type: ignore[method-assign]
    with pytest.raises(QueryFailed, match="email can't be read"):
        slow._execute("SELECT email FROM fighters")


def test_a_percent_encoded_password_never_comes_back_decoded() -> None:
    runner = PostgresRunner("postgress://bob:p%40ss%2Fword@localhost/db")
    with pytest.raises(QueryFailed) as failed:
        runner.run(check_query("SELECT 1", "postgres"))
    assert "p@ss/word" not in str(failed.value) and "p%40ss" not in str(failed.value)


@pytest.mark.postgres
def test_postgres_runs_only_on_the_structure_its_policy_came_from(postgres: str) -> None:
    """Postgres has no authorizer: a view redefined to read a hidden table must not slip by."""
    import psycopg

    from newsroom_connectors.sql.introspect import fingerprint

    with psycopg.connect(postgres, autocommit=True) as db:
        db.execute("CREATE TABLE mma.secrets (id int, note text)")
        db.execute("CREATE VIEW mma.top AS SELECT name FROM mma.fighters")
    seen = fingerprint(PostgresRunner(postgres).read_schema())
    can = {"mma.fighters": ["id", "name", "wins"], "mma.top": ["name"]}
    runner = PostgresRunner(postgres, usable=can, structure=seen)
    assert runner.run(check_query("SELECT name FROM mma.top", "postgres", readable=can)).rows
    with psycopg.connect(postgres, autocommit=True) as db:
        db.execute("CREATE OR REPLACE VIEW mma.top AS SELECT note AS name FROM mma.secrets")
    with pytest.raises(QueryFailed, match="structure changed"):
        runner.run(check_query("SELECT name FROM mma.top", "postgres", readable=can))
