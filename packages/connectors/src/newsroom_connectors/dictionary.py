"""A connection's data dictionary (docs/memory.md Part 3, ADR 0070): what each table and column
means, inferred (drafted) or confirmed (the owner's). Only confirmed meanings back a published
verdict; a claim resting on an inferred one goes to a person.

The rules, as pure functions on `Dictionary` (dictionary.schema.json):
- The owner's edit is confirmed, and clears any flag and suggestion.
- A draft (the model's, step 4's describe) fills and replaces inferred meanings; a confirmed one
  is never overwritten, a different draft of it is kept beside it as a suggestion to accept.
- A schema change drops the meanings of changed columns back to inferred, and forgets those of
  columns and tables that are gone: a rename is a removal and an addition (ADR 0069).

Names are matched as the database matches them: without case on SQLite (`fold`).
"""

from collections.abc import Iterable
from typing import Any

from newsroom_connectors.sql.introspect import SchemaChanges
from newsroom_schema.dictionary import ColumnMeaning, Dictionary, Suggested, TableMeaning

COLUMN_FIELDS = ("meaning", "unit", "null_means")
TABLE_FIELDS = ("description", "kind")


class DictionaryError(ValueError):
    pass


def empty(connection: str) -> Dictionary:
    return Dictionary(connection=connection, version=0, tables=[])


def _same(a: str, b: str, fold: bool) -> bool:
    return a.lower() == b.lower() if fold else a == b


def table_of(dictionary: Dictionary, table: str, fold: bool = False) -> TableMeaning | None:
    return next((t for t in dictionary.tables if _same(t.name, table, fold)), None)


def column_of(
    dictionary: Dictionary, table: str, column: str, fold: bool = False
) -> ColumnMeaning | None:
    found = table_of(dictionary, table, fold)
    if found is None:
        return None
    return next((c for c in found.columns if _same(c.name, column, fold)), None)


def _entry(
    dictionary: Dictionary, table: str, column: str | None, fold: bool
) -> TableMeaning | ColumnMeaning:
    """The table's or column's entry, made (empty, inferred) if it has none yet."""
    found = table_of(dictionary, table, fold)
    if found is None:
        found = TableMeaning(name=table, state="inferred", columns=[])
        dictionary.tables.append(found)
    if column is None:
        return found
    entry = next((c for c in found.columns if _same(c.name, column, fold)), None)
    if entry is None:
        entry = ColumnMeaning(name=column, state="inferred")
        found.columns.append(entry)
    return entry


def _fields(column: str | None) -> tuple[str, ...]:
    return COLUMN_FIELDS if column is not None else TABLE_FIELDS


def _primary(column: str | None) -> tuple[str, ...]:
    """What makes an entry say something: a column's meaning; a table's description or kind."""
    return ("meaning",) if column is not None else ("description", "kind")


def said(entry: TableMeaning | ColumnMeaning) -> bool:
    """Whether an entry says anything worth confirming."""
    fields = _primary(entry.name if isinstance(entry, ColumnMeaning) else None)
    return any(getattr(entry, f) for f in fields)


def edit(
    dictionary: Dictionary,
    table: str,
    column: str | None = None,
    fold: bool = False,
    **values: Any,
) -> Dictionary:
    """The owner's own words for a table or a column: confirmed, flag and suggestion cleared.
    A field not given keeps its text. Editing a drafted entry must restate (or clear) every
    drafted field: changing only a unit would otherwise confirm a drafted meaning, or what an
    empty value means, that no one read. The result must say something: nothing is confirmed
    empty."""
    allowed = _fields(column)
    unknown = sorted(set(values) - set(allowed))
    where = f"{table}.{column}" if column else table
    if unknown:
        raise DictionaryError([f"a {'column' if column else 'table'} has no {f}" for f in unknown])
    changed = dictionary.model_copy(deep=True)
    entry = _entry(changed, table, column, fold)
    if entry.state == "inferred":
        unread = [f for f in allowed if getattr(entry, f) and f not in values]
        if unread:
            verb = "is" if len(unread) == 1 else "are"
            raise DictionaryError([f"{where}'s {' and '.join(unread)} {verb} still a draft: "
                                   "confirm it, or write (or clear) it too"])  # fmt: skip
    for name, value in values.items():
        setattr(entry, name, (value.strip() or None) if isinstance(value, str) else value)
    if not said(entry):
        raise DictionaryError([f"{where} would say nothing: write what it means"])
    entry.state, entry.flag, entry.suggested = "confirmed", None, None
    return changed


def confirm(
    dictionary: Dictionary, table: str, column: str | None = None, fold: bool = False
) -> Dictionary:
    """The owner agrees with what's there. Nothing to agree with is refused: an empty meaning
    confirmed would read as reviewed."""
    changed = dictionary.model_copy(deep=True)
    entry = _entry(changed, table, column, fold)
    if not said(entry):
        where = f"{table}.{column}" if column else table
        raise DictionaryError([f"{where} has no meaning yet to confirm: write one"])
    entry.state, entry.flag = "confirmed", None
    return changed


def accept(
    dictionary: Dictionary, table: str, column: str | None = None, fold: bool = False
) -> Dictionary:
    """Take the suggested redraft of a confirmed meaning: the owner's choice, so confirmed."""
    changed = dictionary.model_copy(deep=True)
    entry = _entry(changed, table, column, fold)
    if entry.suggested is None:
        raise DictionaryError(["there's no suggested change to accept"])
    for name in _fields(column):
        setattr(entry, name, getattr(entry.suggested, name))
    entry.state, entry.flag, entry.suggested = "confirmed", None, None
    return changed


