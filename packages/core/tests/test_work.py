"""Showing the work (ADR 0071): a story's database steps from its events and the query log."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from newsroom_core.connections import Connections
from newsroom_core.home import Home, open_home
from newsroom_core.queries import BeatQueries
from newsroom_core.work import MAX_SHOWN, data_work
from newsroom_memory.beats import BeatRecords, BeatRow
from newsroom_memory.events import EventLog
from newsroom_schema.connection import Connection

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
CITY_HALL_SQL = Path(__file__).parents[3] / "beats/examples/city-hall/data/city-hall.sql"


@pytest.fixture
def home(tmp_path: Path) -> Home:
    home = open_home(tmp_path / "home")
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.executescript(CITY_HALL_SQL.read_text())
    connections = Connections(home)
    connections.add(Connection(name="hall", kind="sqlite", path=str(tmp_path / "hall.db")), None,
                    NOW)  # fmt: skip
    connections.read_schema("hall", NOW)
    connections.set_sampling("hall", True, NOW)
    BeatRecords(home.engine).save(BeatRow("city-hall", {}, {}, [], ""), NOW)
    connections.attach("hall", "city-hall", NOW)
    return home


def test_each_check_and_need_is_a_step_with_its_answers_rows_labelled_by_source(home: Home) -> None:
    asked = BeatQueries(home, "city-hall").ask(
        "hall", "SELECT m.name AS who, mv.choice FROM member_votes mv JOIN members m "
        "ON m.id = mv.member_id WHERE mv.vote_id = 5531", NOW)  # fmt: skip
    ref = asked.answer.id
    events = EventLog(home.engine)
    events.record("st_x", "research_gaps", NOW, asked=["How did each member vote?", "Pay?"],
                  found=[{"need": "How did each member vote?", "answer": ref, "sql": "S",
                          "tries": ["no such column: vote"]}],
                  open=["Pay?"], unasked=["Later?"])  # fmt: skip
    events.record("st_x", "checked_against_data", NOW, claim="Brooks voted yes",
                  label="supported", sql="S", tries=[], answer=ref)  # fmt: skip
    events.record("st_x", "checked_against_data", NOW, claim="The mood is good",
                  label="not_enough_info", sql=None, tries=[], answer=None)  # fmt: skip
    events.record("st_x", "not_checked_against_data", NOW, claim="Ninth", reason="over 8")
    steps = data_work(home, events.history("st_x"))
    assert [(s.kind, s.text, s.label) for s in steps] == [
        ("researched", "How did each member vote?", "found"), ("researched", "Pay?", "open"),
        ("researched", "Later?", "unasked"), ("checked", "Brooks voted yes", "supported"),
        ("checked", "The mood is good", "not_enough_info"),
        ("checked", "Ninth", "not_checked")]  # fmt: skip
    found = steps[0]
    assert found.tries == ("no such column: vote",) and found.answer is not None
    shown = found.answer
    assert shown.columns == ("members.name", "member_votes.choice")  # never the alias "who"
    assert set(shown.rows) == {
        ("Maria Alvarez", "yes"),
        ("Dev Okafor", "no"),
        ("Lena Brooks", "yes"),
    }
    assert shown.scope == "only rows where member_votes.vote_id = 5531" and shown.runs == 1
    assert steps[3].answer == shown and steps[4].answer is None and steps[5].why == "over 8"


def test_the_rows_shown_are_those_the_story_was_checked_against(home: Home) -> None:
    from newsroom_memory.queries import QueryLog, QueryRun

    ref, log = "q_1111111111111111", QueryLog(home.engine)
    for n, (hash_, rows) in enumerate([("h1", (("6",),)), ("h2", (("7",),))]):
        at = NOW.replace(hour=12 + n)
        log.add(QueryRun(ref, "city-hall", "hall", "SELECT v.id FROM votes v", (), at, hash_,
                         "f", ("id",), rows, False, ()))  # fmt: skip
    EventLog(home.engine).record("st_p", "checked_against_data", NOW, claim="c",
                                 label="supported", sql="S", tries=[], answer=ref)  # fmt: skip
    [pinned] = data_work(home, EventLog(home.engine).history("st_p"), {ref: "h1"})
    assert pinned.answer is not None and pinned.answer.rows == (("6",),)
    assert pinned.answer.as_checked and pinned.answer.changed_since
    [newest] = data_work(home, EventLog(home.engine).history("st_p"))
    assert newest.answer is not None and newest.answer.rows == (("7",),)
    assert not newest.answer.as_checked and not newest.answer.changed_since


def test_an_odd_event_is_left_out_never_the_page(home: Home) -> None:
    events = EventLog(home.engine)
    events.record("st_o", "checked_against_data", NOW, claim="c", label="", sql=3)
    events.record("st_o", "checked_against_data", NOW, claim="d", label="supported", sql=3)
    events.record("st_o", "research_gaps", NOW, found="oops", open=None, unasked="abc")
    [step] = data_work(home, events.history("st_o"))
    assert step.text == "d" and step.sql is None


def test_a_long_answer_shows_its_first_rows_and_counts_the_rest(home: Home) -> None:
    rows = ",".join(f"({i}, 'Vote {i}', '2026-01-01', 'passed')" for i in range(1, 31))
    hall = Connections(home).get("hall")
    assert hall.path
    with sqlite3.connect(hall.path) as db:
        db.execute(f"INSERT INTO votes VALUES {rows}")
    ref = BeatQueries(home, "city-hall").ask("hall", "SELECT v.title FROM votes v", NOW).answer.id
    EventLog(home.engine).record("st_y", "checked_against_data", NOW, claim="c",
                                 label="supported", sql="S", tries=[], answer=ref)  # fmt: skip
    [step] = data_work(home, EventLog(home.engine).history("st_y"))
    assert step.answer is not None and len(step.answer.rows) == MAX_SHOWN
    assert step.answer.more == 32 - MAX_SHOWN


def test_an_answer_with_no_logged_run_shows_the_step_alone(home: Home) -> None:
    gone = "q_0000000000000000"
    EventLog(home.engine).record("st_z", "checked_against_data", NOW, claim="c",
                                 label="supported", sql="S", tries=[], answer=gone)  # fmt: skip
    [step] = data_work(home, EventLog(home.engine).history("st_z"))
    assert step.answer is None and step.sql == "S"


def test_a_step_shows_what_its_verdict_rests_on_and_the_gates_own_reading(home: Home) -> None:
    """The judge's span, and its rows marked only when the rows shown are the ones it read."""
    from newsroom_memory.queries import QueryLog, QueryRun

    ref, log = "q_2222222222222222", QueryLog(home.engine)
    for n, (hash_, rows) in enumerate([("h1", (("Transit", "passed"),)),
                                       ("h2", (("Transit", "failed"),))]):  # fmt: skip
        log.add(QueryRun(ref, "city-hall", "hall", "SELECT v.title, v.result FROM votes v", (),
                         NOW.replace(hour=12 + n), hash_, "f", ("title", "result"), rows, False,
                         ()))  # fmt: skip
    events = EventLog(home.engine)
    events.record("st_s", "checked_against_data", NOW, claim="It passed", label="supported",
                  sql="S", tries=[], answer=ref, span="result: passed", rests_on=[1],
                  rows_hash="h1")  # fmt: skip
    events.record("st_s", "judged_against_data", NOW, claims=[
        {"claim": "It passed", "answer": ref, "label": "contradicts", "span": "result: failed",
         "rests_on": [1], "rows_hash": "h2"},
        {"claim": "Odd", "answer": 7}, "not a claim"])  # fmt: skip
    checked, verified = data_work(home, events.history("st_s"), {ref: "h1"})
    assert (checked.span, checked.rests_on, checked.read_rows) == ("result: passed", (1,), True)
    assert checked.answer is not None and checked.answer.rows == (("Transit", "passed"),)
    # The gate read the newer rows; the step shows the rows it read, and marks them
    assert (verified.kind, verified.text, verified.label) == ("verified", "It passed",
                                                              "contradicted")  # fmt: skip
    assert verified.span == "result: failed" and verified.rests_on == (1,)
    assert verified.answer is not None and verified.answer.rows == (("Transit", "failed"),)
    # Intended: a check shows the rows it read, even once the story was checked against newer
    # ones, so its span and marks always match what it judged
    [own] = data_work(home, events.history("st_s")[:1], {ref: "h2"})
    assert own.answer is not None and own.answer.rows == (("Transit", "passed"),)
    assert own.read_rows and own.rests_on == (1,)
    # Rows no logged run holds: the newest are shown, never marked; the span stays
    events.record("st_t", "checked_against_data", NOW, claim="It passed", label="supported",
                  sql="S", tries=[], answer=ref, span="result: passed", rests_on=[1],
                  rows_hash="h9")  # fmt: skip
    [stale] = data_work(home, events.history("st_t"), {ref: "h9"})
    assert stale.span == "result: passed" and stale.rests_on == () and not stale.read_rows
    assert stale.answer is not None and stale.answer.rows == (("Transit", "failed"),)


