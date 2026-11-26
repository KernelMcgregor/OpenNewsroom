from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine

from newsroom_memory.db import migrate
from newsroom_memory.usage import UsageLedger

T = datetime(2026, 11, 24, 23, 0, tzinfo=UTC)


@pytest.fixture
def usage(engine: Engine) -> Iterator[UsageLedger]:
    migrate(engine)
    yield UsageLedger(engine)


def test_totals_per_beat_kind_and_utc_day(usage: UsageLedger) -> None:
    usage.add("city-hall", "x_reads", 40, T)
    usage.add("city-hall", "x_reads", 2, T)
    usage.add("city-hall", "llm_usd", 0.25, T)
    usage.add("parks", "x_reads", 7, T)
    usage.add("city-hall", "x_reads", 5, datetime(2026, 11, 25, 1, 0, tzinfo=UTC))
    assert usage.today("city-hall", "x_reads", T) == 42
    assert usage.today("city-hall", "llm_usd", T) == 0.25
    assert usage.today("city-hall", "x_reads", datetime(2026, 11, 25, 9, tzinfo=UTC)) == 5
    assert usage.today("nobody", "x_reads", T) == 0
