from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine

from newsroom_memory.db import migrate
from newsroom_memory.sweeps import SweepLog

T = datetime(2026, 11, 24, 18, 0, tzinfo=UTC)


@pytest.fixture
def sweeps(engine: Engine) -> Iterator[SweepLog]:
    migrate(engine)
    yield SweepLog(engine)


def test_the_cursor_is_the_start_of_the_last_clean_sweep(sweeps: SweepLog) -> None:
    assert sweeps.last_clean("city-hall") is None
    sweeps.record("city-hall", "full", T, T + timedelta(minutes=2), clean=True, note={})
    sweeps.record("city-hall", "fast", T + timedelta(hours=1), T + timedelta(hours=1),
                  clean=False, note={"errors": ["x: 503"]})  # fmt: skip
    sweeps.record("parks", "fast", T + timedelta(hours=2), T + timedelta(hours=2), clean=True,
                  note={})  # fmt: skip
    assert sweeps.last_clean("city-hall") == T
    assert sweeps.last_clean("parks") == T + timedelta(hours=2)
