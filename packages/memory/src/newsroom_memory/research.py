"""Each story's research, beside its row: what each source gave it (ADR 0041) and the outline
it was written from (ADR 0042), for the desk's Research panel; and, for a story waiting to be
written, the desk's plan (ADR 0044). Never part of the story file, so
never exported or published (ADR 0033)."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine, delete, insert, select

from newsroom_memory.indexing import index_research
from newsroom_memory.tables import story_research


@dataclass(frozen=True)
class Research:
    notes: dict[str, Any] | None
    outline: dict[str, Any] | None
    plan: dict[str, Any] | None = None  # for a story waiting to be written (ADR 0044)


class ResearchStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def save(
        self,
        story_id: str,
        at: datetime,
        notes: dict[str, Any] | None = None,
        outline: dict[str, Any] | None = None,
        plan: dict[str, Any] | None = None,
    ) -> None:
        """The story's research, replacing any it had. The story's row must exist."""
        if notes is None and outline is None and plan is None:
            raise ValueError("nothing to keep: no notes, outline or plan")
        with self._engine.begin() as conn:
            conn.execute(delete(story_research).where(story_research.c.story_id == story_id))
            conn.execute(
                insert(story_research).values(
                    story_id=story_id,
                    notes=notes,
                    outline=outline,
                    plan=plan,
                    created=at.astimezone(UTC),
                )
            )
            index_research(conn, story_id, notes, outline, at, at)  # in memory (ADR 0075)

    def get(self, story_id: str) -> Research | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(
                    story_research.c.notes, story_research.c.outline, story_research.c.plan
                ).where(story_research.c.story_id == story_id)
            ).first()
        if row is None:
            return None
        return Research(
            dict(row.notes) if row.notes is not None else None,
            dict(row.outline) if row.outline is not None else None,
            dict(row.plan) if row.plan is not None else None,
        )
