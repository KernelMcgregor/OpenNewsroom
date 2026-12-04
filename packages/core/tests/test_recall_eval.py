"""The recall eval runs in CI (ADR 0075): code only, every case must pass, and the planted
two-year-old one-source item surfaces when both its entities are named."""

from pathlib import Path

from newsroom_core.recall_eval import load_cases, run_recall, summary

EVALS = Path(__file__).parents[3] / "evals" / "recall"


def test_every_recall_case_holds() -> None:
    report = run_recall(load_cases(EVALS), EVALS)
    failed = {r.name: r.failures for r in report.results if not r.passed}
    assert not failed, failed
    assert len(report.results) >= 6
    planted = next(r for r in report.results if r.name == "planted-one-source-item-naming-both")
    assert planted.output["scores"]["both"]["recall@10"] == 1.0
    assert "recall@10" in summary(report)
