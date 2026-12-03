"""What the nightly re-check suggests to a person (ADR 0072), and when it last ran.

A suggestion names a published story and the database answer under it whose rows changed;
never the owner's values. It's open until the person settles it: done (they wrote the
correction or follow-up) or dismissed.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import Engine, Row, select, update

from newsroom_memory.ledger import _dialect
from newsroom_memory.tables import rechecks, suggestions

Kind = Literal["correction", "follow_up"]
How = Literal["done", "dismissed", "unchanged"]  # unchanged: the rows went back


@dataclass(frozen=True)
class Suggestion:
    id: int
    story_id: str
    kind: Kind
    connection: str
    query: str
    found: datetime
    detail: str
    settled: datetime | None = None
    how: str | None = None


class Suggestions:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, story_id: str, kind: Kind, connection: str, query: str, rows_hash: str,
            found: datetime, detail: str) -> bool:  # fmt: skip
        """Kept unless one is open already for the same story and answer, or one was ever made
        for the same rows: a change still waiting isn't said twice, and one a person settled
        comes back only if the rows change again. Whether it was kept."""
        same = select(suggestions.c.id).where(
            suggestions.c.story_id == story_id,
            suggestions.c.query == query,
            suggestions.c.settled.is_(None) | (suggestions.c.rows_hash == rows_hash),
        )
        with self._engine.begin() as conn:
            if conn.execute(same).first() is not None:
                return False
            conn.execute(suggestions.insert().values(
                story_id=story_id, kind=kind, connection=connection, query=query,
                rows_hash=rows_hash, found=found.astimezone(UTC), detail=detail))  # fmt: skip
        return True

    def open(self, story_id: str | None = None) -> list[Suggestion]:
        """Waiting for a person, oldest first."""
        query = select(suggestions).where(suggestions.c.settled.is_(None))
        if story_id is not None:
            query = query.where(suggestions.c.story_id == story_id)
        with self._engine.connect() as conn:
            rows = conn.execute(query.order_by(suggestions.c.found, suggestions.c.id)).all()
        return [_row(r) for r in rows]

    def settle(self, id: int, how: How, now: datetime) -> bool:
        """Whether it was open (and now isn't)."""
        with self._engine.begin() as conn:
            done = conn.execute(
                update(suggestions)
                .where(suggestions.c.id == id, suggestions.c.settled.is_(None))
                .values(settled=now.astimezone(UTC), how=how)
                .returning(suggestions.c.id)
            ).all()
        return bool(done)

    def settle_unchanged(self, story_id: str, query: str, now: datetime) -> int:
        """The answer reads as the story was published again: what was suggested for it no
        longer holds, so it's settled (how: unchanged). How many were."""
        with self._engine.begin() as conn:
            done = conn.execute(
                update(suggestions)
                .where(suggestions.c.story_id == story_id, suggestions.c.query == query,
                       suggestions.c.settled.is_(None))
                .values(settled=now.astimezone(UTC), how="unchanged")
                .returning(suggestions.c.id)
            ).all()  # fmt: skip
        return len(done)

    def forget_connection(self, connection: str) -> None:
        """A connection removed: its suggestions and when it last ran go with it."""
        with self._engine.begin() as conn:
            conn.execute(suggestions.delete().where(suggestions.c.connection == connection))
            conn.execute(rechecks.delete().where(rechecks.c.connection == connection))

    def last_ran(self, connection: str) -> datetime | None:
        with self._engine.connect() as conn:
            ran = conn.scalar(select(rechecks.c.ran).where(rechecks.c.connection == connection))
        return _utc(ran) if ran else None

    def ran(self, connection: str, now: datetime) -> None:
        values = {"connection": connection, "ran": now.astimezone(UTC)}
        with self._engine.begin() as conn:
            insert = _dialect(conn).insert(rechecks).values(**values)
            conn.execute(insert.on_conflict_do_update(index_elements=["connection"],
                                                      set_={"ran": values["ran"]}))  # fmt: skip


def _utc(at: datetime) -> datetime:
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def _row(r: Row[Any]) -> Suggestion:
    return Suggestion(r.id, r.story_id, r.kind, r.connection, r.query, _utc(r.found), r.detail,
                      _utc(r.settled) if r.settled else None, r.how)  # fmt: skip
