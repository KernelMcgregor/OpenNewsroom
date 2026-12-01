"""Database connection rows (docs/memory.md Part 3, ADR 0068): each connection's settings, in
the shape of connection.schema.json. This store only keeps them; `newsroom_core.connections`
checks them, and keeps their secrets in the home's settings.env, never here."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine, select, update

from newsroom_memory.ledger import _dialect
from newsroom_memory.tables import connections


@dataclass(frozen=True)
class ConnectionRow:
    name: str
    kind: str
    settings: dict[str, Any]
    updated: datetime | None = field(default=None, compare=False)


class ConnectionRecords:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def save(self, row: ConnectionRow, now: datetime) -> None:
        """Add the connection, or replace its settings and keep when it was made. Saving a
        removed one brings it back."""
        values: dict[str, Any] = {"kind": row.kind, "settings": row.settings, "removed": False,
                                  "updated": now.astimezone(UTC)}  # fmt: skip
        with self._engine.begin() as conn:
            conn.execute(
                _dialect(conn)
                .insert(connections)
                .values(name=row.name, created=now.astimezone(UTC), **values)
                .on_conflict_do_update(index_elements=["name"], set_=values)
            )

    def get(self, name: str) -> ConnectionRow | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(connections).where(
                    connections.c.name == name, connections.c.removed.is_(False)
                )
            ).first()
        return None if row is None else _row(row)

    def names(self) -> list[str]:
        """Every connection, oldest first."""
        query = (select(connections.c.name).where(connections.c.removed.is_(False))
                 .order_by(connections.c.created, connections.c.name))  # fmt: skip
        with self._engine.connect() as conn:
            return list(conn.scalars(query))

    def remove(self, name: str) -> bool:
        with self._engine.begin() as conn:
            result = conn.execute(
                update(connections)
                .where(connections.c.name == name, connections.c.removed.is_(False))
                .values(removed=True)
            )
            return result.rowcount > 0


def _row(row: Any) -> ConnectionRow:
    moment = row.updated if row.updated.tzinfo else row.updated.replace(tzinfo=UTC)
    return ConnectionRow(row.name, row.kind, dict(row.settings), moment)
