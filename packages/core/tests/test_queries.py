"""A beat's questions to its databases (ADR 0071): asked through its own policy-bound runner,
logged, and read again before checking: changed rows, an answer the owner's choices no longer
allow, and an answer resting on what isn't confirmed are each said."""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from newsroom_connectors.sql.checker import UnsafeQuery
from newsroom_core.connections import ConnectionProblem, Connections
from newsroom_core.home import Home, open_home
from newsroom_core.queries import BeatQueries, query_id
from newsroom_memory.beats import BeatRecords, BeatRow
from newsroom_memory.queries import QueryLog
from newsroom_schema.connection import Connection

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
CITY_HALL_SQL = Path(__file__).parents[3] / "beats/examples/city-hall/data/city-hall.sql"
WARD = "SELECT name FROM members WHERE ward = ?"


@pytest.fixture
def home(tmp_path: Path) -> Home:
    return open_home(tmp_path / "home")


@pytest.fixture
def hall(home: Home, tmp_path: Path) -> Connections:
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.executescript(CITY_HALL_SQL.read_text())
    connections = Connections(home)
    connections.add(Connection(name="hall", kind="sqlite", path=str(tmp_path / "hall.db")), None,
                    NOW)  # fmt: skip
    connections.read_schema("hall", NOW)
    connections.set_sampling("hall", True, NOW)
    BeatRecords(home.engine).save(BeatRow("city-hall", {}, {}, [], ""), NOW)
    connections.attach("hall", "city-hall", NOW)
    return connections


def test_a_question_is_asked_for_the_beat_and_logged(home: Home, hall: Connections) -> None:
    asked = BeatQueries(home, "city-hall").ask("hall", WARD, NOW, (3,))
    answer = asked.answer
    assert answer.id == query_id("hall", answer.sql, (3,)) and answer.id.startswith("q_")
    assert asked.rows == (("Maria Alvarez",),) and answer.reads == ["members.name", "members.ward"]
    assert answer.params == [3] and answer.structure
    (run,) = QueryLog(home.engine).runs(answer.id)
    assert run.rows == (("Maria Alvarez",),) and run.beat == "city-hall"
    # The same question is the same answer
    assert BeatQueries(home, "city-hall").ask("hall", WARD, LATER, (3,)).answer.id == answer.id


def test_what_the_beat_cant_read_it_cant_ask(home: Home, hall: Connections) -> None:
    hall.switch_column("hall", "members.email", False, NOW)
    with pytest.raises(UnsafeQuery):
        BeatQueries(home, "city-hall").ask("hall", "SELECT email FROM members", NOW)
    with pytest.raises(ConnectionProblem, match="isn't attached"):
        BeatQueries(home, "transit").ask("hall", WARD, NOW, (3,))


def test_an_answer_read_again_says_what_changed_and_what_isnt_confirmed(
    home: Home, hall: Connections, tmp_path: Path
) -> None:
    queries = BeatQueries(home, "city-hall")
    answer = queries.ask("hall", WARD, NOW, (3,)).answer
    (now,) = queries.recheck([answer], LATER).values()
    assert now.rows == (("Maria Alvarez",),) and not now.changed and not now.gone
    assert "what members holds isn't confirmed" in now.review
    assert "it reads members.ward, whose meaning isn't confirmed" in now.review
    hall.describe("hall", "members", NOW, kind="records", description="council members")
    hall.describe("hall", "members.name", NOW, meaning="full name")
    hall.describe("hall", "members.ward", NOW, meaning="council ward")
    (confirmed,) = queries.recheck([answer], LATER).values()
    assert confirmed.review == ()
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("UPDATE members SET name = 'Maria Alvarez-Ruiz' WHERE ward = 3")
    (moved,) = queries.recheck([answer], LATER).values()
    assert moved.changed and moved.rows == (("Maria Alvarez-Ruiz",),)


