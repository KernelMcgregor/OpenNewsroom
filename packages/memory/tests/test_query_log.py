"""The query log (ADR 0071): every run of a query a story may cite, rows and all."""

from datetime import UTC, datetime

from sqlalchemy import Engine

from newsroom_memory.db import migrate
from newsroom_memory.queries import QueryLog, QueryRun

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


def test_each_run_is_kept_oldest_first(engine: Engine) -> None:
    migrate(engine)
    log = QueryLog(engine)
    first = QueryRun("q_0123456789abcdef", "city-hall", "hall", "SELECT 1", (3, "x"), NOW,
                     "h1", "f1", ("n",), ((7,), (8,)), False, ("members.ward",))  # fmt: skip
    log.add(first)
    log.add(QueryRun(**{**first.__dict__, "ran": LATER, "rows_hash": "h2"}))
    runs = log.runs("q_0123456789abcdef")
    assert [r.rows_hash for r in runs] == ["h1", "h2"]
    assert runs[0] == first and log.runs("q_ffffffffffffffff") == []
