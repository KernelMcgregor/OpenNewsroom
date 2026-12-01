"""The SQL checker (docs/memory.md, Part 3; ADR 0068): the agent may run one read-only SELECT
and nothing else. Checked in code on the whole parsed query, never on its first word, since a
write can hide inside a SELECT (a data-modifying WITH, SELECT INTO, FOR UPDATE)."""

import pytest

from newsroom_connectors.sql.checker import MAX_ROWS, UnsafeQuery, check_query

DIALECTS = ("sqlite", "postgres")

REFUSED = [
    # Writes and schema changes, as statements.
    ("INSERT INTO fighters (name) VALUES ('A')", "only a SELECT"),
    ("UPDATE fighters SET name = 'A'", "only a SELECT"),
    ("DELETE FROM fighters", "only a SELECT"),
    ("DROP TABLE fighters", "only a SELECT"),
    ("CREATE TABLE x (a int)", "only a SELECT"),
    ("ALTER TABLE fighters ADD COLUMN x int", "only a SELECT"),
    # Writes hidden inside a SELECT.
    ("WITH gone AS (DELETE FROM fighters RETURNING *) SELECT * FROM gone", "DELETE"),
    ("WITH moved AS (UPDATE fighters SET name = 'x' RETURNING *) SELECT * FROM moved", "UPDATE"),
    ("WITH added AS (INSERT INTO t VALUES (1) RETURNING *) SELECT * FROM added", "INSERT"),
    ("SELECT * INTO copy FROM fighters", "INTO"),
    ("SELECT * FROM fighters FOR UPDATE", "lock"),
    # More than one statement.
    ("SELECT 1; SELECT 2", "one statement"),
    ("SELECT 1; DELETE FROM fighters", "one statement"),
    # Functions outside the allowed list: side effects, files, sleeps, sequences.
    ("SELECT pg_sleep(10)", "pg_sleep"),
    ("SELECT load_extension('evil')", "load_extension"),
    ("SELECT pg_read_file('/etc/passwd')", "pg_read_file"),
    ("SELECT set_config('x', 'y', false)", "set_config"),
    ("SELECT lo_export(1, '/tmp/x')", "lo_export"),
    ("SELECT writefile('x', 'y')", "writefile"),
    ("SELECT readfile('/etc/passwd')", "readfile"),
    ("SELECT pg_advisory_lock(1)", "pg_advisory_lock"),
    ('SELECT "pg_sleep"(1)', "pg_sleep"),
    ("SeLeCt PG_SLEEP(1)", "PG_SLEEP"),
    ("SELECT 1 UNION ALL SELECT pg_sleep(1)", "pg_sleep"),
    (
        "SELECT * FROM t WHERE id IN (WITH d AS (DELETE FROM t RETURNING id) SELECT id FROM d)",
        "DELETE",
    ),
    ("SELECT * FROM fighters FOR SHARE", "lock"),
    ("SELECT 1 /* ; */ ; DELETE FROM fighters", "one statement"),
    ("EXPLAIN ANALYZE DELETE FROM t", "only a SELECT"),
    ("VALUES (1)", "only a SELECT"),
    ("SELECT dblink('host=evil', 'select 1')", "dblink"),
    # Functions sqlglot knows that read files, schema-qualified functions, table functions.
    ("SELECT * FROM read_csv('/etc/passwd')", "READ_CSV"),
    ("SELECT * FROM read_parquet('s3://bucket/x')", "READ_PARQUET"),
    ("SELECT evil.strftime(1)", "names a schema"),
    ("SELECT pg_catalog.age(a) FROM t", "names a schema"),
    ("SELECT * FROM generate_series(1, 100000000)", "isn't allowed"),
    # Casts to the database's own types, its own operators.
    ("SELECT CAST(x AS evil.kind) FROM t", "cast"),
    ("SELECT 1 OPERATOR(evil.+) 2", "OPERATOR"),
    # Names sqlglot knows from other dialects, none of these databases' built-ins.
    ("SELECT levenshtein(a, b) FROM t", "isn't allowed"),
    ("SELECT unhex(a) FROM t", "isn't allowed"),
    # Nested past what can be checked.
    ("SELECT " + "(" * 5000 + "1" + ")" * 5000, "nested too deeply|can't read"),
    # Not SQL at all.
    ("", "empty"),
    ("please list the fighters", "can't read"),
]