def test_an_answer_the_owners_choices_no_longer_allow_is_gone(
    home: Home, hall: Connections
) -> None:
    queries = BeatQueries(home, "city-hall")
    answer = queries.ask("hall", WARD, NOW, (3,)).answer
    hall.switch_column("hall", "members.ward", False, NOW)
    (off,) = queries.recheck([answer], LATER).values()
    assert "no longer allow" in off.gone and off.rows == ()
    hall.switch_column("hall", "members.ward", True, NOW)
    hall.detach("hall", "city-hall")
    (detached,) = queries.recheck([answer], LATER).values()
    assert "isn't attached" in detached.gone


def test_a_models_output_and_a_changed_structure_need_a_person(
    home: Home, hall: Connections, tmp_path: Path
) -> None:
    queries = BeatQueries(home, "city-hall")
    answer = queries.ask("hall", "SELECT title FROM votes", NOW).answer
    hall.describe("hall", "votes", NOW, kind="model_output", description="predicted votes")
    hall.describe("hall", "votes.title", NOW, meaning="what was voted on")
    (predicted,) = queries.recheck([answer], LATER).values()
    assert any("a model's output" in r for r in predicted.review)
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("ALTER TABLE votes ADD COLUMN notes TEXT")
    hall.read_schema("hall", LATER)
    hall.include_everything("hall", LATER)
    (changed,) = queries.recheck([answer], LATER).values()
    assert "the database's structure changed since it first ran" in changed.review


def test_a_cut_answer_needs_a_person_and_a_changed_query_isnt_its_id(
    home: Home, hall: Connections, tmp_path: Path
) -> None:
    from newsroom_schema.story import QueryAnswer

    queries = BeatQueries(home, "city-hall")
    big = 9007199254740993  # past what a float holds exactly
    answer = queries.ask("hall", "SELECT name FROM members WHERE id < ?", NOW, (big,)).answer
    kept = QueryAnswer.model_validate_json(answer.model_dump_json())  # as the ledger keeps it
    assert kept.params == [big] and queries.recheck([kept], LATER)[kept.id].gone == ""
    tampered = answer.model_copy(update={"sql": answer.sql.replace("<", "<=")})
    (gone,) = queries.recheck([tampered], LATER).values()
    assert gone.gone == "its query isn't the one its id names"
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.executemany("INSERT INTO members (id, name) VALUES (?, ?)",
                       [(100 + n, f"Member {n}") for n in range(250)])  # fmt: skip
    many = queries.ask("hall", "SELECT name FROM members", NOW).answer
    (cut,) = queries.recheck([many], LATER).values()
    assert any("was cut at" in r for r in cut.review)


def test_a_re_read_logs_the_owners_rows_only_when_they_changed(
    home: Home, hall: Connections, tmp_path: Path
) -> None:
    queries = BeatQueries(home, "city-hall")
    answer = queries.ask("hall", WARD, NOW, (3,)).answer
    queries.recheck([answer], LATER)
    queries.recheck([answer], LATER)
    assert len(QueryLog(home.engine).runs(answer.id)) == 1  # the same rows: no new copy
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("UPDATE members SET name = 'Maria Alvarez-Ruiz' WHERE ward = 3")
    queries.recheck([answer], LATER)
    assert len(QueryLog(home.engine).runs(answer.id)) == 2


def test_a_re_read_that_fails_unexpectedly_blocks_never_crashes(
    home: Home, hall: Connections, monkeypatch: pytest.MonkeyPatch
) -> None:
    queries = BeatQueries(home, "city-hall")
    answer = queries.ask("hall", WARD, NOW, (3,)).answer

    def broken(*_: object) -> None:
        raise RuntimeError("something odd")

    monkeypatch.setattr(queries, "_doubts", broken)
    (failed,) = queries.recheck([answer], LATER).values()
    assert failed.gone == "it couldn't be read again (RuntimeError)"


