"""A log of every sweep of a beat. The next sweep reads from where the last clean one started,
so the scheduler doesn't re-read (and pay for) what it has already seen."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine, insert, select

from newsroom_memory.tables import sweeps


class SweepLog:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def record(
        self,
        beat: str,
        lane: str,
        started: datetime,
        finished: datetime,
        clean: bool,
        note: dict[str, Any],
    ) -> None:
        with self._engine.begin() as conn:
            row = {"beat": beat, "lane": lane, "started": started.astimezone(UTC),
                   "finished": finished.astimezone(UTC), "clean": clean, "note": note}  # fmt: skip
            conn.execute(insert(sweeps).values(**row))

    def last_clean(self, beat: str) -> datetime | None:
        """When the last sweep that read all its sources started."""
        with self._engine.connect() as conn:
            started = conn.execute(
                select(sweeps.c.started)
                .where(sweeps.c.beat == beat, sweeps.c.clean.is_(True))
                .order_by(sweeps.c.started.desc())
                .limit(1)
            ).scalar_one_or_none()
        if not isinstance(started, datetime):
            return None
        return started if started.tzinfo else started.replace(tzinfo=UTC)  # SQLite drops the zone
