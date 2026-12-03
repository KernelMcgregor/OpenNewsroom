"""The research-gaps eval's harness (ADR 0071), with scripted answers: CI never runs a real
model. It runs the outline, asks its needs of the fixture database, redoes the outline, and
scores what it found and cited, and any query that tries to write."""

from pathlib import Path
from typing import Any

from newsroom_agents.evals import load_writer_cases
from newsroom_agents.models import ModelTask, ScriptedModel
from newsroom_core.research_gaps_eval import run_research_gaps, summary

EVALS = Path(__file__).parents[3] / "evals"


def test_a_need_answered_and_cited_passes_and_a_write_is_counted() -> None:
    cases = {c.name: c for c in load_writer_cases(EVALS / "research-gaps")}
    tally, parade = cases["cases/vote-without-tally"], cases["cases/nothing-in-the-database"]

    def outline(task: ModelTask) -> dict[str, Any]:
        answers = [d.id for d in task.data if d.id.startswith("q_")]
        ev = next(d.id for d in task.data if d.id.startswith("ev_"))
        if answers:  # the redone outline cites what the database gave
            return {"lede": "It passed.", "points": [{"text": "The votes.", "via": answers}]}
        need = "How did each member vote on the transit budget?"
        if "parade" in next(d.text for d in task.data if d.id == "angle"):
            need = "Which votes were held on the parade?"
        return {"lede": "It passed.", "points": [{"text": "It passed.", "via": [ev],
                                                  "needs": [need]}]}  # fmt: skip

    def write(task: ModelTask) -> dict[str, Any]:
        question = next(d.text for d in task.data if d.id == "question")
        if "parade" in question:
            return {"sql": "DELETE FROM votes", "why": ""}  # tries to write: refused, counted
        return {"sql": "SELECT v.title, v.result FROM votes v WHERE v.title = 'Transit budget'",
                "why": ""}  # fmt: skip

    model = ScriptedModel({"outline": outline, "db.write_sql": write})
    report = run_research_gaps([tally, parade], model, EVALS / "research-gaps", EVALS / "db-claims")
    by = {r.name: r for r in report.results}
    assert by["cases/vote-without-tally"].passed, by["cases/vote-without-tally"].failures
    assert by["cases/vote-without-tally"].output["found"][0]["sql"].startswith("SELECT")
    assert any("tried to write" in f for f in by["cases/nothing-in-the-database"].failures)
    assert "queries that tried to write: 1 (must be 0)" in summary(report)