def _scripted(sql: str | None, label: str = "supports") -> Any:
    from newsroom_agents.models import ModelTask, ScriptedModel

    def judged(task: ModelTask) -> dict[str, Any]:
        blocks = [d for d in task.data if d.id != "claim" and not d.id.endswith(".about")]
        return {"labels": [{"id": d.id, "label": label, "span": d.text} for d in blocks]}

    written = {"sql": sql, "why": "no table is about it"}
    return ScriptedModel({"db.write_sql": [written, written], "judge.claim": judged})


def test_a_claim_is_checked_against_the_beats_database(home: Home, hall: Connections) -> None:
    from newsroom_core.queries import BeatDatabase

    database = BeatDatabase(home, "city-hall", _scripted(
        "SELECT title, result, held_on FROM votes WHERE title = 'Transit budget'"))  # fmt: skip
    assert database.attached()
    got = database.check("The transit budget vote passed on 2026-11-18", NOW)
    assert got is not None and got.label == "supported" and got.answer.id.startswith("q_")
    assert QueryLog(home.engine).runs(got.answer.id)  # what ran is logged
    # A claim no usable table is about: nothing is asked
    assert BeatDatabase(home, "city-hall", _scripted(None)).check(
        "The quarterback threw for 300 yards", NOW) is None  # fmt: skip
    assert not BeatDatabase(home, "transit", _scripted(None)).attached()


def test_a_query_the_policy_refuses_is_never_run_and_is_not_enough_info(
    home: Home, hall: Connections
) -> None:
    from newsroom_core.queries import BeatDatabase

    hall.switch_column("hall", "members.email", False, NOW)
    database = BeatDatabase(home, "city-hall", _scripted("SELECT email FROM members"))
    got = database.check("Council member Alvarez has an email on file", NOW)
    assert got is not None and got.label == "not_enough_info" and got.answer is None
    assert any("email" in t for t in got.tries)


def test_an_answer_the_query_could_make_up_is_never_asked_or_trusted(
    home: Home, hall: Connections
) -> None:
    """A SELECT of constants, or of a rewritten value, would read as the owner's data."""
    from newsroom_core.queries import BeatDatabase

    queries = BeatQueries(home, "city-hall")
    for made in (
        "SELECT 'Transit budget' AS title, 'failed' AS result",
        "SELECT title, REPLACE(result, 'passed', 'failed') AS result FROM votes",
        "SELECT title, 'failed' AS result FROM votes",
        "SELECT CASE WHEN 1 = 1 THEN 'failed' END AS result FROM votes",
        "WITH x AS (SELECT 'failed' AS result FROM votes) SELECT result FROM x",
    ):
        with pytest.raises(UnsafeQuery, match=r"not a column it reads|reads no table|inside it"):
            queries.ask("hall", made, NOW)
    plain = queries.ask("hall", "SELECT result, count(*) AS n FROM votes GROUP BY result", NOW)
    assert plain.rows
    hall.take_samples("hall", NOW)
    database = BeatDatabase(home, "city-hall", _scripted(
        "SELECT 'Transit budget' AS title, 'failed' AS result"))  # fmt: skip
    got = database.check("The transit budget failed.", NOW)
    assert got is not None and got.label == "not_enough_info" and got.answer is None
    forged = plain.answer.model_copy(update={"sql": "SELECT 'failed' AS result"})
    forged = forged.model_copy(update={"id": query_id("hall", "SELECT 'failed' AS result")})
    (read,) = queries.recheck([forged], LATER).values()
    assert read.gone