POSTGRES_ONLY = [
    # Fine in SQLite, but not Postgres built-ins: there they'd reach the owner's own functions.
    ("SELECT typeof(a) FROM t", "TYPEOF"),
    ("SELECT strftime('%Y', a) FROM t", "isn't allowed"),
    ("SELECT x::my_enum FROM t", "cast"),
    # Two statements on a server with standard_conforming_strings off.
    ("SELECT $$a\\'; DELETE FROM t; --$$", "backslash"),
    ("SELECT 'a\\' FROM t", "backslash"),
]

SQLITE_ONLY = [
    ("PRAGMA writable_schema = 1", "only a SELECT"),
    ("ATTACH DATABASE 'other.db' AS other", "only a SELECT"),
    ("SELECT nextval('s')", "nextval"),
]

ACCEPTED = [
    "SELECT name, wins FROM fighters WHERE name = 'A'",
    "SELECT COUNT(*) FROM bouts WHERE winner = 'A'",
    "SELECT f.name, COUNT(b.id) AS n FROM fighters f JOIN bouts b ON b.winner = f.id "
    "GROUP BY f.name",
    "WITH recent AS (SELECT * FROM bouts ORDER BY held_on DESC LIMIT 5) SELECT * FROM recent",
    "SELECT name FROM fighters UNION SELECT name FROM retired",
    "SELECT MAX(held_on), MIN(held_on), AVG(rounds), SUM(rounds) FROM bouts",
    "SELECT LOWER(name), COALESCE(nickname, name), LENGTH(name) FROM fighters",
    "SELECT * FROM fighters WHERE name = ? AND weight_class = ?",
    "SELECT CASE WHEN wins > losses THEN 'winning' ELSE 'not' END FROM fighters",
    "SELECT name, RANK() OVER (ORDER BY wins DESC) FROM fighters",
    "SELECT CAST(wins AS INTEGER), ROUND(AVG(rounds), 1) FROM bouts GROUP BY wins",
    "SELECT * FROM bouts WHERE held_on > CURRENT_DATE OR winner IS NULL",
]


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize(("sql", "why"), REFUSED)
def test_anything_but_one_read_only_select_is_refused(sql: str, why: str, dialect: str) -> None:
    with pytest.raises(UnsafeQuery, match=why):
        check_query(sql, dialect)  # type: ignore[arg-type]


@pytest.mark.parametrize(("sql", "why"), POSTGRES_ONLY)
def test_names_postgres_doesnt_build_in_are_refused_there(sql: str, why: str) -> None:
    with pytest.raises(UnsafeQuery, match=why):
        check_query(sql, "postgres")


@pytest.mark.parametrize(("sql", "why"), SQLITE_ONLY)
def test_sqlites_own_statements_are_refused(sql: str, why: str) -> None:
    with pytest.raises(UnsafeQuery, match=why):
        check_query(sql, "sqlite")


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("sql", ACCEPTED)
def test_ordinary_reads_are_accepted(sql: str, dialect: str) -> None:
    checked = check_query(sql, dialect)  # type: ignore[arg-type]
    assert checked.sql  # runnable text, in the dialect


@pytest.mark.parametrize("dialect", DIALECTS)
def test_every_query_gets_a_row_limit(dialect: str) -> None:
    unlimited = check_query("SELECT name FROM fighters ORDER BY name", dialect)  # type: ignore[arg-type]
    assert f"LIMIT {MAX_ROWS + 1}" in unlimited.sql  # one extra row shows it was cut
    small = check_query("SELECT name FROM fighters LIMIT 5", dialect)  # type: ignore[arg-type]
    assert "LIMIT 5" in small.sql
    huge = check_query("SELECT name FROM fighters LIMIT 100000", dialect)  # type: ignore[arg-type]
    assert f"LIMIT {MAX_ROWS + 1}" in huge.sql and "100000" not in huge.sql
    union = check_query("SELECT a FROM x UNION SELECT a FROM y", dialect)  # type: ignore[arg-type]
    assert f"LIMIT {MAX_ROWS + 1}" in union.sql


def test_a_smaller_limit_can_be_asked_for() -> None:
    assert "LIMIT 11" in check_query("SELECT * FROM fighters", "sqlite", limit=10).sql


