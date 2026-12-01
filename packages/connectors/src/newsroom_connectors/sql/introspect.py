"""Reading a connection's structure (docs/memory.md Part 3; ADR 0069): tables, views, columns,
types, keys, comments and row counts, from the database's own catalog. Never a value: that is
sampling, which the owner turns on (step 3, the usage policy).

Our own catalog queries, never a model's, so they don't go through the checker (SQLite's catalog
is PRAGMAs, which the checker rightly refuses); they still run on a read-only connection.

The fingerprint is a hash of the structure only (names, types, keys), so a change in the data
never looks like a change in the schema, and a change in the schema is never missed.
"""

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field
from typing import Any

from newsroom_schema.database_schema import Column, DatabaseSchema, ForeignKey, Table


def read_sqlite(db: sqlite3.Connection) -> DatabaseSchema:
    """The structure of an open, read-only SQLite connection."""
    objects = db.execute(
        "SELECT name, type FROM sqlite_master WHERE type IN ('table', 'view') "
        "AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\' ORDER BY name"
    ).fetchall()
    estimates = _sqlite_estimates(db)
    tables = []
    for name, kind in objects:
        quoted = '"' + name.replace('"', '""') + '"'
        try:
            columns = [
                Column(
                    name=col,
                    type=kind_of or "",
                    nullable=not notnull and not pk,
                    primary_key=bool(pk),
                )
                for _, col, kind_of, notnull, _, pk in db.execute(f"PRAGMA table_info({quoted})")
            ]
            keys: dict[int, dict[str, Any]] = {}
            for key_id, seq, other, here, there, *_ in db.execute(
                f"PRAGMA foreign_key_list({quoted})"
            ):
                key = keys.setdefault(key_id, {"columns": [], "table": other, "references": []})
                key["columns"].append(here)
                # `REFERENCES members` with no column means the target's primary key.
                key["references"].append(there or _primary_key(db, other, seq))
        except sqlite3.Error:
            if kind != "view":
                raise
            # A view over a table since dropped can't say its columns: kept, with none, so
            # one stale view never stops the whole read.
            columns, keys = [], {}
        # Never `count(*)`: counting reads the owner's rows, and connecting reads structure
        # only. SQLite's own statistics, when ANALYZE has kept them, are structure.
        rows = estimates.get(name) if kind == "table" else None
        tables.append(Table(name=name, kind=kind, rows=rows, columns=columns,
                            foreign_keys=[ForeignKey(**k) for k in keys.values()]))  # fmt: skip
    return DatabaseSchema(tables=tables)


def _sqlite_estimates(db: sqlite3.Connection) -> dict[str, int]:
    """Row counts SQLite keeps in `sqlite_stat1` after ANALYZE, if it has: never a count."""
    try:
        # Every row for a table, whatever its index, starts with the table's row count.
        rows = db.execute("SELECT tbl, stat FROM sqlite_stat1")
        found = {}
        for table, stat in rows.fetchall():
            first = str(stat).split()[0] if stat else ""
            if first.isdigit():
                found[table] = int(first)
        return found
    except sqlite3.Error:
        return {}  # never analysed: unknown


def _primary_key(db: sqlite3.Connection, table: str, position: int) -> str:
    quoted = '"' + table.replace('"', '""') + '"'
    keys = sorted((pk, name) for _, name, _, _, _, pk in db.execute(f"PRAGMA table_info({quoted})")
                  if pk)  # fmt: skip
    return keys[position][1] if position < len(keys) else ""


# Postgres: the owner's schemas only, never the system's, and only what this login can read.
_SKIP = "('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg\\_toast%'"
_PG_TABLES = f"""
SELECT n.nspname, c.relname, c.relkind,
       -- An estimate only once Postgres has one: a never-analysed table reads -1 on 14+ and
       -- 0 before, so a 0 counts only after an ANALYZE or VACUUM.
       CASE WHEN c.reltuples > 0 OR (c.reltuples = 0 AND COALESCE(
                 pg_stat_get_last_analyze_time(c.oid), pg_stat_get_last_autoanalyze_time(c.oid),
                 pg_stat_get_last_vacuum_time(c.oid), pg_stat_get_last_autovacuum_time(c.oid))
                 IS NOT NULL)
            THEN c.reltuples::bigint END,
       obj_description(c.oid, 'pg_class'),
       c.oid
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f') AND NOT c.relispartition
  AND n.nspname NOT IN {_SKIP}
  AND n.nspname NOT LIKE 'pg\\_temp%'
  AND has_schema_privilege(n.oid, 'USAGE')
  AND has_any_column_privilege(c.oid, 'SELECT')
ORDER BY 1, 2
"""
_PG_COLUMNS = """
SELECT a.attrelid, a.attname, format_type(a.atttypid, a.atttypmod), NOT a.attnotnull,
       COALESCE(a.attnum = ANY(i.indkey), false), col_description(a.attrelid, a.attnum)
FROM pg_attribute a
LEFT JOIN pg_index i ON i.indrelid = a.attrelid AND i.indisprimary
WHERE a.attrelid = ANY(%s) AND a.attnum > 0 AND NOT a.attisdropped
ORDER BY a.attrelid, a.attnum
"""
_PG_KEYS = """
SELECT k.conrelid, fn.nspname, f.relname,
       ARRAY(SELECT attname FROM pg_attribute WHERE attrelid = k.conrelid
             AND attnum = ANY(k.conkey) ORDER BY array_position(k.conkey, attnum)),
       ARRAY(SELECT attname FROM pg_attribute WHERE attrelid = k.confrelid
             AND attnum = ANY(k.confkey) ORDER BY array_position(k.confkey, attnum))
FROM pg_constraint k JOIN pg_class f ON f.oid = k.confrelid
JOIN pg_namespace fn ON fn.oid = f.relnamespace
WHERE k.contype = 'f' AND k.conrelid = ANY(%s)
  AND has_any_column_privilege(k.confrelid, 'SELECT')
ORDER BY k.conrelid, k.conname
"""
_KINDS = {"r": "table", "p": "table", "f": "table", "v": "view", "m": "view"}


