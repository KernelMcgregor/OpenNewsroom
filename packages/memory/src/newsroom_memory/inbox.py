"""Each beat's inbox: evidence its scout found that its desk hasn't decided on yet.

The scout builds candidates from the inbox, not from what one read returned, so reading a
source twice makes no second candidate, and a sweep cut short (the daily cap, the model budget)
loses nothing: the rest waits for the next sweep. Evidence leaves the inbox once a candidate
built from it has been through the pipeline, or after it has failed MAX_ATTEMPTS times, so one
bad candidate can't spend the model budget sweep after sweep.
"""

from datetime import UTC, datetime

from sqlalchemy import Engine, select, update
from sqlalchemy.dialects import postgresql, sqlite

from newsroom_memory.tables import inbox

MAX_ATTEMPTS = 3


class Inbox:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, beat: str, evidence_ids: list[str], at: datetime) -> None:
        """Add evidence; anything already there (considered or not) is left as it was."""
        if not evidence_ids:
            return
        dialect = postgresql if self._engine.dialect.name == "postgresql" else sqlite
        rows = [{"beat": beat, "evidence_id": ev, "added_at": at.astimezone(UTC), "attempts": 0}
                for ev in dict.fromkeys(evidence_ids)]  # fmt: skip
        with self._engine.begin() as conn:
            conn.execute(dialect.insert(inbox).values(rows).on_conflict_do_nothing())

    def pending(self, beat: str, since: datetime) -> list[str]:
        """Evidence added since `since` that the desk hasn't decided on, by id."""
        query = (
            select(inbox.c.evidence_id)
            .where(inbox.c.beat == beat, inbox.c.considered_at.is_(None))
            .where(inbox.c.added_at >= since.astimezone(UTC))
            .order_by(inbox.c.evidence_id)
        )
        with self._engine.connect() as conn:
            return list(conn.execute(query).scalars())

    def considered_since(self, beat: str, since: datetime) -> list[str]:
        """Evidence added since `since` that the desk has already decided on: context for new
        candidates about the same entities (a later post can corroborate a skipped one)."""
        query = (
            select(inbox.c.evidence_id)
            .where(inbox.c.beat == beat, inbox.c.considered_at.is_not(None))
            .where(inbox.c.added_at >= since.astimezone(UTC))
            .order_by(inbox.c.evidence_id)
        )
        with self._engine.connect() as conn:
            return list(conn.execute(query).scalars())

    def expire(self, beat: str, before: datetime, at: datetime) -> int:
        """Take evidence added before `before` that is still undecided out of the inbox, and say
        how much: it's too old to make a story, and it shouldn't vanish without a trace."""
        with self._engine.begin() as conn:
            result = conn.execute(
                update(inbox)
                .where(inbox.c.beat == beat, inbox.c.considered_at.is_(None))
                .where(inbox.c.added_at < before.astimezone(UTC))
                .values(considered_at=at.astimezone(UTC))
            )
            return int(result.rowcount)

    def mark_considered(self, beat: str, evidence_ids: list[str], at: datetime) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                update(inbox)
                .where(inbox.c.beat == beat, inbox.c.evidence_id.in_(evidence_ids))
                .where(inbox.c.considered_at.is_(None))
                .values(considered_at=at.astimezone(UTC))
            )

    def record_failure(self, beat: str, evidence_ids: list[str], at: datetime) -> None:
        mine = (inbox.c.beat == beat, inbox.c.evidence_id.in_(evidence_ids))
        with self._engine.begin() as conn:
            conn.execute(update(inbox).where(*mine).values(attempts=inbox.c.attempts + 1))
            conn.execute(
                update(inbox)
                .where(*mine, inbox.c.considered_at.is_(None))
                .where(inbox.c.attempts >= MAX_ATTEMPTS)
                .values(considered_at=at.astimezone(UTC))
            )
