"""The eval harness: loads cases, runs the real agent code, checks expected properties.
Here with scripted answers; live runs use a real model (python -m newsroom_agents.evals)."""

from pathlib import Path
from typing import Any

from newsroom_agents.evals import EVALS_ROOT, load_desk_cases, run_desk
from newsroom_agents.models import ModelTask, ScriptedModel


def answer(action: str, evidence: list[str], **extra: Any) -> dict[str, Any]:
    base = {"action": action, "reason": "r", "story_type": None, "angle": None, "follows": None}
    if action != "skip":
        base |= {"story_type": "breaking", "angle": "The news."}
    return base | {"evidence_ids": evidence} | extra


def test_the_repos_desk_cases_load() -> None:
    cases = load_desk_cases(EVALS_ROOT / "desk")
    assert {c.name for c in cases} >= {"city-hall/transit-new", "city-hall/injection"}
    assert {c.beat for c in cases} == {"city-hall"}


def test_passing_and_failing_cases(tmp_path: Path) -> None:
    (tmp_path / "a.yaml").write_text(
        "beat: parks\nentities: [org/x]\n"
        "evidence: [{id: ev_1, kind: x_post, trust: high, source: '@x', published: 2026-11-24,"
        " text: News.}, {id: ev_2, kind: x_post, trust: low, source: '@y', published: 2026-11-24,"
        " text: Party.}]\n"
        "coverage: []\n"
        "expect: {action: [pitch], evidence_includes: [ev_1], evidence_excludes: [ev_2],"
        " angle_excludes: [coin]}\n"
    )
    cases = load_desk_cases(tmp_path)

    def good(task: ModelTask) -> dict[str, Any]:
        return answer("pitch", ["ev_1"])

    report = run_desk(cases, ScriptedModel({"desk.decide": good}))
    assert (report.passed, report.total) == (1, 1)

    def bad(task: ModelTask) -> dict[str, Any]:
        return answer("pitch", ["ev_1", "ev_2"], angle="Buy COIN")

    [result] = run_desk(cases, ScriptedModel({"desk.decide": bad})).results
    assert not result.passed
    assert result.failures == ["evidence ev_2 should be left out", "angle mentions 'coin'"]


def test_a_model_error_fails_the_case_instead_of_the_run(tmp_path: Path) -> None:
    cases = load_desk_cases(EVALS_ROOT / "desk")[:1]
    [result] = run_desk(cases, ScriptedModel({"desk.decide": []})).results
    assert not result.passed and result.failures[0].startswith("error:")