def read_postgres(cursor: Any) -> DatabaseSchema:
    """The structure seen through an open, read-only Postgres cursor: what this login can see."""
    found = cursor.execute(_PG_TABLES).fetchall()
    oids = [row[5] for row in found]
    columns: dict[int, list[Column]] = {}
    for oid, name, kind, nullable, pk, comment in cursor.execute(_PG_COLUMNS, (oids,)).fetchall():
        column = Column(
            name=name, type=kind, nullable=bool(nullable), primary_key=bool(pk), comment=comment
        )
        columns.setdefault(oid, []).append(column)
    keys: dict[int, list[ForeignKey]] = {}
    for oid, schema, table, here, there in cursor.execute(_PG_KEYS, (oids,)).fetchall():
        keys.setdefault(oid, []).append(
            ForeignKey.model_validate(
                {"columns": list(here), "schema": schema, "table": table, "references": list(there)}
            )
        )
    tables = [
        Table.model_validate(
            {
                "schema": schema,
                "name": name,
                "kind": _KINDS[kind],
                "rows": int(rows)
                if rows is not None and rows >= 0 and _KINDS[kind] == "table"
                else None,
                "comment": comment,
                "columns": columns.get(oid, []),
                "foreign_keys": keys.get(oid, []),
            }
        )
        for schema, name, kind, rows, comment, oid in found
    ]
    return DatabaseSchema(tables=tables)


def fingerprint(schema: DatabaseSchema) -> str:
    """A sha256 of the structure only: names, kinds, types, nullability and keys. Row counts and
    comments change without the structure changing, so they're left out."""
    shape = sorted(
        [
            t.schema_ or "",
            t.name,
            t.kind,
            sorted([c.name, c.type, c.nullable, c.primary_key] for c in t.columns),
            sorted(
                [fk.columns, fk.schema_ or "", fk.table, fk.references] for fk in t.foreign_keys
            ),
        ]
        for t in schema.tables
    )
    return hashlib.sha256(json.dumps(shape).encode()).hexdigest()


@dataclass(frozen=True)
class SchemaChanges:
    """What changed between two reads, by name (`schema.table` and `table.column`): everything
    the fingerprint covers, so a changed fingerprint always names a change."""

    added_tables: list[str] = field(default_factory=list)
    removed_tables: list[str] = field(default_factory=list)
    changed_tables: list[str] = field(default_factory=list)  # a table became a view, or keys
    added_columns: list[str] = field(default_factory=list)
    removed_columns: list[str] = field(default_factory=list)
    retyped_columns: list[str] = field(default_factory=list)
    changed_columns: list[str] = field(default_factory=list)  # nullable or primary key

    def __bool__(self) -> bool:
        return any((self.added_tables, self.removed_tables, self.changed_tables,
                    self.added_columns, self.removed_columns, self.retyped_columns,
                    self.changed_columns))  # fmt: skip


def schema_changes(before: DatabaseSchema, after: DatabaseSchema) -> SchemaChanges:
    old, new = _by_name(before), _by_name(after)
    changes = SchemaChanges(
        added_tables=sorted(set(new) - set(old)), removed_tables=sorted(set(old) - set(new))
    )
    for name in sorted(set(old) & set(new)):
        if old[name].kind != new[name].kind or _keys(old[name]) != _keys(new[name]):
            changes.changed_tables.append(name)
        was = {c.name: c for c in old[name].columns}
        now = {c.name: c for c in new[name].columns}
        changes.added_columns.extend(f"{name}.{c}" for c in sorted(set(now) - set(was)))
        changes.removed_columns.extend(f"{name}.{c}" for c in sorted(set(was) - set(now)))
        for c in sorted(set(was) & set(now)):
            if was[c].type != now[c].type:
                changes.retyped_columns.append(f"{name}.{c}")
            elif (was[c].nullable, was[c].primary_key) != (now[c].nullable, now[c].primary_key):
                changes.changed_columns.append(f"{name}.{c}")
    return changes


def _keys(table: Table) -> list[list[Any]]:
    return sorted([fk.columns, fk.schema_ or "", fk.table, fk.references]
                  for fk in table.foreign_keys)  # fmt: skip


def table_name(table: Table) -> str:
    return f"{table.schema_}.{table.name}" if table.schema_ else table.name


def _by_name(schema: DatabaseSchema) -> dict[str, Table]:
    return {table_name(t): t for t in schema.tables}
