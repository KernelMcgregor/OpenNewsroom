"""Showing the work (docs/memory.md, Showing the work; ADR 0071): what a story asked of the
beat's databases, read from its events and the query log, for the desk and `queue show`.

Each step is one claim checked, one outline need asked, or the verifier's own reading of an
answer a claim cites: what it was, what came of it (the label), the SQL that ran and every try
that failed, and, when an answer held rows, the newest rows logged for it, each value labelled
by the column it comes from, with which rows the answer covers. A verdict shows the span the
claim judge quoted and the rows it covers, marked only on the rows it read. Plain reads of what
was kept: showing the work never queries the owner's database. The rows are the owner's own
data, for the owner's desk; a story file never holds them.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from newsroom_connectors.dictionary import column_of
from newsroom_connectors.sql.checker import Dialect, answer_labels, answer_scope
from newsroom_core.connections import ConnectionProblem, Connections
from newsroom_core.home import Home
from newsroom_core.queries import connection_keys
from newsroom_memory.events import Event
from newsroom_memory.queries import QueryLog

MAX_SHOWN = 20  # rows shown per answer; the rest are counted

Kind = Literal["checked", "researched", "verified"]
Label = Literal["supported", "contradicted", "not_enough_info", "not_checked", "found", "open",
                "unasked"]  # fmt: skip
_CHECKED: frozenset[str] = frozenset({"supported", "contradicted", "not_enough_info"})
_JUDGED: dict[str, Label] = {"supports": "supported", "contradicts": "contradicted"}


@dataclass(frozen=True)
class Meaning:
    """A column an answer read, and what it means as the dictionary holds it now."""

    column: str  # table.column
    meaning: str  # "" when there's none
    state: Literal["confirmed", "inferred", "none"]


@dataclass(frozen=True)
class Shown:
    """An answer as last logged."""

    id: str  # q_<16 hex>
    connection: str
    sql: str
    first_ran: datetime
    last_ran: datetime
    runs: int  # logged runs: one more each time its rows changed
    columns: tuple[str, ...]  # each labelled by where it comes from
    rows: tuple[tuple[str, ...], ...]  # at most MAX_SHOWN
    more: int  # rows not shown
    truncated: bool  # the runner cut it at its row limit
    scope: str  # which rows it covers ("" for all)
    # The rows shown are the ones the story was last checked against (its stored rows hash),
    # when a logged run holds them; otherwise the newest logged
    as_checked: bool = False
    changed_since: bool = False  # a later run logged different rows
    rows_hash: str = ""  # of the rows shown
    meanings: tuple[Meaning, ...] = ()  # of each column it read, in order


@dataclass(frozen=True)
class Step:
    kind: Kind
    text: str  # the claim checked, or the need asked
    label: Label
    at: datetime
    sql: str | None = None  # what ran (or was last tried)
    tries: tuple[str, ...] = ()  # each failed try's error
    why: str = ""  # why a claim wasn't checked
    answer: Shown | None = None
    span: str = ""  # what the claim judge's verdict quotes from the answer
    rests_on: tuple[int, ...] = ()  # the answer's rows that span covers, counted from 1
    read_rows: bool = False  # the rows shown are the ones this step read


def data_work(
    home: Home, history: Iterable[Event], checked: Mapping[str, str] | None = None
) -> list[Step]:
    """A story's database steps, in the order they happened. `checked`: each answer the story
    keeps, with the rows hash it was last checked against, so those rows are the ones shown;
    a step that kept the rows hash it read shows those rows instead."""
    hashes = checked or {}
    log, connections = QueryLog(home.engine), Connections(home)
    shown: dict[tuple[str, str | None], Shown | None] = {}
    steps = []

    def answer(ref: Any, read: Any = None) -> Shown | None:
        """The answer's rows: those `read` (a rows hash) when given, else the story's."""
        if not isinstance(ref, str):
            return None
        pin = read if isinstance(read, str) and read else hashes.get(ref)
        if (ref, pin) not in shown:
            shown[ref, pin] = _shown(log, connections, ref, pin)
        return shown[ref, pin]

    def judged(note: Mapping[str, Any], ref: Any) -> dict[str, Any]:
        """The span a verdict rests on, and its rows when the rows shown are those it read."""
        got = answer(ref, note.get("rows_hash"))
        read = note.get("rows_hash")
        same = got is not None and isinstance(read, str) and bool(read) and got.rows_hash == read
        return {"answer": got, "span": str(note.get("span") or ""), "read_rows": same,
                "rests_on": _rows(note.get("rests_on")) if same else ()}  # fmt: skip

    for event in history:  # an odd row is left out, never the page (as the research panel)
        note = event.note if isinstance(event.note, dict) else {}
        if event.status == "checked_against_data":
            label = note.get("label")
            if label in _CHECKED:
                steps.append(Step("checked", str(note.get("claim", "")), label, event.at,
                                  _sql(note.get("sql")), _texts(note.get("tries")),
                                  **judged(note, note.get("answer"))))  # fmt: skip
        elif event.status == "not_checked_against_data":
            steps.append(Step("checked", str(note.get("claim", "")), "not_checked", event.at,
                              why=str(note.get("reason", ""))))  # fmt: skip
        elif event.status == "judged_against_data":
            for read in _list(note.get("claims")):
                if (isinstance(read, dict) and read.get("label") in _JUDGED
                        and isinstance(read.get("answer"), str)):  # fmt: skip
                    steps.append(Step("verified", str(read.get("claim", "")),
                                      _JUDGED[read["label"]], event.at,
                                      **judged(read, read["answer"])))  # fmt: skip
        elif event.status == "research_gaps":
            for found in _list(note.get("found")):
                if isinstance(found, dict):
                    steps.append(Step("researched", str(found.get("need", "")), "found",
                                      event.at, _sql(found.get("sql")),
                                      _texts(found.get("tries")),
                                      answer=answer(found.get("answer"))))  # fmt: skip
            steps += [Step("researched", str(n), "open", event.at)
                      for n in _list(note.get("open"))]  # fmt: skip
            steps += [Step("researched", str(n), "unasked", event.at)
                      for n in _list(note.get("unasked"))]  # fmt: skip
    return steps


def _shown(log: QueryLog, connections: Connections, ref: str, checked: str | None) -> Shown | None:
    runs = log.runs(ref)
    if not runs:
        return None
    first, newest = runs[0], runs[-1]
    pinned = [r for r in runs if checked and r.rows_hash == checked]
    last = pinned[-1] if pinned else newest
    rows = tuple(tuple("" if v is None else str(v) for v in row) for row in last.rows)
    columns, scope = last.columns, ""
    try:  # labelled as the judge read it; a connection removed since keeps its own names
        dialect: Dialect = connections.get(last.connection).kind
        keys = connection_keys(connections, last.connection)
        columns = answer_labels(last.sql, dialect, keys) or columns
        scope = answer_scope(last.sql, dialect, keys)
    except (ConnectionProblem, ValueError, KeyError):
        pass
    more = max(0, len(rows) - MAX_SHOWN)
    return Shown(ref, last.connection, last.sql, first.ran, last.ran, len(runs), columns,
                 rows[:MAX_SHOWN], more, last.truncated, scope, as_checked=bool(pinned),
                 changed_since=newest.rows_hash != last.rows_hash,
                 rows_hash=last.rows_hash,
                 meanings=_meanings(connections, last.connection, last.reads))  # fmt: skip


def _meanings(
    connections: Connections, connection: str, reads: Iterable[str]
) -> tuple[Meaning, ...]:
    """Each column read, with its meaning as the dictionary holds it now; a connection removed
    since has none to show (nothing to ask the owner to fill in)."""
    try:
        dictionary = connections.dictionary(connection)
        fold = connections.get(connection).kind == "sqlite"
    except ConnectionProblem:
        return ()
    found = []
    for read in dict.fromkeys(reads):
        table, _, column = read.rpartition(".")
        if not table or not column:
            continue  # not a column of a table: nothing a meaning could be about
        entry = column_of(dictionary, table, column, fold)
        if entry is None or not entry.meaning:
            found.append(Meaning(read, "", "none"))
        else:
            found.append(Meaning(read, entry.meaning, entry.state))
    return tuple(found)


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _rows(value: Any) -> tuple[int, ...]:
    return tuple(v for v in value if type(v) is int and v > 0) if isinstance(value, list) else ()


def _sql(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _texts(value: Any) -> tuple[str, ...]:
    return tuple(str(v) for v in value) if isinstance(value, list) else ()
