"""Taking samples of a connection (docs/memory.md Part 3, ADR 0069): a few distinct values per
column, and min and max for numbers and dates. They're what tell a date of birth from the date of
a last fight, when the model drafts what each column means.

Only once the owner has turned sampling on, and only from what the usage policy leaves usable:
every sampling query goes through the checker with the policy, then the runner, which checks it
again (and on SQLite, holds it inside the engine too). A column that's off is never read.
"""

import json
import re
from collections.abc import Mapping, Sequence
from typing import Protocol

from newsroom_connectors.sql.checker import CheckedQuery, Dialect, UnsafeQuery, check_query
from newsroom_connectors.sql.introspect import fingerprint, table_name
from newsroom_connectors.sql.runners import QueryFailed, QueryResult
from newsroom_schema.database_samples import ColumnSample, DatabaseSamples
from newsroom_schema.database_schema import DatabaseSchema

VALUES = 5  # distinct values per column
WIDTH = 80  # characters per value: enough to tell a kind of value, not to copy a record
# Types whose min and max mean something: numbers, dates and times (`int\w*` takes in Postgres
# `interval` too, whose min and max mean something as well).
_RANGED = re.compile(
    r"^(int\w*|integer|smallint|bigint|tinyint|mediumint|real|float\w*|double|numeric|decimal"
    r"|date|datetime|time|timestamp\w*)\b",
    re.IGNORECASE,
)


class Runs(Protocol):
    def run(self, query: CheckedQuery) -> QueryResult: ...


def take_samples(
    runner: Runs,
    schema: DatabaseSchema,
    can: Mapping[str, Sequence[str]],
    dialect: Dialect,
    values: int = VALUES,
    width: int = WIDTH,
) -> DatabaseSamples:
    """Samples of every usable column (`can`, from `policy.usable`), in the structure's order.
    One column that can't be read (too slow, say) is kept with why, and never stops the others;
    a connection that can't be used at all (unreachable, or on Postgres a structure changed
    since it was read) raises QueryFailed before anything is sampled."""
    if any(can.values()):
        runner.run(check_query("SELECT 1", dialect, readable=can))  # reachable, structure current
    taken = []
    for table in schema.tables:
        name = table_name(table)
        key = name.lower() if dialect == "sqlite" else name
        columns = set(can.get(key, ()))
        source = ".".join(_quoted(p) for p in (table.schema_, table.name) if p)
        for column in table.columns:
            if column.name not in columns:
                continue
            sample = ColumnSample(table=key, column=column.name, values=[])
            field = _quoted(column.name)
            try:
                found = _values(runner, field, source, dialect, can, values + 1, width)
                sample.values, sample.more = found[:values], len(found) > values
                if _RANGED.match(column.type):
                    sample.min, sample.max = _range(runner, field, source, dialect, can, width)
            except (QueryFailed, UnsafeQuery) as exc:
                sample.failed = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
            taken.append(sample)
    return DatabaseSamples(fingerprint=fingerprint(schema), columns=taken)


def _values(
    runner: Runs,
    field: str,
    source: str,
    dialect: Dialect,
    can: Mapping[str, Sequence[str]],
    values: int,
    width: int,
) -> list[str]:
    distinct = f"SELECT DISTINCT {field} FROM {source} WHERE {field} IS NOT NULL LIMIT {values}"
    try:
        rows = runner.run(check_query(distinct, dialect, readable=can)).rows
    except QueryFailed as exc:
        if "equality operator" not in str(exc):
            raise  # too slow, or gone: reading without DISTINCT would only fail again
        # A type with no equality (Postgres json, say) can't be DISTINCT: read a few more and
        # keep the different ones.
        plain = f"SELECT {field} FROM {source} WHERE {field} IS NOT NULL LIMIT {values * 4}"
        rows = runner.run(check_query(plain, dialect, readable=can)).rows
    found: list[str] = []
    for value, *_ in rows:
        text = _text(value, width)
        if text not in found:
            found.append(text)
    return found[:values]


def _range(
    runner: Runs,
    field: str,
    source: str,
    dialect: Dialect,
    can: Mapping[str, Sequence[str]],
    width: int,
) -> tuple[str | None, str | None]:
    sql = f"SELECT min({field}), max({field}) FROM {source}"
    rows = runner.run(check_query(sql, dialect, readable=can)).rows
    low, high = rows[0] if rows else (None, None)
    return (
        None if low is None else _text(low, width),
        None if high is None else _text(high, width),
    )


def _text(value: object, width: int) -> str:
    if isinstance(value, bytes | bytearray | memoryview):
        return f"<{len(value)} bytes>"
    # JSON as the database holds it, not as Python prints it
    text = json.dumps(value, default=str) if isinstance(value, dict | list) else str(value)
    return text if len(text) <= width else text[: width - 1] + "…"


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'