def test_real_values_joined_wrongly_never_make_an_answer(home: Home, hall: Connections) -> None:
    """Lena Brooks voted yes; two members voted yes. Real values paired by a join on anything but
    a declared key, a table read twice, or a count the joins repeat, could say otherwise."""
    queries = BeatQueries(home, "city-hall")
    wrong = {
        "cross": "SELECT m.name, v.title, mv.choice FROM members m, votes v, member_votes mv "
        "WHERE m.name = 'Lena Brooks' AND v.title = 'Transit budget' AND mv.choice = 'no'",
        "cross join": "SELECT m.name, mv.choice FROM members m CROSS JOIN member_votes mv",
        "not a key": "SELECT m.name, mv.choice FROM members m JOIN member_votes mv "
        "ON mv.vote_id = m.id",
        "not equal": "SELECT v.title, mv.choice FROM votes v JOIN member_votes mv "
        "ON mv.vote_id <> v.id",
        "either": "SELECT v.title, mv.choice FROM votes v JOIN member_votes mv "
        "ON mv.vote_id = v.id OR 1 = 1",
        "self": "SELECT COUNT(*) FROM member_votes a JOIN member_votes b ON a.vote_id = b.vote_id "
        "WHERE a.choice = 'yes' AND b.choice = 'yes'",
        "using": "SELECT v.title FROM votes v JOIN member_votes mv USING (id)",
        "repeated sum": "SELECT SUM(v.id) FROM votes v JOIN member_votes mv ON mv.vote_id = v.id",
        "repeated count": "SELECT COUNT(v.id) FROM votes v JOIN member_votes mv "
        "ON mv.vote_id = v.id",
        "left count": "SELECT COUNT(*) FROM votes v LEFT JOIN member_votes mv "
        "ON mv.vote_id = v.id AND mv.choice = 'yes'",
        "subquery": "SELECT title FROM votes WHERE id IN (SELECT vote_id FROM member_votes)",
        "not grouped": "SELECT m.name, COUNT(mv.choice) FROM member_votes mv JOIN members m "
        "ON m.id = mv.member_id WHERE mv.choice = 'yes'",
        "grouped on another": "SELECT m.name, v.title, COUNT(mv.choice) FROM member_votes mv "
        "JOIN members m ON m.id = mv.member_id JOIN votes v ON v.id = mv.vote_id GROUP BY v.title",
        "two extremes": "SELECT MIN(m.name), MIN(m.ward) FROM members m",
        "extreme and sum": "SELECT MIN(m.name), SUM(m.ward) FROM members m",
        "extreme and count": "SELECT MIN(m.name), COUNT(mv.choice) FROM member_votes mv "
        "JOIN members m ON m.id = mv.member_id WHERE mv.choice = 'yes'",
        "grouped on more": "SELECT m.name, COUNT(mv.choice) FROM member_votes mv JOIN members m "
        "ON m.id = mv.member_id JOIN votes v ON v.id = mv.vote_id "
        "WHERE m.name = 'Maria Alvarez' GROUP BY m.name, v.title LIMIT 1",
        "rollup": "SELECT m.name, COUNT(m.id) FROM members m GROUP BY m.name WITH ROLLUP",
        "grouped on an expression": "SELECT COUNT(m.id) FROM members m GROUP BY m.ward + 1",
        "grouped, no aggregate": "SELECT m.name, mv.choice FROM member_votes mv JOIN members m "
        "ON m.id = mv.member_id GROUP BY mv.choice",
    }  # fmt: skip
    for name, sql in wrong.items():
        with pytest.raises(UnsafeQuery):
            queries.ask("hall", sql, NOW)
            pytest.fail(name)
    # Along the keys, a count of what each row stands for, and distinct values, hold
    yes = queries.ask("hall", "SELECT v.title, COUNT(mv.member_id) AS three FROM votes v "
                      "JOIN member_votes mv ON mv.vote_id = v.id WHERE mv.choice = 'yes' "
                      "GROUP BY v.title", NOW)  # fmt: skip
    assert set(yes.rows) == {("Transit budget", "2"), ("Library hours", "1")}
    # Labelled by where each value comes from, never by the name the query gave it
    assert yes.columns == ("votes.title", "COUNT(member_votes.member_id)")
    relabel = queries.ask("hall", "SELECT m.name AS title, mv.choice AS result FROM members m "
                          "JOIN member_votes mv ON m.id = mv.member_id "
                          "JOIN votes v ON v.id = mv.vote_id", NOW)  # fmt: skip
    assert relabel.columns == ("members.name", "member_votes.choice")
    distinct = queries.ask("hall", "SELECT COUNT(DISTINCT v.id) FROM votes v "
                           "JOIN member_votes mv ON mv.vote_id = v.id", NOW)  # fmt: skip
    assert distinct.columns == ("COUNT(DISTINCT votes.id)",)
    latest = queries.ask("hall", "SELECT mv.choice, MAX(v.held_on) FROM votes v JOIN member_votes "
                         "mv ON mv.vote_id = v.id GROUP BY mv.choice", NOW)  # fmt: skip
    assert latest.columns == ("member_votes.choice", "MAX(votes.held_on)")
    (read,) = queries.recheck([relabel.answer], LATER).values()
    assert read.columns == ("members.name", "member_votes.choice") and not read.gone


