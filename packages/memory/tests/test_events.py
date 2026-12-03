"""The story event log: every state change, in order, with its reason."""

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine

from newsroom_memory.db import migrate
from newsroom_memory.events import EventLog

T = datetime(2026, 11, 24, 14, 0, tzinfo=UTC)


@pytest.fixture
def log(engine: Engine) -> Iterator[EventLog]:
    migrate(engine)
    yield EventLog(engine)


def test_history_in_order(log: EventLog) -> None:
    log.record("st_1", "planned", T, reason="new vote date")
    log.record("st_1", "drafted", T)
    log.record("st_2", "planned", T)
    assert [(e.status, e.note) for e in log.history("st_1")] == [
        ("planned", {"reason": "new vote date"}),
        ("drafted", {}),
    ]
    assert log.history("st_1")[0].at == T


def test_latest_status(log: EventLog) -> None:
    assert log.status("st_x") is None
    log.record("st_x", "planned", T)
    log.record("st_x", "queued", T, blocked=True, problems=["quote not in evidence"])
    assert log.status("st_x") == "queued"
    assert log.history("st_x")[-1].note["blocked"] is True


def test_what_a_verdict_rests_on_comes_back_as_written(log: EventLog) -> None:
    """Showing the work (ADR 0071): a database check's span, its row numbers and the rows hash
    it read, and the verifier's reading of each answer, read back the same on both backends."""
    log.record("st_d", "checked_against_data", T, claim="It passed 7-2", label="supported",
               span="result: passed; ayes: 7", rests_on=[1, 3], rows_hash="h1")  # fmt: skip
    log.record("st_d", "judged_against_data", T, claims=[
        {"claim": "It passed 7-2", "answer": "q_0123456789abcdef", "label": "contradicts",
         "span": "result: failed", "rests_on": [2], "rows_hash": "h2"}])  # fmt: skip
    checked, judged = log.history("st_d")
    assert checked.note["span"] == "result: passed; ayes: 7"
    assert checked.note["rests_on"] == [1, 3] and checked.note["rows_hash"] == "h1"
    [read] = judged.note["claims"]
    assert (read["label"], read["rests_on"], read["rows_hash"]) == ("contradicts", [2], "h2")
