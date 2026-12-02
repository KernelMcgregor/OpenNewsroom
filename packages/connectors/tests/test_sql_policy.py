"""The owner's usage policy for a connection (ADR 0069; the owner's rules, 2026-12-01): sampling
off until turned on; a column not sampled is never queried; an excluded table is as if it didn't
exist; new names wait for review; excluding a bridge says which join it breaks. Enforced by the
checker, and inside SQLite by the runner's authorizer, never by a prompt."""

import sqlite3
from pathlib import Path

import pytest

from newsroom_connectors.sql.checker import UnsafeQuery, check_query
from newsroom_connectors.sql.policy import UsagePolicy, broken_joins, usable
from newsroom_connectors.sql.runners import QueryFailed, SqliteRunner
from newsroom_schema.database_schema import DatabaseSchema

FIXTURE = Path(__file__).parents[3] / "beats" / "examples" / "city-hall" / "data" / "city-hall.sql"
ON = UsagePolicy(sampling=True)


@pytest.fixture
def hall(tmp_path: Path) -> Path:
    path = tmp_path / "hall.db"
    with sqlite3.connect(path) as db:
        db.executescript(FIXTURE.read_text())
    return path


@pytest.fixture
def schema(hall: Path) -> DatabaseSchema:
    return SqliteRunner(hall).read_schema()


def test_nothing_is_usable_until_sampling_is_on(schema: DatabaseSchema) -> None:
    assert usable(schema, UsagePolicy(), "sqlite") == {}
    with pytest.raises(UnsafeQuery, match="turn on sampling"):
        check_query("SELECT name FROM members", "sqlite", readable={})


def test_with_sampling_on_every_included_column_is_usable(schema: DatabaseSchema) -> None:
    can = usable(schema, ON, "sqlite")
    assert can["members"] == ["id", "name", "title", "ward", "email"]
    assert "vote_tallies" in can  # a view over usable tables


def test_a_switched_off_column_is_never_queried(schema: DatabaseSchema) -> None:
    can = usable(schema, UsagePolicy(sampling=True, off_columns=frozenset({"members.email"})),
                 "sqlite")  # fmt: skip
    assert "email" not in can["members"]
    ok = check_query("SELECT name FROM members WHERE ward = 3", "sqlite", readable=can)
    assert ok.sql
    for sql in (
        "SELECT email FROM members",
        "SELECT name FROM members WHERE email LIKE '%x'",
        "WITH x AS (SELECT email AS e FROM members) SELECT e FROM x",
        "SELECT (SELECT max(email) FROM members) FROM votes",
        "SELECT m.email FROM members m JOIN member_votes mv ON mv.member_id = m.id",
    ):
        with pytest.raises(UnsafeQuery):
            check_query(sql, "sqlite", readable=can)
    star = check_query("SELECT * FROM members", "sqlite", readable=can)
    assert "email" not in star.sql and "name" in star.sql  # * is what may be read, written out
    pg_star = check_query("SELECT * FROM hall.members", "postgres",
                          readable={"hall.members": ["id", "name"]})  # fmt: skip
    assert "email" not in pg_star.sql and "*" not in pg_star.sql


def test_an_excluded_table_is_as_if_it_didnt_exist(schema: DatabaseSchema) -> None:
    policy = UsagePolicy(sampling=True, excluded_tables=frozenset({"members"}))
    can = usable(schema, policy, "sqlite")
    assert "members" not in can
    for sql in (
        "SELECT count(*) FROM members",
        "SELECT 1 FROM votes WHERE EXISTS (SELECT 1 FROM members)",
        "SELECT * FROM votes JOIN members ON members.id = votes.id",
    ):
        with pytest.raises(UnsafeQuery, match="members"):
            check_query(sql, "sqlite", readable=can)


def test_a_view_over_something_hidden_is_hidden_too(schema: DatabaseSchema) -> None:
    hidden_base = usable(schema, UsagePolicy(sampling=True,
                                             excluded_tables=frozenset({"member_votes"})),
                         "sqlite")  # fmt: skip
    assert "vote_tallies" not in hidden_base
    off_in_base = usable(schema, UsagePolicy(sampling=True,
                                             off_columns=frozenset({"member_votes.choice"})),
                         "sqlite")  # fmt: skip
    assert "vote_tallies" not in off_in_base  # it could show the hidden column renamed


def test_names_waiting_for_review_are_never_used(schema: DatabaseSchema) -> None:
    waiting = UsagePolicy(sampling=True, pending=frozenset({"votes", "members.ward"}))
    can = usable(schema, waiting, "sqlite")
    assert "votes" not in can and "ward" not in can["members"]


def test_excluding_a_bridge_says_which_join_it_breaks(schema: DatabaseSchema) -> None:
    bridge = UsagePolicy(sampling=True, excluded_tables=frozenset({"member_votes"}))
    assert broken_joins(schema, bridge) == [
        "members and votes can no longer be joined through member_votes"
    ]
    key_off = UsagePolicy(sampling=True, off_columns=frozenset({"member_votes.vote_id"}))
    assert broken_joins(schema, key_off) == [
        "member_votes.vote_id is switched off, so member_votes can't be joined to votes"
    ]
    assert broken_joins(schema, ON) == []


