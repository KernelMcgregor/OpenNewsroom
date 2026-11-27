"""Assignments (spec: Assignments, "research this topic"; ADR 0023): a person's topic, the pitch
the agents came back with, and what became of it."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine, insert, select, update

from newsroom_memory.tables import assignments


@dataclass(frozen=True)
class Assignment:
    id: str
    beat: str
    topic: str
    created: datetime
    status: str  # pitched | written | dropped
    pitch: dict[str, Any]
    story_id: str | None


class AssignmentStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, assignment_id: str, beat: str, topic: str, created: datetime,
            pitch: dict[str, Any]) -> None:  # fmt: skip
        with self._engine.begin() as conn:
            conn.execute(insert(assignments).values(id=assignment_id, beat=beat, topic=topic,
                                                    created=created.astimezone(UTC),
                                                    status="pitched", pitch=pitch))  # fmt: skip

    def get(self, assignment_id: str) -> Assignment | None:
        with self._engine.connect() as conn:
            row = conn.execute(select(assignments).where(assignments.c.id == assignment_id)).first()
        return None if row is None else _assignment(row)

    def list(self, beat: str | None = None) -> list[Assignment]:
        query = select(assignments).order_by(assignments.c.created.desc())
        if beat is not None:
            query = query.where(assignments.c.beat == beat)
        with self._engine.connect() as conn:
            return [_assignment(row) for row in conn.execute(query)]

    def mark(self, assignment_id: str, status: str, story_id: str | None = None) -> None:
        with self._engine.begin() as conn:
            conn.execute(update(assignments).where(assignments.c.id == assignment_id)
                         .values(status=status, story_id=story_id))  # fmt: skip


def _assignment(row: Any) -> Assignment:
    created = row.created if row.created.tzinfo else row.created.replace(tzinfo=UTC)
    return Assignment(row.id, row.beat, row.topic, created, row.status, dict(row.pitch),
                      row.story_id)  # fmt: skip
