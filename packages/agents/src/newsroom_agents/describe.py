"""describe-schema: a connection's data dictionary drafted from its structure and samples
(docs/memory.md Part 3; ADR 0070).

The model sees only what the owner's usage policy leaves usable (ADR 0069): those tables and
columns, their types, keys and the catalog's own comments, and samples of them, all as untrusted
data. It never sees an excluded table or a switched-off column. Code holds what comes back:
- an entry for a table or column it wasn't shown is dropped, so it can't invent one or describe
  a hidden one a comment named;
- a field that quotes a sampled value is dropped and the entry flagged: the dictionary is kept
  as documentation (and exported to git), and holds meanings, never the owner's data;
- each field is cut to the contract's length, and everything is inferred: only the owner
  confirms.
Big schemas go in batches of tables, so no call is too long.
"""

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from newsroom_agents.models import Model, ModelTask, Untrusted
from newsroom_agents.prompts import Prompt
from newsroom_connectors.sql.introspect import table_name
from newsroom_schema.database_samples import ColumnSample, DatabaseSamples
from newsroom_schema.database_schema import DatabaseSchema, Table
from newsroom_schema.dictionary import ColumnMeaning, Dictionary, TableMeaning

BATCH_COLUMNS = 80  # columns per call
QUOTED = "the draft named a value from the data: write the meaning yourself"
_LIMITS = {"description": 500, "meaning": 500, "unit": 80, "null_means": 200, "flag": 300}
_KINDS = ("records", "log", "state", "model_output")


@dataclass(frozen=True)
class Described:
    draft: Dictionary  # every entry inferred
    missing: tuple[str, ...]  # usable names the model left out
    dropped: tuple[str, ...]  # what it named that it wasn't shown
    quoted: tuple[str, ...]  # entries whose text named a sampled value


class SchemaDescriber:
    def __init__(self, model: Model, prompt: Prompt) -> None:
        self._model, self._prompt = model, prompt

    def describe(
        self,
        connection: str,
        dialect: str,
        schema: DatabaseSchema,
        usable: Mapping[str, Sequence[str]],
        samples: DatabaseSamples | None = None,
        confirmed: Dictionary | None = None,
    ) -> Described:
        """A draft of every usable table and column. `usable` is the policy's (keys as the
        checker reads them: lower case on SQLite)."""
        fold = dialect == "sqlite"

        def key(name: str) -> str:
            return name.lower() if fold else name

        shown: list[tuple[Table, list[str]]] = []
        for table in schema.tables:
            columns = set(usable.get(key(table_name(table)), ()))
            kept = [c.name for c in table.columns if c.name in columns]
            if kept:
                shown.append((table, kept))
        by_column: dict[str, ColumnSample] = {}
        for sample in samples.columns if samples else ():
            by_column[key(f"{sample.table}.{sample.column}")] = sample
        values = _values(by_column.values())
        tables: list[TableMeaning] = []
        missing: list[str] = []
        dropped: list[str] = []
        quoted: list[str] = []
        for batch in _batches(shown):
            out = self._model.complete(
                ModelTask(
                    name="connect.describe",
                    system=self._prompt.system,
                    request=self._prompt.fill(connection=connection, dialect=dialect),
                    data=(
                        Untrusted("structure", _structure(batch)),
                        Untrusted("samples", _samples(batch, by_column, key)),
                        Untrusted("confirmed", _confirmed(batch, confirmed, key)),
                    ),
                    schema=_SCHEMA,
                )
            ).output
            got, lost, odd, named = _hold(out, batch, values, key)
            tables += got
            missing += lost
            dropped += odd
            quoted += named
        draft = Dictionary(connection=connection, version=0, tables=tables)
        return Described(draft, tuple(missing), tuple(dropped), tuple(quoted))


def _batches(shown: list[tuple[Table, list[str]]]) -> list[list[tuple[Table, list[str]]]]:
    batches: list[list[tuple[Table, list[str]]]] = [[]]
    size = 0
    for table, columns in shown:
        if batches[-1] and size + len(columns) > BATCH_COLUMNS:
            batches.append([])
            size = 0
        batches[-1].append((table, columns))
        size += len(columns)
    return [b for b in batches if b]


def _structure(batch: list[tuple[Table, list[str]]]) -> str:
    out = []
    for table, columns in batch:
        kept = set(columns)
        out.append({
            "table": table_name(table),
            "kind": table.kind,
            "rows": table.rows,
            "comment": table.comment,
            "columns": [{"name": c.name, "type": c.type, "may_be_empty": c.nullable,
                         "key": c.primary_key, "computed": bool(c.generated),
                         "comment": c.comment}
                        for c in table.columns if c.name in kept],
            "foreign_keys": [{"columns": fk.columns, "points_at": f"{fk.schema_}.{fk.table}"
                              if fk.schema_ else fk.table, "references": fk.references}
                             for fk in table.foreign_keys if set(fk.columns) <= kept],
        })  # fmt: skip
    return json.dumps(out, indent=1)