@pytest.mark.parametrize("dialect", DIALECTS)
def test_the_tables_a_query_reads_are_named_without_its_own_names(dialect: str) -> None:
    checked = check_query(
        "WITH recent AS (SELECT * FROM bouts) "
        "SELECT f.name FROM fighters f JOIN recent r ON r.winner = f.id "
        "WHERE f.id IN (SELECT fighter FROM rankings)",
        dialect,  # type: ignore[arg-type]
    )
    assert checked.tables == frozenset({"bouts", "fighters", "rankings"})


def test_a_schema_qualified_table_keeps_its_schema() -> None:
    checked = check_query("SELECT * FROM ufc.fighters JOIN cfb.teams ON true", "postgres")
    assert checked.tables == frozenset({"ufc.fighters", "cfb.teams"})


def test_the_refusal_lists_every_problem() -> None:
    with pytest.raises(UnsafeQuery) as refused:
        check_query("WITH g AS (DELETE FROM t RETURNING *) SELECT pg_sleep(1) FROM g", "postgres")
    assert len(refused.value.problems) == 2


@pytest.mark.parametrize("dialect", DIALECTS)
def test_what_runs_is_what_was_checked_without_comments(dialect: str) -> None:
    checked = check_query("SELECT 1 -- */ ; DELETE FROM t", dialect)  # type: ignore[arg-type]
    assert "DELETE" not in checked.sql and "--" not in checked.sql and "/*" not in checked.sql


def test_the_limit_asked_for_must_be_a_real_cap() -> None:
    for bad in (0, -2, MAX_ROWS + 1, 10**9):
        with pytest.raises(ValueError, match="limit"):
            check_query("SELECT * FROM fighters", "sqlite", limit=bad)


@pytest.mark.parametrize("dialect", DIALECTS)
def test_a_with_in_one_part_cant_hide_a_table_read_in_another(dialect: str) -> None:
    hidden = check_query(
        "SELECT * FROM secrets WHERE x IN (WITH secrets AS (SELECT 1) SELECT * FROM secrets)",
        dialect,  # type: ignore[arg-type]
    )
    assert "secrets" in hidden.tables
    shadowed = check_query(
        "WITH a AS (SELECT * FROM b) SELECT * FROM a, (WITH b AS (SELECT 1) SELECT * FROM b) z",
        dialect,  # type: ignore[arg-type]
    )
    assert "b" in shadowed.tables


def test_names_are_read_as_each_database_reads_them() -> None:
    assert check_query('SELECT * FROM "Fighters"', "postgres").tables == {"Fighters"}
    assert check_query("SELECT * FROM Fighters", "postgres").tables == {"fighters"}
    assert check_query('SELECT * FROM "Fighters"', "sqlite").tables == {"fighters"}
    three = check_query("SELECT * FROM otherdb.public.secrets", "postgres")
    assert three.tables == {"otherdb.public.secrets"}


def test_every_safe_function_is_one_sqlglot_has() -> None:
    """A misspelt name would allow nothing, quietly; a renamed class needs a fresh look."""
    from sqlglot import exp

    from newsroom_connectors.sql.checker import SAFE_FUNCTIONS

    missing = [name for name in SAFE_FUNCTIONS if not isinstance(getattr(exp, name, None), type)]
    assert missing == []


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT a FROM t LIMIT ALL",
        "SELECT a FROM t LIMIT 2 * 1000",
        "SELECT a FROM t LIMIT (SELECT 1000)",
        "SELECT a FROM t FETCH FIRST 1000 ROWS ONLY",
    ],
)
def test_a_limit_that_isnt_a_small_number_is_replaced_by_the_cap(sql: str, dialect: str) -> None:
    checked = check_query(sql, dialect)  # type: ignore[arg-type]
    assert checked.sql.endswith(f"LIMIT {MAX_ROWS + 1}")
    assert "1000" not in checked.sql and "ALL" not in checked.sql


@pytest.mark.parametrize("dialect", DIALECTS)
def test_an_offset_is_kept_and_a_set_operations_own_limit_stays_inside_the_cap(
    dialect: str,
) -> None:
    paged = check_query("SELECT a FROM t LIMIT 5 OFFSET 10", dialect)  # type: ignore[arg-type]
    assert "LIMIT 5" in paged.sql and "OFFSET 10" in paged.sql
    union = check_query("SELECT a FROM x UNION SELECT a FROM y LIMIT 100000", dialect)  # type: ignore[arg-type]
    assert union.sql.endswith(f"LIMIT {MAX_ROWS + 1}")  # the outer cap, whatever's inside
