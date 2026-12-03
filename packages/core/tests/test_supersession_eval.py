"""The supersession eval runs in CI (ADR 0074): code only, every case must pass."""

from pathlib import Path

from newsroom_core.supersession_eval import load_cases, run_supersession

EVALS = Path(__file__).parents[3] / "evals" / "supersession"


def test_every_supersession_case_holds() -> None:
    report = run_supersession(load_cases(EVALS), EVALS)
    failed = {r.name: r.failures for r in report.results if not r.passed}
    assert not failed, failed
    assert len(report.results) >= 6
