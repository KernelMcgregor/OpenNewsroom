"""A beat's questions to its databases, as answers a story may cite (docs/memory.md Part 4;
ADR 0071). Each answer is a `q_` id, a hash of the connection, the SQL as checked and its
parameters, so the same question is the same id.

`ask` runs a question through the beat's own runner: only a connection attached to the beat,
only what the owner's usage policy and the beat's choice leave readable, read-only. Every run is
logged with its rows (the query log, never a story file). `recheck` runs a story's answer again
before it's checked, and says what the verifier needs: what it holds now, whether that changed,
whether it can still be read at all, and why a person must confirm a claim resting on it (a
column whose meaning isn't confirmed, a table of a model's output, a structure that changed).
"""

import hashlib
import json
import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from newsroom_agents.budget import BudgetReached
from newsroom_agents.claim_judge import ClaimJudge
from newsroom_agents.db_check import DatabaseChecker, DbCheck, Found, routes
from newsroom_agents.models import Model
from newsroom_agents.prompts import load_prompt
from newsroom_agents.verifier import Answer
from newsroom_connectors.dictionary import column_of, table_of
from newsroom_connectors.sql.checker import (
    CheckedQuery,
    Key,
    UnsafeQuery,
    answer_labels,
    answer_scope,
    check_query,
    made_up,
)
from newsroom_connectors.sql.context import examples_for, schema_context
from newsroom_connectors.sql.introspect import fingerprint
from newsroom_connectors.sql.runners import QueryFailed, QueryResult
from newsroom_core.connections import ConnectionProblem, Connections
from newsroom_core.home import Home
from newsroom_core.settings import redact
from newsroom_memory.queries import QueryLog, QueryRun
from newsroom_schema.story import QueryAnswer

if TYPE_CHECKING:
    from newsroom_core.pipeline import Pipeline

Params = Sequence[str | int | float | bool | None]

_log = logging.getLogger(__name__)


def query_id(connection: str, sql: str, params: Params = ()) -> str:
    """`q_` and 16 hex characters of a hash of the question: the same question, the same id."""
    said = json.dumps([connection, sql, list(params)], separators=(",", ":"), default=str)
    return "q_" + hashlib.sha256(said.encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Asked:
    answer: QueryAnswer  # what a story keeps: never the rows
    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]  # as text, for the writer's brief
    truncated: bool
    scope: str = ""  # which rows it covers, for the judge


