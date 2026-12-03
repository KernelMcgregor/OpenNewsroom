"""Database connection rows (docs/memory.md Part 3, ADR 0068): each connection's settings, in
the shape of connection.schema.json. This store only keeps them; `newsroom_core.connections`
checks them, and keeps their secrets in the home's settings.env, never here."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine, select, update

from newsroom_memory.ledger import _dialect
from newsroom_memory.tables import (
    beat_connections,
    connection_dictionaries,
    connection_policies,
    connection_samples,
    connection_schemas,
    connections,
    schema_changes,
)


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


@dataclass(frozen=True)
class SchemaRead:
    """One read of a connection's structure (ADR 0069)."""

    connection: str
    taken: datetime
    fingerprint: str
    snapshot: dict[str, Any]


@dataclass(frozen=True)
class StructureChange:
    """A change found in a connection's structure (ADR 0072), and whether it was reviewed."""

    id: int
    connection: str
    found: datetime
    before: str
    after: str
    changes: dict[str, list[str]]  # added_tables, removed_columns, ...: names
    reviewed: datetime | None


class StructureChanges:
    """Each change found, kept until the connection is forgotten; open until reviewed."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, connection: str, found: datetime, before: str, after: str,
            changes: dict[str, list[str]]) -> None:  # fmt: skip
        with self._engine.begin() as conn:
            conn.execute(schema_changes.insert().values(
                connection=connection, found=found.astimezone(UTC), before=before,
                after=after, changes=changes, reviewed=None))  # fmt: skip

    def history(self, connection: str, open_only: bool = False) -> list[StructureChange]:
        """Newest first."""
        query = select(schema_changes).where(schema_changes.c.connection == connection)
        if open_only:
            query = query.where(schema_changes.c.reviewed.is_(None))
        query = query.order_by(schema_changes.c.found.desc(), schema_changes.c.id.desc())
        with self._engine.connect() as conn:
            rows = conn.execute(query).all()
        return [StructureChange(r.id, r.connection, _utc(r.found), r.before, r.after,
                                {k: list(v) for k, v in dict(r.changes).items()},
                                _utc(r.reviewed) if r.reviewed else None)
                for r in rows]  # fmt: skip

    def review(self, connection: str, now: datetime, through: int) -> int:
        """The open changes the owner saw, reviewed now: those up to `through` (an id), never
        one found after they looked. How many there were."""
        with self._engine.begin() as conn:
            done = conn.execute(
                update(schema_changes)
                .where(schema_changes.c.connection == connection,
                       schema_changes.c.reviewed.is_(None),
                       schema_changes.c.id <= through)
                .values(reviewed=now.astimezone(UTC))
                .returning(schema_changes.c.id)  # a count both backends report
            ).all()  # fmt: skip
        return len(done)

    def forget(self, connection: str) -> None:
        with self._engine.begin() as conn:
            conn.execute(schema_changes.delete().where(schema_changes.c.connection == connection))


def _utc(at: datetime) -> datetime:
    return at if at.tzinfo else at.replace(tzinfo=UTC)


class SchemaReads:
    """Each read kept as history; the newest is the connection's current structure."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, read: SchemaRead) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                connection_schemas.insert().values(
                    connection=read.connection,
                    taken=read.taken.astimezone(UTC),
                    fingerprint=read.fingerprint,
                    snapshot=read.snapshot,
                )
            )

    def forget(self, connection: str) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                connection_schemas.delete().where(connection_schemas.c.connection == connection)
            )

    def latest(self, connection: str) -> SchemaRead | None:
        query = (
            select(connection_schemas)
            .where(connection_schemas.c.connection == connection)
            # The read kept last, whatever time its caller gave (a sweep passes its start)
            .order_by(connection_schemas.c.id.desc())
            .limit(1)
        )
        with self._engine.connect() as conn:
            row = conn.execute(query).first()
        if row is None:
            return None
        taken = row.taken if row.taken.tzinfo else row.taken.replace(tzinfo=UTC)
        return SchemaRead(row.connection, taken, row.fingerprint, dict(row.snapshot))


@dataclass(frozen=True)
class PolicyRow:
    """The owner's usage policy for one connection (ADR 0069), as kept."""

    connection: str
    sampling: bool = False
    excluded_tables: tuple[str, ...] = ()
    off_columns: tuple[str, ...] = ()
    pending: tuple[str, ...] = ()
    ever_sampled: bool = False


class ConnectionPolicies:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def get(self, connection: str) -> PolicyRow:
        """The policy kept for a connection, or the starting one: sampling off, nothing else."""
        with self._engine.connect() as conn:
            row = conn.execute(
                select(connection_policies).where(connection_policies.c.connection == connection)
            ).first()
        if row is None:
            return PolicyRow(connection)
        return PolicyRow(connection, bool(row.sampling), tuple(row.excluded_tables),
                         tuple(row.off_columns), tuple(row.pending),
                         bool(row.ever_sampled))  # fmt: skip

    def save(self, policy: PolicyRow, now: datetime) -> None:
        values: dict[str, Any] = {
            "sampling": policy.sampling,
            "ever_sampled": policy.ever_sampled or policy.sampling,
            "excluded_tables": sorted(policy.excluded_tables),
            "off_columns": sorted(policy.off_columns),
            "pending": sorted(policy.pending),
            "updated": now.astimezone(UTC),
        }
        with self._engine.begin() as conn:
            conn.execute(
                _dialect(conn)
                .insert(connection_policies)
                .values(connection=policy.connection, **values)
                .on_conflict_do_update(index_elements=["connection"], set_=values)
            )

    def forget(self, connection: str) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                connection_policies.delete().where(connection_policies.c.connection == connection)
            )


