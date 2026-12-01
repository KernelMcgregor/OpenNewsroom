"""Beat rows (ADR 0034): each beat's configuration, in the shape of its pack files. This store
only keeps them; `newsroom_core.beats` checks them against the schemas and builds the pack."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine, select, update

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
    voice: dict[str, Any] | None = None  # voice.json (ADR 0054)
    # When the row was last saved, as read back; an edit checks it so it never overwrites a
    # change it didn't see (ADR 0067). Not part of the beat, so not compared.
    updated: datetime | None = field(default=None, compare=False)


class BeatRecords:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def save(self, row: BeatRow, now: datetime, expected: datetime | None = None) -> bool:
        """Add the beat, or replace its configuration and keep when it was created. With
        `expected`, only replace a beat last saved then: the check and the write are one
        statement, so two saves can't both pass it. False if it wasn't (ADR 0067)."""
        values: dict[str, Any] = {
            "beat": row.beat,
            "sources": row.sources,
            "entities": row.entities,
            "style": row.style,
            "news": row.news,
            "templates": row.templates,
            "profile": row.profile,
            "imported_from": row.imported_from,
            "voice": row.voice,
            "removed": False,
            "updated": now.astimezone(UTC),
        }
        with self._engine.begin() as conn:
            if expected is not None:
                result = conn.execute(
                    update(beats)
                    .where(
                        beats.c.slug == row.slug,
                        beats.c.removed.is_(False),
                        beats.c.updated == expected.astimezone(UTC),
                    )
                    .values(**values)
                )
                return result.rowcount > 0
            conn.execute(
                _dialect(conn)
                .insert(beats)
                .values(slug=row.slug, created=now.astimezone(UTC), **values)
                .on_conflict_do_update(index_elements=["slug"], set_=values)
            )
        return True

    def get(self, slug: str) -> BeatRow | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(beats).where(beats.c.slug == slug, beats.c.removed.is_(False))
            ).first()
        return None if row is None else _row(row)

    def slugs(self, removed: bool = False) -> list[str]:
        """Every beat, oldest first: the order the desk lists them (and colours them) in. With
        `removed`, beats a person removed too."""
        query = select(beats.c.slug).order_by(beats.c.created, beats.c.slug)
        if not removed:
            query = query.where(beats.c.removed.is_(False))
        with self._engine.connect() as conn:
            return list(conn.scalars(query))

    def remove(self, slug: str) -> bool:
        """Mark a beat removed. Saving it again brings it back."""
        with self._engine.begin() as conn:
            result = conn.execute(
                update(beats)
                .where(beats.c.slug == slug, beats.c.removed.is_(False))
                .values(removed=True)
            )
            return result.rowcount > 0


def _row(row: Any) -> BeatRow:
    return BeatRow(row.slug, dict(row.beat), dict(row.sources), list(row.entities), row.style,
                   row.news, dict(row.templates), row.profile, row.imported_from,
                   row.voice, _utc(row.updated))  # fmt: skip


def _utc(moment: datetime) -> datetime:
    return (
        moment.astimezone(UTC) if moment.tzinfo else moment.replace(tzinfo=UTC)
    )  # SQLite drops it
