"""What a database answer may be (ADR 0071): its values straight from the tables, joined only
along declared keys, each line one row's facts, labelled by source, with the rows it covers
said. Checked on the query as the checker writes it, in both dialects."""

import pytest

from newsroom_connectors.sql.checker import Dialect, Key, answer_labels, answer_scope, made_up

KEYS: dict[str, list[Key]] = {
    "sqlite": [("member_votes", ("member_id",), "members", ("id",)),
               ("member_votes", ("vote_id",), "votes", ("id",))],
    "postgres": [("public.member_votes", ("member_id",), "public.members", ("id",)),
                 ("public.member_votes", ("vote_id",), "public.votes", ("id",))],
}  # fmt: skip
PREFIX = {"sqlite": "", "postgres": "public."}
DIALECTS: tuple[Dialect, ...] = ("sqlite", "postgres")

ALONG_KEYS = ("SELECT v.title, COUNT(mv.member_id) FROM {p}votes AS v JOIN {p}member_votes AS mv "
              "ON mv.vote_id = v.id WHERE mv.choice = 'yes' GROUP BY v.title")  # fmt: skip

REFUSED = {
    "a constant": "SELECT 'passed' AS result FROM {p}votes AS v",
    "a computed value": "SELECT UPPER(v.result) FROM {p}votes AS v",
    "no table": "SELECT 1",
    "a WITH": "WITH x AS (SELECT v.title FROM {p}votes AS v) SELECT x.title FROM x",
    "a subquery": "SELECT v.title FROM {p}votes AS v WHERE v.id IN "
    "(SELECT mv.vote_id FROM {p}member_votes AS mv)",
    "a cross join": "SELECT m.name, mv.choice FROM {p}members AS m "
    "CROSS JOIN {p}member_votes AS mv",
    "not the key": "SELECT m.name, mv.choice FROM {p}members AS m JOIN {p}member_votes AS mv "
    "ON mv.vote_id = m.id",
    "a self-join": "SELECT a.choice FROM {p}member_votes AS a JOIN {p}member_votes AS b "
    "ON a.vote_id = b.vote_id",
    "a repeated sum": "SELECT SUM(v.id) FROM {p}votes AS v JOIN {p}member_votes AS mv "
    "ON mv.vote_id = v.id",
    "not grouped": "SELECT m.name, COUNT(m.id) FROM {p}members AS m",
    "grouped, not returned": "SELECT COUNT(m.id) FROM {p}members AS m GROUP BY m.ward",
    "min beside a count": "SELECT MIN(m.name), COUNT(m.id) FROM {p}members AS m",
}  # fmt: skip


@pytest.mark.parametrize("dialect", DIALECTS)
def test_an_answer_along_the_keys_is_plain_labelled_and_scoped(dialect: Dialect) -> None:
    p, keys = PREFIX[dialect], KEYS[dialect]
    sql = ALONG_KEYS.format(p=p)
    assert made_up(sql, dialect, keys) == []
    assert answer_labels(sql, dialect, keys) == (f"{p}votes.title",
                                                 f"COUNT({p}member_votes.member_id)")  # fmt: skip
    assert answer_scope(sql, dialect, keys) == f"only rows where {p}member_votes.choice = 'yes'"


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("name", list(REFUSED))
def test_an_answer_that_could_say_what_the_tables_dont_hold_is_refused(
    dialect: Dialect, name: str
) -> None:
    assert made_up(REFUSED[name].format(p=PREFIX[dialect]), dialect, KEYS[dialect]), name


def test_with_no_declared_keys_no_join_is_plain() -> None:
    assert made_up(ALONG_KEYS.format(p=""), "sqlite", [])


def test_a_join_filter_and_a_limit_are_said_but_the_key_is_not() -> None:
    sql = ("SELECT m.name FROM members AS m JOIN member_votes AS mv ON mv.member_id = m.id "
           "AND mv.choice = 'no' ORDER BY m.name LIMIT 1")  # fmt: skip
    assert answer_scope(sql, "sqlite", KEYS["sqlite"]) == (
        "only joined rows where member_votes.choice = 'no'; at most 1 rows, ordered by members.name"
    )
