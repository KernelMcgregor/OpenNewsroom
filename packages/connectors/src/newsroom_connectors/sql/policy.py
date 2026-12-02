"""The owner's usage policy for a connection (ADR 0069; the owner's rules, 2026-12-01).

- Sampling is off until the owner turns it on: until then nothing can be read.
- With it on, every included column can be read unless the owner switches it off; a column
  that's off is never sampled and never queried.
- An excluded table is as if it didn't exist: never sampled, never queried, never named.
- A view is usable only when every table it reads is usable with nothing switched off: it could
  show an excluded table, or a switched-off column under another name. So is a Postgres table
  others inherit from, which reads their rows too.
- A generated column is usable only while every column of its table is: it can show them.
- Names found after sampling was turned on wait for review (`pending`) and aren't used until the
  owner decides; a renamed column is one of them, so no choice carries over unasked.

The choices are kept by name, apart from any read of the schema, so they outlive its changes.
This module only computes; the checker and the SQLite authorizer enforce, never a prompt.
"""

from collections.abc import Collection
from dataclasses import dataclass, field

from newsroom_connectors.sql.checker import Dialect
from newsroom_connectors.sql.introspect import table_name
from newsroom_schema.database_schema import DatabaseSchema, Table


@dataclass(frozen=True)
class UsagePolicy:
    sampling: bool = False
    excluded_tables: frozenset[str] = field(default_factory=frozenset)  # "table" / "schema.table"
    off_columns: frozenset[str] = field(default_factory=frozenset)  # "table.column"
    pending: frozenset[str] = field(default_factory=frozenset)  # new names awaiting review


def usable(
    schema: DatabaseSchema,
    policy: UsagePolicy,
    dialect: Dialect,
    only: Collection[str] | None = None,
) -> dict[str, list[str]]:
    """What may be read: each usable table or view, by the name the checker reads it by, with
    its usable columns. Empty while sampling is off. `only` narrows it to a beat's choice of
    tables, as if the others were excluded: a chosen view over a table not chosen goes too."""
    if not policy.sampling:
        return {}
    chosen = None if only is None else {_key(name, dialect) for name in only}
    # SQLite ignores case in names: a choice made as `Wards` holds for `wards` too, so a
    # rename in case alone never lets an excluded table back in.
    out = {_key(name, dialect) for name in policy.excluded_tables | policy.pending}
    hidden = {_key(name, dialect) for name in policy.off_columns | policy.pending}
    tables = {table_name(t): t for t in schema.tables}
    can: dict[str, list[str]] = {}
    for name, table in tables.items():
        if _key(name, dialect) in out:
            continue
        if chosen is not None and _key(name, dialect) not in chosen:
            continue
        columns = [c.name for c in table.columns
                   if _key(f"{name}.{c.name}", dialect) not in hidden]  # fmt: skip
        if len(columns) < len(table.columns):
            # A generated column can show the hidden ones it's computed from (`upper(email)`).
            columns = [c.name for c in table.columns if c.name in columns and not c.generated]
        if columns:  # a table with every column off can't be read at all
            can[name] = columns
    # Until nothing more drops out: a view over a view over a hidden table is hidden too.
    changed = True
    while changed:
        changed = False
        for name, table in tables.items():
            # A view, or a table others inherit from: usable only while what it reads is.
            reads_more = table.kind == "view" or table.reads is not None
            if reads_more and name in can and not _whole(table, tables, can, dialect):
                del can[name]
                changed = True
    return {_key(name, dialect): columns for name, columns in can.items()}


def broken_joins(schema: DatabaseSchema, policy: UsagePolicy) -> list[str]:
    """The joins the policy breaks, in plain words: a bridge table excluded between two tables
    that stay, or a key column switched off."""
    tables = {table_name(t): t for t in schema.tables}
    gone = policy.excluded_tables
    said = []
    for name, table in tables.items():
        targets = [_target(fk.schema_, fk.table) for fk in table.foreign_keys]
        kept = sorted({t for t in targets if t not in gone})
        if name in gone:
            for i, first in enumerate(kept):
                for second in kept[i + 1 :]:
                    said.append(f"{first} and {second} can no longer be joined through {name}")
            continue
        for fk in table.foreign_keys:
            target = _target(fk.schema_, fk.table)
            if target in gone:
                continue
            off = [f"{name}.{c}" for c in fk.columns if f"{name}.{c}" in policy.off_columns]
            off += [f"{target}.{c}" for c in fk.references if f"{target}.{c}" in policy.off_columns]
            if off:
                said.append(f"{off[0]} is switched off, so {name} can't be joined to {target}")
    return said


def _whole(
    view: Table, tables: dict[str, Table], can: dict[str, list[str]], dialect: Dialect
) -> bool:
    """Every table the view reads is usable, with all its columns."""
    for base in view.reads or ["?"]:
        found = next((n for n in tables if _key(n, dialect) == _key(base, dialect)), None)
        if found is None or found not in can or len(can[found]) != len(tables[found].columns):
            return False
    return True


def _target(schema: str | None, table: str) -> str:
    return f"{schema}.{table}" if schema else table


def _key(name: str, dialect: Dialect) -> str:
    """A table's name as the checker reads it: SQLite folds every name to lower case."""
    return name.lower() if dialect == "sqlite" else name