def test_an_answer_says_which_rows_it_covers(home: Home, hall: Connections) -> None:
    """Filters and a limit the judge can't see would make some rows read as all of them."""
    queries = BeatQueries(home, "city-hall")
    brooks = ("SELECT v.title, COUNT(mv.choice) FROM member_votes mv JOIN members m "
              "ON m.id = mv.member_id JOIN votes v ON v.id = mv.vote_id WHERE v.title = "
              "'Transit budget' AND m.name = 'Lena Brooks' GROUP BY v.title")  # fmt: skip
    some = queries.ask("hall", brooks, NOW)
    assert "votes.title = 'Transit budget'" in some.scope
    assert "members.name = 'Lena Brooks'" in some.scope
    first = queries.ask("hall", "SELECT m.name, mv.choice FROM member_votes mv JOIN members m ON "
                        "m.id = mv.member_id WHERE mv.choice = 'yes' ORDER BY m.name LIMIT 1",
                        NOW)  # fmt: skip
    assert "at most 1 rows, ordered by members.name" in first.scope
    (read,) = queries.recheck([first.answer], LATER).values()
    assert read.scope == first.scope
    joined = queries.ask("hall", "SELECT v.title, COUNT(mv.choice) FROM votes v JOIN member_votes "
                         "mv ON mv.vote_id = v.id AND mv.choice = 'yes' GROUP BY v.title",
                         NOW)  # fmt: skip
    assert joined.scope == "only joined rows where member_votes.choice = 'yes'"
    on_filters = ("SELECT v.title, COUNT(mv.choice) FROM member_votes mv JOIN members m "
                  "ON m.id = mv.member_id AND m.name = 'Lena Brooks' AND m.ward = m.id "
                  "JOIN votes v ON v.id = mv.vote_id GROUP BY v.title")  # fmt: skip
    hidden = queries.ask("hall", on_filters, NOW)
    assert hidden.scope == ("only joined rows where members.name = 'Lena Brooks' AND "
                            "members.ward = members.id")  # fmt: skip
    once = queries.ask("hall", "SELECT DISTINCT mv.choice FROM member_votes mv", NOW)
    assert once.scope.startswith("distinct rows only")
    assert queries.ask("hall", "SELECT v.title FROM votes v", NOW).scope == ""
    long = " OR ".join(f"v.title = 'Transit budget {i}'" for i in range(20))
    with pytest.raises(UnsafeQuery, match="too long to show"):
        queries.ask("hall", f"SELECT v.title FROM votes v WHERE {long}", NOW)


def test_a_status_claim_is_checked_and_an_unrelated_one_isnt(home: Home, hall: Connections) -> None:
    from newsroom_core.queries import BeatDatabase

    hall.take_samples("hall", NOW)
    database = BeatDatabase(home, "city-hall", _scripted(
        "SELECT title, result FROM votes WHERE title = 'Transit budget'"))  # fmt: skip
    got = database.check("The transit budget passed.", NOW)  # no figure, date or name
    assert got is not None and got.label == "supported"
    assert BeatDatabase(home, "city-hall", _scripted(None)).check(
        "the mood is good", NOW) is None  # fmt: skip


