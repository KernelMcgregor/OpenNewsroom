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