class BeatQueries:
    def __init__(self, home: Home, beat: str) -> None:
        self._connections = Connections(home)
        self._log = QueryLog(home.engine)
        self._beat = beat
        # The structure read at the gate, once per connection for each `now` (a sweep's
        # revisions share one), and what open changes touched, as of that read
        self._read: dict[str, datetime] = {}
        self._touched: dict[str, frozenset[str]] = {}

    def ask(self, connection: str, sql: str, now: datetime, params: Params = ()) -> Asked:
        """Run one question for the beat. UnsafeQuery, QueryFailed or ConnectionProblem when it
        can't be asked: the checker refused it, the database failed, or the beat can't use the
        connection."""
        checked = self._checked(connection, sql)
        if problems := made_up(checked.sql, checked.dialect, self._keys(connection)):
            raise UnsafeQuery(problems)  # never asked: its answer could be made up
        checked, result, structure = self._run(connection, sql, params)
        qid = query_id(connection, checked.sql, params)
        rows = _text_rows(result.rows)
        self._keep(qid, connection, checked, params, now, result, structure, rows)
        answer = QueryAnswer(id=qid, connection=connection, sql=checked.sql, params=list(params),
                             rows_hash=result.rows_hash, structure=structure, ran=now,
                             reads=list(checked.reads))  # fmt: skip
        labels = answer_labels(checked.sql, checked.dialect, self._keys(connection))
        scope = answer_scope(checked.sql, checked.dialect, self._keys(connection))
        return Asked(answer, labels, rows, result.truncated, scope)

    def recheck(self, answers: Iterable[QueryAnswer], now: datetime) -> dict[str, Answer]:
        """Each answer read again now, for the verifier (ADR 0071), after its connection's
        structure is read again and kept (ADR 0072), as `connect check` does: a change since
        is found, kept for review and set back what it touched before any answer rests on it,
        on SQLite too, where nothing else would notice."""
        given = list(answers)
        unreadable: dict[str, str] = {}
        for connection in dict.fromkeys(a.connection for a in given):
            if self._read.get(connection) == now:
                continue  # read for this check already: a revision's re-read isn't a new check
            try:
                self._connections.read_schema(connection, now, keep=True)
                self._touched[connection] = self._connections.touched(connection)
                self._read[connection] = now  # only once both held: a failure is tried again
            except ConnectionProblem as exc:
                unreadable[connection] = f"its structure can't be read now: {exc.problems[0]}"
            except Exception as exc:  # whatever it was, a person looks: nothing passes unread
                unreadable[connection] = (f"its structure couldn't be read again "
                                          f"({type(exc).__name__})")  # fmt: skip
        return {a.id: (Answer(a.id, (), (), gone=unreadable[a.connection])
                       if a.connection in unreadable else self._recheck(a, now))
                for a in given}  # fmt: skip

    def _recheck(self, answer: QueryAnswer, now: datetime) -> Answer:
        params = tuple(answer.params)
        try:
            checked = self._checked(answer.connection, answer.sql)
            if query_id(answer.connection, checked.sql, params) != answer.id:
                # What the story lists isn't the question its id names: it was changed since.
                # Found before it runs, so an edited query never runs at all.
                return Answer(answer.id, (), (), gone="its query isn't the one its id names")
            keys = self._keys(answer.connection)
            if made_up(checked.sql, checked.dialect, keys):
                return Answer(answer.id, (), (), gone="its answer could say what the tables "
                              "don't hold")  # fmt: skip
            result = self._connections.beat_runner(self._beat, answer.connection).run(
                checked, params
            )
            schema = self._connections.schema(answer.connection)
            structure = fingerprint(schema) if schema is not None else ""
            rows = _text_rows(result.rows)
            self._keep(answer.id, answer.connection, checked, params, now, result, structure,
                       rows)  # fmt: skip
            review = self._doubts(answer.connection, checked, structure, answer.structure)
        except UnsafeQuery as exc:
            why = "; ".join(exc.problems)
            return Answer(answer.id, (), (), gone=f"the owner's choices no longer allow it: {why}")
        except (QueryFailed, ConnectionProblem) as exc:
            return Answer(answer.id, (), (), gone=str(exc).splitlines()[0])
        except Exception as exc:  # whatever it was, a person looks: nothing passes unread
            return Answer(answer.id, (), (),
                          gone=f"it couldn't be read again ({type(exc).__name__})")  # fmt: skip
        if result.truncated:
            review.append(f"it was cut at {len(rows)} rows: a claim about all of them can't "
                          "rest on it alone")  # fmt: skip
        labels = answer_labels(checked.sql, checked.dialect, keys)
        return Answer(answer.id, labels, rows, changed=result.rows_hash != answer.rows_hash,
                      review=tuple(review), rows_hash=result.rows_hash,
                      scope=answer_scope(checked.sql, checked.dialect, keys))  # fmt: skip

    def _keys(self, connection: str) -> list[Key]:
        return connection_keys(self._connections, connection)

    def _checked(self, connection: str, sql: str) -> CheckedQuery:
        """The query as the checker writes it for the beat, without running it."""
        settings = self._connections.get(connection)
        self._connections.beat_runner(self._beat, connection)  # attached to the beat, or raises
        access = next(a for a in self._connections.access(self._beat) if a.connection == connection)
        return check_query(sql, settings.kind, readable=access.usable)

    def _run(
        self, connection: str, sql: str, params: Params
    ) -> tuple[CheckedQuery, QueryResult, str]:
        checked = self._checked(connection, sql)
        runner = self._connections.beat_runner(self._beat, connection)
        result = runner.run(checked, params)
        schema = self._connections.schema(connection)
        return checked, result, fingerprint(schema) if schema is not None else ""

    def _doubts(
        self, connection: str, checked: CheckedQuery, structure: str, ran_on: str
    ) -> list[str]:
        """Why a claim resting on this answer needs a person: anything it reads whose meaning
        the owner hasn't confirmed, a table whose kind is a model's output (never a fact), and
        a structure changed since it first ran."""
        dictionary = self._connections.dictionary(connection)
        fold = self._connections.get(connection).kind == "sqlite"
        doubts = []
        if structure != ran_on:
            doubts.append("the database's structure changed since it first ran")
        for table in sorted(checked.tables):
            meaning = table_of(dictionary, table, fold)
            if meaning is not None and meaning.kind == "model_output":
                doubts.append(f"it reads {table}, a model's output: never a fact, only a "
                              "prediction from the newest run")  # fmt: skip
            elif meaning is None or meaning.state != "confirmed" or meaning.kind is None:
                doubts.append(f"what {table} holds isn't confirmed")
        for read in checked.reads:
            table, _, column = read.rpartition(".")
            entry = column_of(dictionary, table, column, fold)
            if entry is None or entry.state != "confirmed" or not entry.meaning:
                doubts.append(f"it reads {read}, whose meaning isn't confirmed")
        # Until the owner reviews a change, nothing it touched backs a claim alone (ADR 0072)
        if connection not in self._touched:
            self._touched[connection] = self._connections.touched(connection)
        touched = self._touched[connection]
        named = [*checked.tables, *checked.reads]
        hit = sorted({n for n in named if (n.lower() if fold else n) in touched})
        if hit:
            doubts.append(f"its structure changed under {', '.join(hit)}, and no one has "
                          "reviewed the change yet")  # fmt: skip
        return doubts

    def _keep(
        self,
        qid: str,
        connection: str,
        checked: CheckedQuery,
        params: Params,
        now: datetime,
        result: QueryResult,
        structure: str,
        rows: tuple[tuple[str, ...], ...],
    ) -> None:
        # A copy of the owner's rows only when they're new: a re-read that found the same rows
        # adds nothing, so checks and approvals don't grow the log
        if self._log.last_hash(qid) == result.rows_hash:
            return
        self._log.add(QueryRun(qid, self._beat, connection, checked.sql, tuple(params), now,
                               result.rows_hash, structure, result.columns, rows,
                               result.truncated, checked.reads))  # fmt: skip


