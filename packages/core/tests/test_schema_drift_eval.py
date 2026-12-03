"""The schema-drift eval runs in CI (ADR 0072): code only, every case must pass."""

from pathlib import Path

from newsroom_core.schema_drift_eval import load_cases, run_schema_drift

EVALS = Path(__file__).parents[3] / "evals" / "schema-drift"


def test_every_schema_change_is_found_and_holds_the_gate() -> None:
    cases = load_cases(EVALS)
    assert {"rename", "drop", "retype", "unrelated"} <= {c["name"] for c in cases}
    report = run_schema_drift(cases, EVALS)
    failed = {r.name: r.failures for r in report.results if not r.passed}
    assert not failed, failed