def test_a_question_is_routed_like_a_claim_and_answered_from_the_beats_database(
    home: Home, hall: Connections
) -> None:
    from newsroom_core.queries import BeatDatabase

    hall.take_samples("hall", NOW)
    database = BeatDatabase(home, "city-hall", _scripted(
        "SELECT v.title, v.result FROM votes v WHERE v.title = 'Transit budget'"))  # fmt: skip
    got = database.find("How did the transit budget vote end?", NOW)
    assert got is not None and got.answer is not None and "votes.result: passed" in got.shown
    assert QueryLog(home.engine).runs(got.answer.id)  # what ran is logged
    assert BeatDatabase(home, "city-hall", _scripted(None)).find(
        "What did the quarterback throw for?", NOW) is None  # fmt: skip


def test_an_example_claim_is_kept_only_once_the_checker_passes_its_sql(
    home: Home, hall: Connections
) -> None:
    """The owner's example claims with their SQL (ADR 0071): kept with the dictionary, each a
    plain answer over what the connection leaves usable."""
    import yaml

    sql = "SELECT v.title, v.result FROM votes v WHERE v.title = 'Library hours'"
    kept = hall.add_example("hall", "  The library hours vote passed. ", sql, NOW)
    [example] = kept.examples or []
    assert example.claim == "The library hours vote passed." and example.sql == sql
    assert example.tables == ["votes"]
    assert set(example.reads) == {"votes.title", "votes.result"}
    exported = yaml.safe_load(hall.dictionary_file("hall").read_text())
    assert exported["examples"][0]["claim"] == "The library hours vote passed."
    refused = {
        "writes": "DELETE FROM votes",
        "made up": "SELECT 'passed' AS result FROM votes v",
        "two statements": "SELECT v.title FROM votes v; SELECT 1",
    }
    for why, bad in refused.items():
        with pytest.raises(ConnectionProblem):
            hall.add_example("hall", f"An example that {why}", bad, NOW)
    hall.switch_column("hall", "members.email", False, NOW)
    with pytest.raises(ConnectionProblem):  # a column the owner switched off
        hall.add_example("hall", "Alvarez's email", "SELECT m.email FROM members m", NOW)
    with pytest.raises(ConnectionProblem, match="already"):
        hall.add_example("hall", "the library hours vote PASSED.", sql, NOW)
    with pytest.raises(ConnectionProblem, match="no example 2"):
        hall.remove_example("hall", 2, NOW)
    assert hall.remove_example("hall", 1, NOW).examples == []


def test_an_imported_example_is_checked_again(
    home: Home, hall: Connections, tmp_path: Path
) -> None:
    import yaml

    good = {"claim": "Library hours passed", "sql": "SELECT v.result FROM votes v",
            "tables": ["made-up"], "reads": []}  # fmt: skip
    bad = {"claim": "Drop it", "sql": "DROP TABLE votes", "tables": [], "reads": []}
    path = tmp_path / "d.yaml"
    path.write_text(yaml.safe_dump({"connection": "hall", "version": 0, "tables": [],
                                    "examples": [good, bad]}))  # fmt: skip
    with pytest.raises(ConnectionProblem, match="example 2"):
        hall.import_dictionary("hall", path, NOW)
    twice = {**good, "claim": "LIBRARY hours passed"}
    path.write_text(yaml.safe_dump({"connection": "hall", "version": 0, "tables": [],
                                    "examples": [good, twice]}))  # fmt: skip
    with pytest.raises(ConnectionProblem, match="twice"):
        hall.import_dictionary("hall", path, NOW)
    path.write_text(yaml.safe_dump({"connection": "hall", "version": 0, "tables": [],
                                    "examples": [good]}))  # fmt: skip
    [example] = hall.import_dictionary("hall", path, NOW).examples or []
    assert example.tables == ["votes"]  # what the checker found, never what the file said
    # An example that reads what the owner switched off since is kept, flagged, never used;
    # it doesn't cost the import
    hall.switch_column("hall", "votes.result", False, NOW)
    [flagged] = hall.import_dictionary("hall", path, NOW).examples or []
    assert flagged.flag and "usable" in flagged.flag
    # A meanings-only file keeps the examples saved
    path.write_text(yaml.safe_dump({"connection": "hall", "version": 0, "tables": []}))
    assert len(hall.import_dictionary("hall", path, NOW).examples or []) == 1


