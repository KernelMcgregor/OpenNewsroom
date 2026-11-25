"""The story event log: every state change, in order, with its reason (spec: Architecture)."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine, insert, select

from newsroom_memory.tables import story_events


@dataclass(frozen=True)
class Event:
    at: datetime
    status: str
    note: dict[str, Any]


class EventLog:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def record(self, story_id: str, status: str, at: datetime, **note: Any) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                insert(story_events).values(
                    story_id=story_id, status=status, at=at.astimezone(UTC), note=note
                )
            )

    def history(self, story_id: str) -> list[Event]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(story_events)
                .where(story_events.c.story_id == story_id)
                .order_by(story_events.c.id)
            ).all()
        return [Event(_utc(r.at), r.status, r.note) for r in rows]

    def status(self, story_id: str) -> str | None:
        history = self.history(story_id)
        return history[-1].status if history else None


def _utc(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)
