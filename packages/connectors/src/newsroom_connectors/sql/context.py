"""What the model is shown to write one claim's SQL (docs/memory.md Part 4; ADR 0071), the way
Vanna does it: per question, never the whole schema. At most a few tables, picked by the words
the claim shares with their names, their columns' names and their meanings; for each, its
usable columns with their types, meanings (marked confirmed or not), keys, and a few sampled
values to match on. Only what the owner's policy and the beat's choice leave usable is ever
shown: the caller passes that (`usable`), and nothing else is read.

Plain code, no model, works offline: the tables are linked by keywords alone.
"""

import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from newsroom_connectors.dictionary import column_of, table_of
from newsroom_connectors.sql.introspect import table_name
from newsroom_schema.database_samples import DatabaseSamples
from newsroom_schema.database_schema import DatabaseSchema, ForeignKey
from newsroom_schema.dictionary import Dictionary, Example

MAX_TABLES = 5
MAX_EXAMPLES = 3
_WORD = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    {
        "the",
        "a",
        "an",
        "of",
        "in",
        "on",
        "at",
        "to",
        "for",
        "and",
        "or",
        "by",
        "with",
        "from",
        "is",
        "was",
        "were",
        "are",
        "be",
        "been",
        "has",
        "have",
        "had",
        "it",
        "its",
        "this",
        "that",
        "as",
        "than",
        "more",
        "most",
    }
)


@dataclass(frozen=True)
class Context:
    text: str  # the JSON the model is shown, as untrusted data
    tables: tuple[str, ...]  # the tables picked, most relevant first
    score: int  # how many of the claim's words the picked tables share: 0 means none


def _words(text: str) -> set[str]:
    found = set()
    for word in _WORD.findall(text.lower().replace("_", " ")):
        if word in _STOP or len(word) < 2:
            continue
        found.add(word)
        if word.endswith("s") and len(word) > 3:
            found.add(word[:-1])  # votes / vote
    return found


def schema_context(
    claim: str,
    schema: DatabaseSchema,
    usable: Mapping[str, Sequence[str]],
    dialect: str,
    dictionary: Dictionary | None = None,
    samples: DatabaseSamples | None = None,
    limit: int = MAX_TABLES,
) -> Context:
    """The few usable tables most related to `claim`, written out for the model."""
    fold = dialect == "sqlite"

    def key(name: str) -> str:
        return name.lower() if fold else name

    said = _words(claim)
    sampled = {key(f"{s.table}.{s.column}"): s for s in (samples.columns if samples else [])}
    scored = []
    for table in schema.tables:
        name = table_name(table)
        columns = [c for c in table.columns if c.name in set(usable.get(key(name), ()))]
        if not columns:
            continue
        meaning = table_of(dictionary, name, fold) if dictionary else None
        about = " ".join([name, meaning.description or "" if meaning else ""])
        words = _words(about)
        for column in columns:
            entry = column_of(dictionary, name, column.name, fold) if dictionary else None
            words |= _words(f"{column.name} {entry.meaning or '' if entry else ''}")
            sample = sampled.get(key(f"{name}.{column.name}"))
            words |= _words(" ".join(sample.values)) if sample else set()
        scored.append((len(said & words), name, table, columns, meaning))
    scored.sort(key=lambda t: (-t[0], t[1]))
    picked = [s for s in scored if s[0] > 0][:limit]
    out = []
    for _, name, table, columns, meaning in picked:
        described = []
        for column in columns:
            entry = column_of(dictionary, name, column.name, fold) if dictionary else None
            sample = sampled.get(key(f"{name}.{column.name}"))
            described.append({
                "name": column.name,
                "type": column.type,
                "key": column.primary_key,
                "meaning": entry.meaning if entry else None,
                "unit": entry.unit if entry else None,
                "when_empty": entry.null_means if entry else None,
                "confirmed": bool(entry and entry.state == "confirmed"),
                "sample": (sample.values if sample and not sample.failed else []),
            })  # fmt: skip
        kept = {c.name for c in columns}
        out.append({
            "table": name,
            "what_a_row_is": meaning.description if meaning else None,
            "kind": meaning.kind if meaning else None,
            "columns": described,
            "joins": [{"columns": fk.columns, "to": _target(fk), "references": fk.references}
                      for fk in table.foreign_keys if _shown(fk, kept, usable, key)],
        })  # fmt: skip
    score = picked[0][0] if picked else 0
    return Context(json.dumps(out, indent=1), tuple(p[1] for p in picked), score)


def _target(fk: ForeignKey) -> str:
    return f"{fk.schema_}.{fk.table}" if fk.schema_ else fk.table


def _shown(
    fk: ForeignKey, kept: set[str], usable: Mapping[str, Sequence[str]], key: Callable[[str], str]
) -> bool:
    """A key only between what's usable here and there: never naming a hidden table or column."""
    there = {key(c) for c in usable.get(key(_target(fk)), ())}
    return set(fk.columns) <= kept and bool(there) and {key(r) for r in fk.references} <= there


def examples_for(
    claim: str,
    examples: Sequence[Example],
    usable: Mapping[str, Sequence[str]],
    dialect: str,
    limit: int = MAX_EXAMPLES,
) -> str:
    """The owner's examples most like `claim` (Vanna's third kind of context), as JSON for the
    model: by the words they share with it, at most `limit`, and only an example whose every
    table and column this beat may read and that nothing has flagged, so an example never
    shows the model what the beat wasn't given."""
    fold = dialect == "sqlite"

    def key(name: str) -> str:
        return name.lower() if fold else name

    readable = {key(t): {key(c) for c in cols} for t, cols in usable.items()}

    def allowed(example: Example) -> bool:
        if example.flag or any(key(t) not in readable for t in example.tables):
            return False
        for read in example.reads:
            # As the checker names them: a column name holding a dot can't be told apart (the
            # checker's own keys share the limit)
            table, _, column = read.rpartition(".")
            if key(column) not in readable.get(key(table), set()):
                return False
        return True

    said = _words(claim)
    scored = [(len(said & _words(e.claim)), n, e) for n, e in enumerate(examples) if allowed(e)]
    picked = sorted((s for s in scored if s[0] > 0), key=lambda s: (-s[0], s[1]))[:limit]
    return json.dumps([{"claim": e.claim, "sql": e.sql} for _, _, e in picked], indent=1)
