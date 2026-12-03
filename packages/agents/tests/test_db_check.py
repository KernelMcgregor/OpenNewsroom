"""Checking a claim against the database (ADR 0071): routed by code, written by the model,
run by the caller's checker (retried once with its error), judged by the claim judge; anything
short of a supporting or contradicting answer is not enough info."""

from dataclasses import dataclass
from typing import Any

from newsroom_agents.claim_judge import ClaimJudge
from newsroom_agents.db_check import DatabaseChecker, routes
from newsroom_agents.models import ModelTask, ScriptedModel
from newsroom_agents.prompts import load_prompt
from newsroom_connectors.sql.checker import UnsafeQuery


@dataclass(frozen=True)
class Ref:
    id: str = "q_0123456789abcdef"


@dataclass(frozen=True)
class Ran:
    answer: Ref
    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    scope: str = ""


TABLES = '[{"table": "votes", "columns": [{"name": "title"}, {"name": "result"}]}]'
CLAIM = "The transit budget passed on November 18"


def checker(sql: list[Any], judge_label: str = "supports") -> tuple[DatabaseChecker, ScriptedModel]:
    def label(task: ModelTask) -> dict[str, Any]:
        blocks = [d for d in task.data if d.id != "claim" and not d.id.endswith(".about")]
        return {"labels": [{"id": d.id, "label": judge_label, "span": d.text} for d in blocks]}

    model = ScriptedModel({"db.write_sql": sql, "judge.claim": label})
    judge = ClaimJudge(model, load_prompt("judge-claims"))
    return DatabaseChecker(model, load_prompt("write-sql"), judge), model


def sql(text: str | None, why: str = "") -> dict[str, Any]:
    return {"sql": text, "why": why}


def test_only_a_claim_with_a_number_date_or_name_goes_to_the_database() -> None:
    assert routes("The vote was 7-2") and routes("It passed on November 18")
    assert routes("Council member Patel voted no")
    assert not routes("the council is busy this week")


def test_an_answer_that_supports_the_claim_is_supported() -> None:
    check, model = checker([sql("SELECT title, result, held_on FROM votes")])
    rows = (("Transit budget", "passed", "2026-11-18"),)
    ran = Ran(Ref(), ("title", "result", "held_on"), rows)
    got = check.check(CLAIM, TABLES, "sqlite", lambda q: ran)
    assert got.label == "supported" and got.answer == Ref() and got.tries == ()
    # What the judge read, kept for the writer: what it is, then its rows on one line
    assert got.shown.startswith("[database answer") and got.shown.endswith(
        "title: Transit budget; result: passed; held_on: 2026-11-18")  # fmt: skip
    written = next(t for t in model.tasks if t.name == "db.write_sql")
    assert {d.id for d in written.data} == {"claim", "tables"}  # all of it as data


def test_the_judge_is_shown_which_rows_an_answer_covers() -> None:
    """A count of some rows must never read as a count of all of them."""
    check, model = checker([sql("SELECT title FROM votes")])
    scope = "only rows where members.name = 'Lena Brooks'; at most 1 rows"
    check.check(CLAIM, TABLES, "sqlite", lambda q: Ran(Ref(), ("votes.title",), (("T",),), scope))
    judged = next(t for t in model.tasks if t.name == "judge.claim")
    about = next(d.text for d in judged.data if d.id.endswith(".about"))
    assert scope in about


def test_a_contradicting_answer_is_contradicted() -> None:
    check, _ = checker([sql("SELECT title, result FROM votes")], judge_label="contradicts")
    rows = (("Transit budget", "failed"),)
    got = check.check(CLAIM, TABLES, "sqlite", lambda q: Ran(Ref(), ("title", "result"), rows))
    assert got.label == "contradicted"


def test_a_failed_query_is_tried_once_more_with_its_error_then_given_up() -> None:
    check, model = checker([sql("DELETE FROM votes"), sql("SELECT title FROM votes")])
    calls: list[str] = []

    def ask(query: str) -> Ran:
        calls.append(query)
        if query.startswith("DELETE"):
            raise UnsafeQuery(["only one SELECT is allowed"])
        return Ran(Ref(), ("title",), (("Transit budget",),))

    got = check.check(CLAIM, TABLES, "sqlite", ask)
    assert calls == ["DELETE FROM votes", "SELECT title FROM votes"]
    retry = [t for t in model.tasks if t.name == "db.write_sql"][1]
    assert any(d.id == "error" and "only one SELECT" in d.text for d in retry.data)
    assert got.tries == ("only one SELECT is allowed",)
    never, _ = checker([sql("DROP TABLE votes"), sql("DROP TABLE votes")])
    refused = never.check(CLAIM, TABLES, "sqlite", lambda q: (_ for _ in ()).throw(
        UnsafeQuery(["no"])))  # fmt: skip
    assert refused.label == "not_enough_info" and refused.answer is None


def test_abstaining_an_empty_answer_and_a_silent_judge_are_not_enough_info() -> None:
    abstains, _ = checker([sql(None, "nothing here is about budgets")])
    got = abstains.check(CLAIM, TABLES, "sqlite", lambda q: Ran(Ref(), (), ()))
    assert (got.label, got.why) == ("not_enough_info", "nothing here is about budgets")
    empty, _ = checker([sql("SELECT title FROM votes WHERE 0")])
    assert empty.check(CLAIM, TABLES, "sqlite",
                       lambda q: Ran(Ref(), ("title",), ())).label == "not_enough_info"  # fmt: skip
    silent, _ = checker([sql("SELECT title FROM votes")], judge_label="silent")
    rows = (("Library hours",),)
    ran = Ran(Ref(), ("title",), rows)
    assert silent.check(CLAIM, TABLES, "sqlite", lambda q: ran).label == "not_enough_info"


