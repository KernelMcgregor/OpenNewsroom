"""Beat rows (ADR 0034): each beat's configuration, in the shape of its pack files. This store
only keeps them; `newsroom_core.beats` checks them against the schemas and builds the pack."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine, delete, select

from newsroom_memory.ledger import _dialect
from newsroom_memory.tables import beats


@dataclass(frozen=True)
class BeatRow:
    slug: str
    beat: dict[str, Any]
    sources: dict[str, Any]
    entities: list[dict[str, Any]]
    style: str
    news: str = ""
    templates: dict[str, str] = field(default_factory=dict)
    profile: dict[str, Any] | None = None
    imported_from: str | None = None


class BeatRecords:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def save(self, row: BeatRow, now: datetime) -> None:
        """Add the beat, or replace its configuration and keep when it was created."""
        values: dict[str, Any] = {
            "beat": row.beat,
            "sources": row.sources,
            "entities": row.entities,
            "style": row.style,
            "news": row.news,
            "templates": row.templates,
            "profile": row.profile,
            "imported_from": row.imported_from,
            "updated": now.astimezone(UTC),
        }
        with self._engine.begin() as conn:
            conn.execute(
                _dialect(conn)
                .insert(beats)
                .values(slug=row.slug, created=now.astimezone(UTC), **values)
                .on_conflict_do_update(index_elements=["slug"], set_=values)
            )

    def get(self, slug: str) -> BeatRow | None:
        with self._engine.connect() as conn:
            row = conn.execute(select(beats).where(beats.c.slug == slug)).first()
        return None if row is None else _row(row)

    def slugs(self) -> list[str]:
        """Every beat, oldest first: the order the desk lists them (and colours them) in."""
        with self._engine.connect() as conn:
            return list(conn.scalars(select(beats.c.slug).order_by(beats.c.created, beats.c.slug)))

    def remove(self, slug: str) -> bool:
        with self._engine.begin() as conn:
            return conn.execute(delete(beats).where(beats.c.slug == slug)).rowcount > 0


def _row(row: Any) -> BeatRow:
    return BeatRow(row.slug, dict(row.beat), dict(row.sources), list(row.entities), row.style,
                   row.news, dict(row.templates), row.profile, row.imported_from)  # fmt: skip
