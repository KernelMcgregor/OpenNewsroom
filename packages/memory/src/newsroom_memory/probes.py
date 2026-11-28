"""Beat probe sessions (docs/beat-probe.md, ADR 0035): a profile being built, the questions
asked about it, the example stories shown for reactions (ADR 0036), and the beat it became.
This store only keeps them; `newsroom_core.probe.session` runs the loop and checks the profile."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine, insert, select, update

from newsroom_memory.tables import probe_sessions


@dataclass(frozen=True)
class ProbeRow:
    id: str
    name: str
    description: str
    status: str  # asking | reacting | playback | confirmed
    profile: dict[str, Any]
    questions: list[dict[str, Any]]
    beat: str | None
    created: datetime
    updated: datetime
    examples: list[dict[str, Any]] = field(default_factory=list)  # ADR 0036


class ProbeStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, row: ProbeRow) -> None:
        with self._engine.begin() as conn:
            created = row.created.astimezone(UTC)
            conn.execute(insert(probe_sessions).values(**_values(row), id=row.id, created=created))

    def save(self, row: ProbeRow) -> None:
        """Replace a session's state; when it was created stays as it was."""
        with self._engine.begin() as conn:
            result = conn.execute(
                update(probe_sessions).where(probe_sessions.c.id == row.id).values(**_values(row))
            )
            if result.rowcount == 0:
                raise KeyError(f"no probe session {row.id}")

    def get(self, probe_id: str) -> ProbeRow | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(probe_sessions).where(probe_sessions.c.id == probe_id)
            ).first()
        return None if row is None else _row(row)


def _values(row: ProbeRow) -> dict[str, Any]:
    return {
        "name": row.name,
        "description": row.description,
        "status": row.status,
        "profile": row.profile,
        "questions": row.questions,
        "examples": row.examples,
        "beat": row.beat,
        "updated": row.updated.astimezone(UTC),
    }


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _row(row: Any) -> ProbeRow:
    return ProbeRow(
        row.id,
        row.name,
        row.description,
        row.status,
        dict(row.profile),
        list(row.questions),
        row.beat,
        _aware(row.created),
        _aware(row.updated),
        list(row.examples or []),
    )