def _samples(
    batch: list[tuple[Table, list[str]]], by_column: Mapping[str, ColumnSample], key: Any
) -> str:
    out = {}
    for table, columns in batch:
        for column in columns:
            name = f"{table_name(table)}.{column}"
            found = by_column.get(key(name))
            if found is None or found.failed:
                continue
            out[name] = {"values": found.values, "more": bool(found.more),
                         **({"lowest": found.min, "highest": found.max}
                            if found.min is not None else {})}  # fmt: skip
    return json.dumps(out, indent=1) if out else "(no samples)"


def _confirmed(batch: list[tuple[Table, list[str]]], confirmed: Dictionary | None, key: Any) -> str:
    if confirmed is None:
        return "(none)"
    names = {key(table_name(t)) for t, _ in batch}
    out = {}
    for table in confirmed.tables:
        if key(table.name) not in names:
            continue
        if table.state == "confirmed":
            out[table.name] = {"description": table.description, "kind": table.kind}
        for column in table.columns:
            if column.state == "confirmed":
                out[f"{table.name}.{column.name}"] = {"meaning": column.meaning,
                                                      "unit": column.unit}  # fmt: skip
    return json.dumps(out, indent=1) if out else "(none)"


def _values(samples: Any) -> list[str]:
    """Sampled values worth guarding: text that could only have come from the data, such as a
    name, a place, a date or an id. A plain lowercase word ("active", "judge") is also ordinary
    English, and "still active" is a fine meaning; a short number ("3") appears in plain ones."""
    found = set()
    for sample in samples:
        for value in (*sample.values, sample.min, sample.max):
            text = (value or "").strip().rstrip("…").strip()
            ordinary = re.fullmatch(r"[a-z]+", text) is not None and len(text) < 12
            short_number = re.fullmatch(r"[\d.,:\- ]+", text) is not None and len(text) < 8
            if len(text) >= 5 and not ordinary and not short_number:
                found.add(text.casefold())
    return sorted(found)


def _clean(value: Any, field: str) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    return text[: _LIMITS[field]] or None


def _hold(
    out: Mapping[str, Any],
    batch: list[tuple[Table, list[str]]],
    values: list[str],
    key: Any,
) -> tuple[list[TableMeaning], list[str], list[str], list[str]]:
    """What came back, held to what was shown: names checked, fields cleaned, values guarded."""
    shown = {key(table_name(t)): (table_name(t), cols) for t, cols in batch}
    tables: dict[str, TableMeaning] = {}
    dropped: list[str] = []
    quoted: list[str] = []
    for raw in out.get("tables", []):
        found = shown.get(key(str(raw.get("name", ""))))
        if found is None:
            dropped.append(str(raw.get("name", "")))
            continue
        name, columns = found
        if key(name) in tables:
            continue  # the first one said wins
        kind = raw.get("kind") if raw.get("kind") in _KINDS else None
        table = TableMeaning(name=name, state="inferred", kind=kind,
                             description=_clean(raw.get("description"), "description"),
                             flag=_clean(raw.get("flag"), "flag"), columns=[])  # fmt: skip
        if _names_a_value(table, ("description", "flag"), values):
            table.description, table.flag = None, QUOTED
            quoted.append(name)
        by_name = {key(c): c for c in columns}
        for raw_column in raw.get("columns", []):
            column_name = by_name.get(key(str(raw_column.get("name", ""))))
            if column_name is None:
                dropped.append(f"{name}.{raw_column.get('name', '')}")
                continue
            if any(c.name == column_name for c in table.columns):
                continue
            column = ColumnMeaning(
                name=column_name,
                state="inferred",
                meaning=_clean(raw_column.get("meaning"), "meaning"),
                unit=_clean(raw_column.get("unit"), "unit"),
                null_means=_clean(raw_column.get("null_means"), "null_means"),
                flag=_clean(raw_column.get("flag"), "flag"),
            )
            if _names_a_value(column, ("meaning", "unit", "null_means", "flag"), values):
                column.meaning = column.unit = column.null_means = None
                column.flag = QUOTED
                quoted.append(f"{name}.{column_name}")
            table.columns.append(column)
        tables[key(name)] = table
    missing = []
    for table_key, (name, columns) in shown.items():
        held = tables.get(table_key)
        if held is None:
            missing.append(name)
            continue
        have = {key(c.name) for c in held.columns}
        missing += [f"{name}.{c}" for c in columns if key(c) not in have]
    return list(tables.values()), missing, dropped, quoted


def _names_a_value(entry: Any, fields: tuple[str, ...], values: list[str]) -> bool:
    said = " ".join(getattr(entry, f) or "" for f in fields).casefold()
    return any(value in said for value in values)


def _text(limit: int) -> dict[str, Any]:
    # No maxLength: an answer one field too long would lose the whole batch. Code cuts each
    # field to the contract's length (`limit`, the same as _LIMITS) instead.
    del limit
    return {"type": ["string", "null"]}


_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["tables"],
    "properties": {
        "tables": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "description", "kind", "flag", "columns"],
                "properties": {
                    "name": {"type": "string"},
                    "description": _text(500),
                    "kind": {"enum": [*_KINDS, None]},
                    "flag": _text(300),
                    "columns": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["name", "meaning", "unit", "null_means", "flag"],
                            "properties": {
                                "name": {"type": "string"},
                                "meaning": _text(500),
                                "unit": _text(80),
                                "null_means": _text(200),
                                "flag": _text(300),
                            },
                        },
                    },
                },
            },
        },
    },
}