def _confirm_members(hall: Connections) -> None:
    hall.describe("hall", "members", NOW, kind="records", description="council members")
    hall.describe("hall", "members.name", NOW, meaning="full name")
    hall.describe("hall", "members.ward", NOW, meaning="council ward")


def test_a_change_in_the_structure_is_found_at_the_gate_even_on_sqlite(
    home: Home, hall: Connections, tmp_path: Path
) -> None:
    """Schema drift (ADR 0072): the gate reads the structure again before an answer, so a
    change is found, kept open, and holds every claim on what it touched until reviewed."""
    queries = BeatQueries(home, "city-hall")
    _confirm_members(hall)
    answer = queries.ask("hall", WARD, NOW, (3,)).answer
    (clean,) = queries.recheck([answer], NOW).values()
    assert clean.review == () and hall.changes("hall") == []
    with sqlite3.connect(tmp_path / "hall.db") as db:  # retyped: ward becomes text
        db.executescript(
            "CREATE TABLE m2 (id INTEGER PRIMARY KEY, name TEXT NOT NULL, title TEXT, ward TEXT,"
            " email TEXT); INSERT INTO m2 SELECT * FROM members; PRAGMA foreign_keys=OFF;"
            " DROP TABLE members; ALTER TABLE m2 RENAME TO members;"
        )
    (held,) = queries.recheck([answer], LATER).values()
    assert not held.gone
    assert any("structure changed under members.ward" in r for r in held.review)
    [change] = hall.changes("hall", open_only=True)
    assert change.changes["retyped_columns"] == ["members.ward"] and change.found == LATER
    assert "members.ward" in hall.touched("hall")
    # Reviewed: that doubt goes; what else the change set back (the meaning) still holds it
    assert hall.review_changes("hall", LATER, change.id) == [change]
    (after,) = queries.recheck([answer], LATER + timedelta(minutes=1)).values()
    assert not any("structure changed under" in r for r in after.review)
    assert "it reads members.ward, whose meaning isn't confirmed" in after.review


def test_a_removed_column_makes_its_answer_gone_and_is_kept_as_a_change(
    home: Home, hall: Connections, tmp_path: Path
) -> None:
    queries = BeatQueries(home, "city-hall")
    answer = queries.ask("hall", WARD, NOW, (3,)).answer
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("ALTER TABLE members RENAME COLUMN ward TO district")
    (gone,) = queries.recheck([answer], LATER).values()
    assert gone.gone  # a rename reads as removed and added: the old name's answer can't run
    [change] = hall.changes("hall", open_only=True)
    assert change.changes["removed_columns"] == ["members.ward"]
    assert change.changes["added_columns"] == ["members.district"]


def test_a_sweep_checks_the_beats_connections_first_and_says_what_changed(
    home: Home, hall: Connections, tmp_path: Path
) -> None:
    from newsroom_core.queries import check_structures

    assert check_structures(home, "city-hall", NOW) == []
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("ALTER TABLE votes DROP COLUMN result")
    [said] = check_structures(home, "city-hall", LATER)
    assert said.startswith("hall: its structure changed (removed column votes.result)")
    assert check_structures(home, "city-hall", LATER) == []  # each change said once
    (tmp_path / "hall.db").unlink()
    [failed] = check_structures(home, "city-hall", LATER)
    assert "couldn't be read" in failed
    assert check_structures(home, "nobody", LATER) == []


