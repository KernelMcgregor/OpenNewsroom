"""Each story's research, beside its row (ADR 0041): what each source gave it, for the desk's
Research panel. Never part of the story file, so never exported or published (ADR 0033)."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine, delete, insert, select

from newsroom_memory.tables import story_research


class ResearchStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def save(self, story_id: str, notes: dict[str, Any], at: datetime) -> None:
        """The story's research notes, replacing any it had. The story's row must exist."""
        with self._engine.begin() as conn:
            conn.execute(delete(story_research).where(story_research.c.story_id == story_id))
            conn.execute(
                insert(story_research).values(
                    story_id=story_id, notes=notes, created=at.astimezone(UTC)
                )
            )

    def get(self, story_id: str) -> dict[str, Any] | None:
        with self._engine.connect() as conn:
            notes = conn.execute(
                select(story_research.c.notes).where(story_research.c.story_id == story_id)
            ).scalar_one_or_none()
        return dict(notes) if notes is not None else None