def connection_keys(connections: Connections, connection: str) -> list[Key]:
    """The connection's declared foreign keys, the only joins an answer may make."""
    return connections.keys(connection)


def _text_rows(rows: Iterable[Sequence[Any]]) -> tuple[tuple[str, ...], ...]:
    return tuple(tuple("" if v is None else str(v) for v in row) for row in rows)


class BeatDatabase:
    """A beat's claims checked against the databases attached to it (ADR 0071): each claim
    against the one connection whose usable tables it's most about, through the beat's own
    runner. With none attached, there's nothing to check against."""

    def __init__(self, home: Home, beat: str, model: Model) -> None:
        self._connections = Connections(home)
        self._queries = BeatQueries(home, beat)
        self._beat = beat
        judge = ClaimJudge(model, load_prompt("judge-claims"))
        self._checker = DatabaseChecker(model, load_prompt("write-sql"), judge)

    def attached(self) -> bool:
        return any(a.usable for a in self._connections.access(self._beat))

    def check(self, claim: str, now: datetime) -> DbCheck | None:
        """The claim checked against its best connection; None when no usable table is about
        it (nothing to ask, so nothing asked): a claim with a number, a date or a name needs
        one shared word with the tables, any other (a status: "the budget passed") two."""
        best = self._best(claim)
        if best is None:
            return None
        connection, context, kind, examples = best
        return self._checker.check(claim, context.text, kind,
                                   lambda sql: self._queries.ask(connection, sql, now),
                                   examples)  # fmt: skip

    def find(self, question: str, now: datetime) -> Found | None:
        """What the beat's best connection holds on a question a story needs answered (docs/
        memory.md Part 2); routed like a claim. None when no usable table is about it."""
        best = self._best(question)
        if best is None:
            return None
        connection, context, kind, examples = best
        return self._checker.find(question, context.text, kind,
                                  lambda sql: self._queries.ask(connection, sql, now),
                                  examples)  # fmt: skip

    def _best(self, text: str) -> tuple[str, Any, str, str] | None:
        """The connection whose usable tables `text` is most about, with its schema context and
        the owner's examples most like it, when they share enough words: one for a number, a
        date or a name, two otherwise."""
        best = None
        for access in self._connections.access(self._beat):
            schema = self._connections.schema(access.connection)
            if schema is None or not access.usable:
                continue
            kind = self._connections.get(access.connection).kind
            kept = self._connections.samples(access.connection)
            dictionary = self._connections.dictionary(access.connection)
            context = schema_context(text, schema, access.usable, kind, dictionary,
                                     kept[1] if kept else None)  # fmt: skip
            if context.score and (best is None or context.score > best[1].score):
                examples = examples_for(text, dictionary.examples or [], access.usable, kind)
                best = (access.connection, context, kind, examples)
        if best is None or best[1].score < (1 if routes(text) else 2):
            return None
        return best