def test_an_answer_shows_the_meanings_of_what_it_read_confirmed_or_not(home: Home) -> None:
    """The column meanings a verdict relied on (docs/memory.md, Showing the work): each column
    the answer read, with its meaning as the dictionary holds it now, confirmed or inferred."""
    from newsroom_connectors.dictionary import merge_draft
    from newsroom_memory.queries import QueryLog, QueryRun
    from newsroom_schema.dictionary import ColumnMeaning, Dictionary, TableMeaning

    draft = Dictionary(connection="hall", version=0, tables=[TableMeaning(
        name="votes", state="inferred", columns=[
            ColumnMeaning(name="result", meaning="how the vote came out", state="inferred"),
            ColumnMeaning(name="title", meaning="what was voted on",
                          state="inferred")])])  # fmt: skip
    connections = Connections(home)
    connections.change_dictionary("hall", lambda d: merge_draft(d, draft, fold=True), NOW)
    from newsroom_connectors.dictionary import confirm

    connections.change_dictionary("hall", lambda d: confirm(d, "votes", "result", fold=True),
                                  NOW)  # fmt: skip
    ref = "q_3333333333333333"
    QueryLog(home.engine).add(QueryRun(
        ref, "city-hall", "hall", "SELECT v.title, v.result, v.held_on FROM votes v", (), NOW,
        "h1", "f", ("title", "result", "held_on"), (("Transit", "passed", "2026-11-18"),),
        False, ("votes.title", "votes.result", "votes.held_on", "votes.result", "title",
                "votes.")))  # fmt: skip
    EventLog(home.engine).record("st_m", "checked_against_data", NOW, claim="It passed",
                                 label="supported", sql="S", tries=[], answer=ref)  # fmt: skip
    [step] = data_work(home, EventLog(home.engine).history("st_m"))
    assert step.answer is not None
    assert [(m.column, m.meaning, m.state) for m in step.answer.meanings] == [
        ("votes.title", "what was voted on", "inferred"),
        ("votes.result", "how the vote came out", "confirmed"),
        ("votes.held_on", "", "none")]  # fmt: skip