def test_the_engine_holds_the_policy_inside_sqlite_too(hall: Path, schema: DatabaseSchema) -> None:
    """The authorizer, under the checker: a hidden column can't be read even by SQL the checker
    never saw, nor through a view."""
    can = usable(schema, UsagePolicy(sampling=True, off_columns=frozenset({"members.email"})),
                 "sqlite")  # fmt: skip
    runner = SqliteRunner(hall, usable=can)
    assert runner._execute("SELECT name FROM members").rows
    for sql in ("SELECT email FROM members", "SELECT * FROM members"):
        with pytest.raises(QueryFailed, match="email"):
            runner._execute(sql)
    gone = SqliteRunner(hall, usable=usable(schema, UsagePolicy(
        sampling=True, excluded_tables=frozenset({"member_votes"})), "sqlite"))  # fmt: skip
    with pytest.raises(QueryFailed, match="member_votes"):
        gone._execute("SELECT * FROM vote_tallies")  # the view reads the excluded table
    with pytest.raises(QueryFailed, match="member_votes"):
        gone._execute("SELECT count(*) FROM member_votes")


def test_postgres_queries_name_their_schema() -> None:
    can = {"hall.members": ["id", "name"]}
    assert check_query("SELECT name FROM hall.members", "postgres", readable=can).sql
    with pytest.raises(UnsafeQuery, match="schema"):
        check_query("SELECT name FROM members", "postgres", readable=can)


def test_a_whole_row_can_never_be_read() -> None:
    """On Postgres an alias alone is the whole row, hidden columns too."""
    can = {"hall.members": ["id"]}
    for sql in ("SELECT m FROM hall.members m", "SELECT CAST(m AS TEXT) FROM hall.members m",
                "SELECT array_agg(m) FROM hall.members m", "SELECT (m.*)::text FROM hall.members m",
                "SELECT count(m.*) FROM hall.members m",
                "SELECT m.id FROM hall.members m WHERE m.* IS NOT NULL",
                "SELECT m.id FROM hall.members m ORDER BY m.*",
                "SELECT m.id FROM hall.members m WHERE (m.*)::text LIKE '%x%'"):  # fmt: skip
        with pytest.raises(UnsafeQuery):
            check_query(sql, "postgres", readable=can)


def test_a_tables_columns_cant_be_renamed_into_view() -> None:
    """Postgres gives `m(name)` to the table's real columns in order, hidden ones too."""
    can = {"public.m": ["id", "name"]}
    for sql in ("SELECT * FROM public.m AS x(name)", "SELECT m.id FROM public.m AS m(name, x, id)",
                "SELECT id FROM public.m AS m(id)"):  # fmt: skip
        with pytest.raises(UnsafeQuery, match="renamed"):
            check_query(sql, "postgres", readable=can)
    # A subquery's or a CTE's columns can be named: what's inside them is checked
    assert check_query("SELECT s.a FROM (SELECT m.id FROM public.m m) AS s(a)", "postgres",
                       readable=can).sql  # fmt: skip


def test_an_outputs_name_orders_only_alone() -> None:
    """Inside an expression Postgres reads the name as the table's column, hidden or not."""
    can = {"public.m": ["id", "name"]}
    for sql in (
        "SELECT id AS secret FROM public.m ORDER BY CASE WHEN secret > 'm' THEN 0 ELSE 1 END",
        'SELECT id AS secret FROM public.m ORDER BY secret COLLATE "C"',
        "SELECT id AS secret FROM public.m ORDER BY -secret",
        "SELECT id AS secret FROM public.m ORDER BY secret IS NULL",
    ):
        with pytest.raises(UnsafeQuery):
            check_query(sql, "postgres", readable=can)
    assert check_query("SELECT id AS secret FROM public.m ORDER BY secret DESC", "postgres",
                       readable=can).sql  # fmt: skip


def test_a_hidden_column_cant_hide_in_having() -> None:
    can = {"hall.members": ["id", "name"]}
    for sql in (
        "SELECT m.id, max(m.name) FROM hall.members m GROUP BY m.id HAVING max(ssn) > '0'",
        "SELECT m.id FROM hall.members m GROUP BY m.id HAVING max(m) IS NOT NULL",
    ):
        with pytest.raises(UnsafeQuery):
            check_query(sql, "postgres", readable=can)
    with pytest.raises(UnsafeQuery):
        check_query("SELECT id FROM members GROUP BY id HAVING max(email) > ''", "sqlite",
                    readable={"members": ["id", "name"]})  # fmt: skip
    # An output's own name still orders, and counts in HAVING
    assert check_query("SELECT m.id AS x FROM hall.members m ORDER BY x", "postgres",
                       readable=can).sql  # fmt: skip
    counted = ("SELECT m.name, count(*) AS c FROM hall.members m GROUP BY m.name "
               "HAVING count(*) > 1 ORDER BY c DESC")  # fmt: skip
    assert check_query(counted, "postgres", readable=can).sql