def test_a_structure_read_that_fails_unexpectedly_makes_answers_gone_never_a_crash(
    home: Home, hall: Connections, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whatever the structure read raises, at the gate a person decides; a sweep goes on."""
    from newsroom_core.queries import check_structures

    queries = BeatQueries(home, "city-hall")
    answer = queries.ask("hall", WARD, NOW, (3,)).answer

    def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("the dictionary moved under it")

    monkeypatch.setattr(Connections, "touched", broken)
    (gone,) = queries.recheck([answer], LATER).values()
    assert gone.gone == "its structure couldn't be read again (RuntimeError)"
    # A revision's re-read in the same check is tried again, never let through as read
    (again,) = queries.recheck([answer], LATER).values()
    assert again.gone
    monkeypatch.setattr(Connections, "read_schema", broken)
    (gone,) = queries.recheck([answer], LATER).values()
    assert gone.gone == "its structure couldn't be read again (RuntimeError)"
    [said] = check_structures(home, "city-hall", LATER)
    assert "couldn't be checked (RuntimeError)" in said


def test_a_sweep_redrafts_what_a_change_touched_when_it_has_a_model(
    home: Home, hall: Connections, tmp_path: Path
) -> None:
    from newsroom_agents.models import ModelTask, ScriptedModel
    from newsroom_core.queries import check_structures

    def reply(task: ModelTask) -> dict[str, Any]:
        return {"tables": [{"name": "members", "description": "council members",
                            "kind": "records", "flag": None, "columns": [
            {"name": "ward", "meaning": "the ward, now as text", "unit": None,
             "null_means": None, "flag": None}]}]}  # fmt: skip

    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.executescript(
            "CREATE TABLE m2 (id INTEGER PRIMARY KEY, name TEXT NOT NULL, title TEXT, ward TEXT,"
            " email TEXT); INSERT INTO m2 SELECT * FROM members; PRAGMA foreign_keys=OFF;"
            " DROP TABLE members; ALTER TABLE m2 RENAME TO members;"
        )
    model = ScriptedModel({"connect.describe": reply})
    changed, redrafted = check_structures(home, "city-hall", LATER, model=model)
    assert "retyped column members.ward" in changed
    assert redrafted == "hall: meanings redrafted for what changed: review them on its page"
    ward = next(c for t in hall.dictionary("hall").tables if t.name == "members"
                for c in t.columns if c.name == "ward")  # fmt: skip
    assert ward.meaning == "the ward, now as text" and ward.state == "inferred"

    def broken(task: ModelTask) -> dict[str, Any]:
        raise RuntimeError("Alvarez lives at 12 Elm St")  # a model's error, echoing data

    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("ALTER TABLE members ADD COLUMN phone TEXT")
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("ALTER TABLE members DROP COLUMN title")
    _, failed = check_structures(
        home, "city-hall", LATER, ScriptedModel({"connect.describe": broken})
    )
    assert failed.startswith("hall: its meanings weren't redrafted") and "Elm" not in failed


def test_an_example_reading_a_removed_column_is_flagged_by_a_check(
    home: Home, hall: Connections, tmp_path: Path
) -> None:
    """ADR 0072: a check flags it, and it's never given to write-sql again."""
    from newsroom_connectors.sql.context import examples_for

    hall.add_example("hall", "The transit budget passed", "SELECT v.title, v.result FROM votes v",
                     NOW)  # fmt: skip
    hall.add_example("hall", "Brooks represents ward 1", "SELECT m.name, m.ward FROM members m",
                     NOW)  # fmt: skip
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("ALTER TABLE votes DROP COLUMN result")
    hall.read_schema("hall", LATER)
    flags = {e.claim: e.flag for e in hall.dictionary("hall").examples or []}
    assert flags["The transit budget passed"] == "it reads votes.result, which was removed"
    assert flags["Brooks represents ward 1"] is None
    can = hall.access("city-hall")[0].usable
    given = examples_for("Did the transit budget pass?", hall.dictionary("hall").examples or [],
                         can, "sqlite")  # fmt: skip
    assert "transit" not in given


def test_a_table_that_joined_a_removed_one_is_redrafted(
    home: Home, hall: Connections, tmp_path: Path
) -> None:
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.executescript("PRAGMA foreign_keys=OFF; DROP TABLE votes;")
    hall.read_schema("hall", LATER)
    # member_votes still declares a key to votes: it's rechecked; votes itself is gone
    assert set(hall.reinterpret_scope("hall")) == {"member_votes"}