def check_structures(home: Home, beat: str, now: datetime, model: Model | None = None) -> list[str]:
    """Before a sweep that may check claims (ADR 0072): the structure of every connection the
    beat uses, read again and kept, so a change is found and held for review before any claim
    rests on it; with a `model`, what a change touched is redrafted then (a reinterpretation
    run). What changed or failed is said; nothing here stops the sweep."""
    connections, said = Connections(home), []
    try:
        names = [access.connection for access in connections.access(beat)]
    except Exception as exc:  # never the sweep's end: said, and the gate checks again
        return [f"the beat's connections couldn't be listed ({type(exc).__name__}); claims "
                "resting on them go to a person"]  # fmt: skip
    for name in names:
        try:
            report = connections.read_schema(name, now, keep=True)
        except ConnectionProblem as exc:
            said.append(f"{name}: its structure couldn't be read ({exc.problems[0]}); claims "
                        "resting on it go to a person")  # fmt: skip
            continue
        except Exception as exc:  # never the sweep's end: said, and the gate checks again
            said.append(f"{name}: its structure couldn't be checked ({type(exc).__name__}); "
                        "claims resting on it go to a person")  # fmt: skip
            continue
        if report.changes:
            what = "; ".join(report.changes.described())  # said once: the baseline moved
            said.append(f"{name}: its structure changed ({what}): review it on the connection's "
                        "page or with newsroom connect check")  # fmt: skip
            if model is not None:
                said.append(_reinterpreted(connections, name, model, now))
    return said


def _reinterpreted(connections: Connections, name: str, model: Model, now: datetime) -> str:
    """A reinterpretation run, said in a line: never the sweep's end (try again with
    newsroom connect describe NAME --changed)."""
    try:
        done = connections.reinterpret(name, model, now)
    except (ConnectionProblem, BudgetReached) as exc:
        return f"{name}: its meanings weren't redrafted ({str(exc).splitlines()[0][:200]})"
    except Exception as exc:  # a model's error can echo sampled data: only its kind is said
        _log.warning("%s: reinterpretation: %s", name, redact(str(exc)))
        return f"{name}: its meanings weren't redrafted ({type(exc).__name__})"
    if done is None:
        return f"{name}: nothing usable to redraft: new names wait for your review"
    return f"{name}: meanings redrafted for what changed: review them on its page"


def wire_database(pipeline: "Pipeline", home: Home, beat: str, model: Model) -> None:
    """Give a pipeline the beat's databases, when it has any attached: claims checked against
    them, and their answers read again before every check (ADR 0071)."""
    database = BeatDatabase(home, beat, model)
    queries = BeatQueries(home, beat)
    pipeline.answers = queries.recheck  # always: a cited answer is read again, or counts as gone
    if database.attached():
        pipeline.database = database.check
        pipeline.find = database.find  # the outline's needs, asked while researching