def test_a_view_over_a_view_over_something_hidden_is_hidden() -> None:
    schema = DatabaseSchema.model_validate({"tables": [
        {"name": "secret", "kind": "table", "foreign_keys": [],
         "columns": [{"name": "x", "type": "INT", "nullable": True, "primary_key": False}]},
        {"name": "b_view", "kind": "view", "foreign_keys": [], "reads": ["secret"],
         "columns": [{"name": "x", "type": "INT", "nullable": True, "primary_key": False}]},
        {"name": "a_view", "kind": "view", "foreign_keys": [], "reads": ["b_view"],
         "columns": [{"name": "x", "type": "INT", "nullable": True, "primary_key": False}]},
    ]})  # fmt: skip
    can = usable(schema, UsagePolicy(sampling=True, excluded_tables=frozenset({"secret"})),
                 "sqlite")  # fmt: skip
    assert can == {}


def test_a_table_with_every_column_off_doesnt_stop_the_others(schema: DatabaseSchema) -> None:
    off = frozenset({"votes.id", "votes.title", "votes.held_on", "votes.result"})
    can = usable(schema, UsagePolicy(sampling=True, off_columns=off), "sqlite")
    assert "votes" not in can
    assert check_query("SELECT name FROM members", "sqlite", readable=can).sql


def test_mixed_case_postgres_columns_keep_their_case() -> None:
    can = {"hall.members": ["id", "FullName"]}
    star = check_query("SELECT * FROM hall.members", "postgres", readable=can)
    assert '"FullName"' in star.sql
    assert check_query('SELECT "FullName" FROM hall.members', "postgres", readable=can).sql


def test_a_natural_join_is_refused_and_a_referenced_key_off_is_said(
    schema: DatabaseSchema,
) -> None:
    can = usable(schema, ON, "sqlite")
    with pytest.raises(UnsafeQuery, match="NATURAL"):
        check_query("SELECT name FROM members NATURAL JOIN votes", "sqlite", readable=can)
    key_off = UsagePolicy(sampling=True, off_columns=frozenset({"members.id"}))
    assert "members.id is switched off, so member_votes can't be joined to members" in (
        broken_joins(schema, key_off)
    )


def test_a_generated_column_hides_with_what_it_shows() -> None:
    """`up = upper(secret)` would show a switched-off `secret` under another name."""
    schema = DatabaseSchema.model_validate({"tables": [{"schema": "p", "name": "g", "kind": "table",
        "foreign_keys": [], "columns": [
            {"name": "id", "type": "int", "nullable": False, "primary_key": True},
            {"name": "secret", "type": "text", "nullable": True, "primary_key": False},
            {"name": "up", "type": "text", "nullable": True, "primary_key": False,
             "generated": True}]}]})  # fmt: skip
    assert usable(schema, UsagePolicy(sampling=True), "postgres") == {"p.g": ["id", "secret", "up"]}
    off = UsagePolicy(sampling=True, off_columns=frozenset({"p.g.secret"}))
    assert usable(schema, off, "postgres") == {"p.g": ["id"]}


def test_on_sqlite_a_choice_holds_whatever_the_case() -> None:
    """SQLite ignores case: renaming `Wards` to `wards` never lets the excluded table back in."""
    column = {"name": "id", "type": "INTEGER", "nullable": False, "primary_key": True}
    schema = DatabaseSchema.model_validate({"tables": [
        {"name": "wards", "kind": "table", "foreign_keys": [], "columns": [
            column, {"name": "note", "type": "TEXT", "nullable": True, "primary_key": False}]},
    ]})  # fmt: skip
    excluded = UsagePolicy(sampling=True, excluded_tables=frozenset({"Wards"}))
    assert usable(schema, excluded, "sqlite") == {}
    off = UsagePolicy(sampling=True, off_columns=frozenset({"WARDS.Note"}))
    assert usable(schema, off, "sqlite") == {"wards": ["id"]}


def test_a_checked_query_says_which_columns_it_reads() -> None:
    """For the gate (ADR 0071): a claim is held to the meaning of every column its query read."""
    can = {"members": ["id", "name", "ward"], "votes": ["id", "title"]}
    checked = check_query("SELECT m.name, count(*) FROM members m JOIN votes v ON v.id = m.id "
                          "WHERE m.ward = 3 GROUP BY m.name", "sqlite", readable=can)  # fmt: skip
    assert checked.reads == ("members.id", "members.name", "members.ward", "votes.id")
    star = check_query("SELECT * FROM votes", "sqlite", readable=can)
    assert star.reads == ("votes.id", "votes.title")
    assert check_query("SELECT 1", "sqlite").reads == ()