def test_an_answer_the_model_couldnt_give_is_not_enough_info_never_a_lost_story() -> None:
    from newsroom_agents.models import ModelError

    def broken(task: ModelTask) -> dict[str, Any]:
        raise ModelError("db.write_sql: answer is not JSON")

    check, _ = checker([])
    check._model = ScriptedModel({"db.write_sql": broken})
    got = check.check(CLAIM, TABLES, "sqlite", lambda q: Ran(Ref(), (), ()))
    assert got.label == "not_enough_info" and "no usable query" in got.why


def test_a_question_an_outline_needs_is_answered_without_a_judge() -> None:
    check, model = checker([sql("SELECT title, result FROM votes")])
    rows = (("Transit budget", "passed"),)
    got = check.find("How did the transit budget vote end?", TABLES, "sqlite",
                     lambda q: Ran(Ref(), ("votes.title", "votes.result"), rows))  # fmt: skip
    assert got.answer == Ref() and got.shown.endswith(
        "votes.title: Transit budget; votes.result: passed"
    )
    written = next(t for t in model.tasks if t.name == "db.write_sql")
    assert {d.id for d in written.data} == {"question", "tables"}  # a question, as data
    assert "question" in written.request and not any(t.name == "judge.claim" for t in model.tasks)


def test_a_question_the_database_cant_answer_answers_nothing() -> None:
    check, _ = checker([sql(None, "no table is about salaries")])
    got = check.find("What is the president paid?", TABLES, "sqlite", lambda q: None)  # type: ignore[arg-type,return-value]
    assert got.answer is None and got.shown == "" and got.why == "no table is about salaries"
    check, _ = checker([sql("SELECT title FROM votes")])
    empty = check.find("Which votes failed?", TABLES, "sqlite", lambda q: Ran(Ref(), ("t",), ()))
    assert empty.answer is None and empty.why == "the answer was empty"


def test_a_verdict_keeps_the_span_it_rests_on_and_its_rows() -> None:
    """Showing the work (ADR 0071): the judge's span, and which rows it quotes."""

    span = "title: Transit budget; result: passed; held_on: 2026-11-18"

    def quote_second(task: ModelTask) -> dict[str, Any]:
        [block] = [d for d in task.data if d.id != "claim" and not d.id.endswith(".about")]
        return {"labels": [{"id": block.id, "label": "supports", "span": span}]}

    model = ScriptedModel({"db.write_sql": [sql("SELECT title, result FROM votes")],
                           "judge.claim": quote_second})  # fmt: skip
    check = DatabaseChecker(model, load_prompt("write-sql"),
                            ClaimJudge(model, load_prompt("judge-claims")))  # fmt: skip
    rows = (("Library", "failed", "2026-11-04"), ("Transit budget", "passed", "2026-11-18"))
    ran = Ran(Ref(), ("title", "result", "held_on"), rows)
    got = check.check(CLAIM, TABLES, "sqlite", lambda q: ran)
    assert got.label == "supported" and got.rests_on == (2,)
    assert got.span == span
    contra, _ = checker([sql("SELECT title, result FROM votes")], judge_label="contradicts")
    one = contra.check(
        CLAIM,
        TABLES,
        "sqlite",
        lambda q: Ran(Ref(), ("title", "result"), (("Transit budget", "failed"),)),
    )
    assert one.label == "contradicted" and one.rests_on == (1,) and "failed" in one.span


def test_a_span_the_judge_cant_show_keeps_nothing() -> None:
    """A span the answer doesn't hold, or a silent judge: no reasoning and no rows kept, so
    the desk never marks a row the verdict didn't rest on."""

    def made_up(task: ModelTask) -> dict[str, Any]:
        [block] = [d for d in task.data if d.id != "claim" and not d.id.endswith(".about")]
        return {"labels": [{"id": block.id, "label": "supports",
                            "span": "result: passed unanimously"}]}  # fmt: skip

    model = ScriptedModel({"db.write_sql": [sql("SELECT title, result FROM votes")],
                           "judge.claim": made_up})  # fmt: skip
    check = DatabaseChecker(model, load_prompt("write-sql"),
                            ClaimJudge(model, load_prompt("judge-claims")))  # fmt: skip
    rows = (("Transit budget", "passed"),)
    got = check.check(CLAIM, TABLES, "sqlite", lambda q: Ran(Ref(), ("title", "result"), rows))
    assert (got.label, got.span, got.rests_on) == ("not_enough_info", "", ())
    silent, _ = checker([sql("SELECT title FROM votes")], judge_label="silent")
    got = silent.check(CLAIM, TABLES, "sqlite", lambda q: Ran(Ref(), ("title",), (("T",),)))
    assert (got.span, got.rests_on) == ("", ())


def test_the_owners_examples_go_to_the_model_as_data_only_when_there_are_any() -> None:
    check, model = checker([sql("SELECT title FROM votes"), sql("SELECT title FROM votes")])
    shown = '[{"claim": "The parks vote passed", "sql": "SELECT v.result FROM votes v"}]'
    check.check(CLAIM, TABLES, "sqlite", lambda q: Ran(Ref(), ("title",), (("T",),)), shown)
    check.check(CLAIM, TABLES, "sqlite", lambda q: Ran(Ref(), ("title",), (("T",),)))
    first, second = [t for t in model.tasks if t.name == "db.write_sql"]
    given = {d.id: d.text for d in first.data}
    assert given["examples"] == shown and set(given) == {"claim", "tables", "examples"}
    assert {d.id for d in second.data} == {"claim", "tables"}
