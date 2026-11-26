"""Metered spend per beat per UTC day (spec: Cost controls): X post reads and model dollars.
Budgets read today's total before each call."""

from datetime import UTC, datetime

from sqlalchemy import Engine, func, insert, select

from newsroom_memory.tables import usage


class UsageLedger:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, beat: str, kind: str, amount: float, at: datetime) -> None:
        at = at.astimezone(UTC)
        with self._engine.begin() as conn:
            conn.execute(insert(usage).values(beat=beat, day=at.date().isoformat(), kind=kind,
                                              amount=amount, at=at))  # fmt: skip

    def today(self, beat: str, kind: str, now: datetime) -> float:
        day = now.astimezone(UTC).date().isoformat()
        with self._engine.connect() as conn:
            total = conn.execute(
                select(func.coalesce(func.sum(usage.c.amount), 0.0)).where(
                    usage.c.beat == beat, usage.c.day == day, usage.c.kind == kind
                )
            ).scalar_one()
        return float(total)