def dismiss(
    dictionary: Dictionary, table: str, column: str | None = None, fold: bool = False
) -> Dictionary:
    """Keep the confirmed meaning as it is, and forget the suggested change."""
    changed = dictionary.model_copy(deep=True)
    entry = _entry(changed, table, column, fold)
    if entry.suggested is None:
        raise DictionaryError(["there's no suggested change to dismiss"])
    entry.suggested = None
    return changed


def merge_draft(dictionary: Dictionary, draft: Dictionary, fold: bool = False) -> Dictionary:
    """A draft's meanings, inferred. An inferred one is replaced, flag and all; a confirmed one,
    or one a schema change set back from confirmed, is kept, and a different draft of it
    becomes its suggestion: never overwritten."""
    changed = dictionary.model_copy(deep=True)
    for drafted in draft.tables:
        table = _entry(changed, drafted.name, None, fold)
        assert isinstance(table, TableMeaning)
        _merge(table, drafted, TABLE_FIELDS)
        for drafted_column in drafted.columns:
            column = _entry(changed, table.name, drafted_column.name, fold)
            _merge(column, drafted_column, COLUMN_FIELDS)
    return changed


def _merge(
    entry: TableMeaning | ColumnMeaning,
    drafted: TableMeaning | ColumnMeaning,
    fields: tuple[str, ...],
) -> None:
    new = {f: getattr(drafted, f) for f in fields}
    # The owner's words, set back by a schema change, are theirs still: a redraft waits beside
    # them as a suggestion (the before and after, ADR 0072), never in their place
    if entry.state == "confirmed" or (entry.flag or "").startswith(DROPPED_BACK):
        # Only what the draft says counts: a field it left empty keeps the owner's value, so
        # accepting the suggestion never wipes it.
        proposed = {f: new[f] if new[f] is not None else getattr(entry, f) for f in fields}
        differs = any(proposed[f] != getattr(entry, f) for f in fields)
        entry.suggested = Suggested(**proposed) if differs else None
        return
    for name, value in new.items():
        setattr(entry, name, value)
    entry.flag = drafted.flag
    entry.state, entry.suggested = "inferred", None


def after_change(dictionary: Dictionary, changes: SchemaChanges, fold: bool = False) -> Dictionary:
    """A schema change: meanings of retyped or changed columns, and of changed tables, drop back
    to inferred (kept as a starting point, shown dotted); those of what's gone are forgotten."""
    changed = dictionary.model_copy(deep=True)

    def key(name: str) -> str:
        return name.lower() if fold else name

    gone_tables = {key(t) for t in changes.removed_tables}
    gone_columns = {key(c) for c in changes.removed_columns}
    redo_tables = {key(t) for t in changes.changed_tables}
    redo_columns = {key(c) for c in (*changes.retyped_columns, *changes.changed_columns)}
    changed.tables = [t for t in changed.tables if key(t.name) not in gone_tables]
    for table in changed.tables:
        if key(table.name) in redo_tables:
            _drop_back(table)
        table.columns = [c for c in table.columns
                         if key(f"{table.name}.{c.name}") not in gone_columns]  # fmt: skip
        for column in table.columns:
            if key(f"{table.name}.{column.name}") in redo_columns:
                _drop_back(column)
    return changed


def flag_examples(dictionary: Dictionary, changes: SchemaChanges, fold: bool = False) -> Dictionary:
    """A schema change: an example that reads a table or column now gone is flagged (ADR
    0072), so it's never given to write-sql; it stays for the owner to fix or remove. An
    example flagged already keeps its first reason."""
    if not dictionary.examples:
        return dictionary
    changed = dictionary.model_copy(deep=True)

    def key(name: str) -> str:
        return name.lower() if fold else name

    gone_tables = {key(t) for t in changes.removed_tables}
    gone_columns = {key(c) for c in changes.removed_columns}
    for example in changed.examples or []:
        if example.flag:
            continue
        gone = [t for t in example.tables if key(t) in gone_tables]
        gone += [r for r in example.reads if key(r) in gone_columns
                 or key(r.rpartition(".")[0]) in gone_tables]  # fmt: skip
        if gone:
            example.flag = f"it reads {', '.join(sorted(set(gone)))}, which was removed"
    return changed


DROPPED_BACK = "the schema changed: check this still holds"


def _drop_back(entry: TableMeaning | ColumnMeaning) -> None:
    if entry.state == "confirmed":
        entry.state = "inferred"
        # First in the flag, whatever was there: it's what keeps the owner's words (ADR 0072)
        entry.flag = f"{DROPPED_BACK}; {entry.flag}"[:300] if entry.flag else DROPPED_BACK


def to_review(dictionary: Dictionary) -> list[str]:
    """What waits for the owner, flagged first: every entry with a flag, then a suggestion,
    then a meaning still inferred."""
    flagged, suggested, inferred = [], [], []
    for name, entry in _entries(dictionary):
        if entry.flag:
            flagged.append(name)
        elif entry.suggested is not None:
            suggested.append(name)
        elif entry.state == "inferred" and said(entry):  # by its kind, never its name's dots
            inferred.append(name)
    return [*flagged, *suggested, *inferred]


def _entries(dictionary: Dictionary) -> Iterable[tuple[str, TableMeaning | ColumnMeaning]]:
    for table in dictionary.tables:
        yield table.name, table
        for column in table.columns:
            yield f"{table.name}.{column.name}", column
