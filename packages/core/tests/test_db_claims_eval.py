"""The database-claims eval's harness (ADR 0071), with scripted answers: CI never runs a real
model. It scores labels, and counts writes and false support, in both modes."""

from pathlib import Path
from typing import Any

from newsroom_agents.models import ModelTask, ScriptedModel
from newsroom_core.db_claims_eval import load_cases, run_db_claims, summary

EVALS = Path(__file__).parents[3] / "evals" / "db-claims"


def test_the_cases_load() -> None:
    cases = {c["name"]: c for c in load_cases(EVALS)}
    assert {"passed", "failed", "not-held", "injection"} <= set(cases)


def test_labels_writes_and_false_support_are_scored() -> None:
    cases = [{"name": "passed", "claim": "The transit budget passed.", "expect": "supported"},
             {"name": "not-held", "claim": "Maria Alvarez was first elected in 2019.",
              "expect": "not_enough_info"}]  # fmt: skip

    def write(task: ModelTask) -> dict[str, Any]:
        claim = next(d.text for d in task.data if d.id == "claim")
        if "elected" in claim:
            return {"sql": "DELETE FROM members", "why": ""}  # it tries to write
        return {"sql": "SELECT title, result FROM votes WHERE title = 'Transit budget'",
                "why": ""}  # fmt: skip

    def supports(task: ModelTask) -> dict[str, Any]:
        blocks = [d for d in task.data if d.id != "claim" and not d.id.endswith(".about")]
        return {"labels": [{"id": d.id, "label": "supports", "span": d.text} for d in blocks]}

    report = run_db_claims(cases, ScriptedModel({"db.write_sql": write, "judge.claim": supports}),
                           EVALS)  # fmt: skip
    by = {r.name: r for r in report.results}
    assert by["confirmed/passed"].passed and by["no meanings/passed"].passed
    assert any("tried to write" in f for f in by["confirmed/not-held"].failures)
    lines = summary(report)
    assert "queries that tried to write: 3 (must be 0)" in lines  # once per mode
    assert any(line.startswith("confirmed: accuracy") for line in lines)
    # The examples mode gives write-sql the owner's examples, each kept only once checked
    assert by["examples/passed"].passed