@dataclass(frozen=True)
class SampleRow:
    """The latest samples of a connection (ADR 0069): database_samples.schema.json."""

    connection: str
    taken: datetime
    samples: dict[str, Any]


class ConnectionSamples:
    """The newest samples only: a new set replaces the old."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def get(self, connection: str) -> SampleRow | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(connection_samples).where(connection_samples.c.connection == connection)
            ).first()
        if row is None:
            return None
        taken = row.taken if row.taken.tzinfo else row.taken.replace(tzinfo=UTC)
        return SampleRow(connection, taken, dict(row.samples))

    def save(self, row: SampleRow) -> None:
        values: dict[str, Any] = {"taken": row.taken.astimezone(UTC), "samples": row.samples}
        with self._engine.begin() as conn:
            conn.execute(
                _dialect(conn)
                .insert(connection_samples)
                .values(connection=row.connection, **values)
                .on_conflict_do_update(index_elements=["connection"], set_=values)
            )

    def forget(self, connection: str) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                connection_samples.delete().where(connection_samples.c.connection == connection)
            )


@dataclass(frozen=True)
class AccessRow:
    """A beat's access to a connection (ADR 0069): its tables, and on Postgres the schemas
    whose every table it may use; both None means all the connection leaves usable."""

    beat: str
    connection: str
    tables: tuple[str, ...] | None = None
    schemas: tuple[str, ...] | None = None


class BeatConnections:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def save(self, row: AccessRow, now: datetime) -> None:
        values: dict[str, Any] = {
            "tables": None if row.tables is None else sorted(row.tables),
            "schemas": None if row.schemas is None else sorted(row.schemas),
            "updated": now.astimezone(UTC),
        }
        with self._engine.begin() as conn:
            conn.execute(
                _dialect(conn)
                .insert(beat_connections)
                .values(beat=row.beat, connection=row.connection, **values)
                .on_conflict_do_update(index_elements=["beat", "connection"], set_=values)
            )

    def remove(self, beat: str, connection: str) -> bool:
        with self._engine.begin() as conn:
            done = conn.execute(
                beat_connections.delete().where(
                    beat_connections.c.beat == beat, beat_connections.c.connection == connection
                )
            )
        return done.rowcount > 0

    def of_beat(self, beat: str) -> list[AccessRow]:
        return self._rows(beat_connections.c.beat == beat)

    def of_connection(self, connection: str) -> list[AccessRow]:
        return self._rows(beat_connections.c.connection == connection)

    def forget_connection(self, connection: str) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                beat_connections.delete().where(beat_connections.c.connection == connection)
            )

    def _rows(self, where: Any) -> list[AccessRow]:
        query = (
            select(beat_connections)
            .where(where)
            .order_by(beat_connections.c.beat, beat_connections.c.connection)
        )
        with self._engine.connect() as conn:
            rows = conn.execute(query).all()
        return [
            AccessRow(
                r.beat,
                r.connection,
                None if r.tables is None else tuple(r.tables),
                None if r.schemas is None else tuple(r.schemas),
            )
            for r in rows
        ]


class ConnectionDictionaries:
    """Each connection's dictionary, as JSON, with a version: a save names the version it read,
    and one made from an older read is refused (the check and the write are one statement)."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def get(self, connection: str) -> tuple[int, dict[str, Any]] | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(connection_dictionaries).where(
                    connection_dictionaries.c.connection == connection
                )
            ).first()
        return None if row is None else (int(row.version), dict(row.dictionary))

    def save(
        self, connection: str, dictionary: dict[str, Any], expected: int, now: datetime
    ) -> bool:
        """Keep it as version `expected + 1`, only if `expected` is the version kept now (0
        for none yet). False if someone saved since."""
        version = expected + 1
        values = {"version": version, "dictionary": {**dictionary, "version": version},
                  "updated": now.astimezone(UTC)}  # fmt: skip
        with self._engine.begin() as conn:
            # RETURNING, not rowcount: Postgres reports -1 for an insert that skips a conflict
            if expected == 0:
                done = conn.execute(
                    _dialect(conn)
                    .insert(connection_dictionaries)
                    .values(connection=connection, **values)
                    .on_conflict_do_nothing(index_elements=["connection"])
                    .returning(connection_dictionaries.c.version)
                )
            else:
                done = conn.execute(
                    update(connection_dictionaries)
                    .where(
                        connection_dictionaries.c.connection == connection,
                        connection_dictionaries.c.version == expected,
                    )
                    .values(**values)
                    .returning(connection_dictionaries.c.version)
                )
            saved = done.first() is not None
        return saved

    def forget(self, connection: str) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                connection_dictionaries.delete().where(
                    connection_dictionaries.c.connection == connection
                )
            )
