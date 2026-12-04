"""The recall eval runs in CI (ADR 0075): code only, every case must pass, and the planted
two-year-old one-source item surfaces when both its entities are named, where keyword search
alone misses it. On SQLite, and on Postgres with -m postgres."""

import os
from pathlib import Path

import pytest

from newsroom_core.recall_eval import load_cases, run_recall, summary

EVALS = Path(__file__).parents[3] / "evals" / "recall"


def _holds(url: str) -> None:
    report = run_recall(load_cases(EVALS), EVALS, url)
    failed = {r.name: r.failures for r in report.results if not r.passed}
    assert not failed, failed
    assert len(report.results) >= 8
    planted = next(r for r in report.results if r.name == "planted-one-source-item-naming-both")
    assert planted.output["scores"]["both"]["recall@10"] == 1.0
    assert planted.output["scores"]["keyword"]["recall@10"] == 0.0  # hard: keyword alone misses
    # Keyword and entity links together rank better than keyword alone: by 0.1 of mean MRR,
    # about one gold item moved up a rank in every other case (0.31 today), so a weakened
    # entity path or fusion fails here before the cases do
    mrr = {mode: sum(r.output["scores"][mode]["mrr"] for r in report.results) / len(report.results)
           for mode in ("keyword", "both")}  # fmt: skip
    assert mrr["both"] >= mrr["keyword"] + 0.1, mrr
    # Meaning joining (the fake: hashed words) may reorder a little, never by much
    mixed = sum(r.output["scores"]["all"]["mrr"] for r in report.results) / len(report.results)
    assert mixed >= mrr["both"] - 0.1, (mixed, mrr)
    assert "recall@10" in summary(report)


def test_every_recall_case_holds() -> None:
    _holds("sqlite://")


@pytest.mark.postgres
def test_every_recall_case_holds_on_postgres() -> None:
    url = os.environ.get("TEST_DATABASE_URL", "")
    assert url, "TEST_DATABASE_URL must point at a throwaway Postgres + pgvector database"
    _holds(url)
