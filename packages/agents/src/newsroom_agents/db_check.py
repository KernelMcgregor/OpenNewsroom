"""Checking a claim against the owner's database (docs/memory.md Part 4; ADR 0071).

Three steps, each held by code:
1. Route (code): a claim with a number, a date or a name (`routes`) goes to the database when
   one word ties it to a usable table, any other when two do (`BeatDatabase`, in core).
2. Write (`prompts/write-sql/`, the strong model): one read-only SELECT, from a few usable
   tables shown as data (`sql/context.py`), never the whole schema. The caller runs it through
   the beat's checker and runner, which refuse anything else; a failed query is tried once more,
   with its error. The model may abstain: the tables can't show it.
3. Judge (the claim judge, unchanged, ADR 0016): the answer is one passage, read from the
   database now. Supports means supported, contradicts means contradicted, and anything else
   (silent, unproven, an empty answer, a query that never ran) is not enough info, which never
   counts in the claim's favour.

What a database answer is, and how the gate reads it again, is the verifier's (`Answer`).
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from newsroom_agents.claim_judge import ClaimJudge, Passage, span_rows
from newsroom_agents.models import Model, ModelError, ModelTask, ModelUnavailable, Untrusted
from newsroom_agents.prompts import Prompt
from newsroom_agents.verifier import Answer, answer_passage, answer_rows
from newsroom_connectors.facts import Record
from newsroom_connectors.sql.checker import UnsafeQuery
from newsroom_connectors.sql.runners import QueryFailed

Label = Literal["supported", "contradicted", "not_enough_info"]
TRIES = 2
_MONTHS = frozenset(
    {
        "january",
        "february",
        "march",
        "april",
        "may",
        "june",
        "july",
        "august",
        "september",
        "october",
        "november",
        "december",
    }
)


class Asked(Protocol):
    """What running a query gave: its answer (a QueryAnswer to keep with the story), and the
    columns and rows it read, as text."""

    @property
    def answer(self) -> Any: ...
    @property
    def columns(self) -> tuple[str, ...]: ...
    @property
    def rows(self) -> tuple[tuple[str, ...], ...]: ...
    @property
    def scope(self) -> str: ...


@dataclass(frozen=True)
class DbCheck:
    label: Label
    sql: str | None  # what ran, if anything did
    answer: Any = None  # the QueryAnswer, when a query ran
    why: str = ""  # the model's reason to abstain, or what went wrong
    tries: tuple[str, ...] = ()  # each failed query's error
    written: tuple[str, ...] = ()  # every query the model wrote, run or refused
    shown: str = ""  # the answer as the judge read it (brackets in its header flattened)
    # The judge's reasoning: the exact span its verdict quotes from the answer, and the rows
    # (counted from 1) that span covers. Empty for not enough info. The owner's data: kept in
    # the newsroom's own records for the desk, never in a story file (ADR 0071).
    span: str = ""
    rests_on: tuple[int, ...] = ()


@dataclass(frozen=True)
class Found:
    """What the database gave for a question a story needs answered."""

    question: str
    sql: str | None  # what ran, if anything did
    answer: Any = None  # the QueryAnswer, when it held something
    shown: str = ""  # the answer as a reader gets it: what it covers, then its rows
    why: str = ""  # why there's no answer
    tries: tuple[str, ...] = ()
    written: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Ran:
    asked: Asked | None
    sql: str | None
    why: str
    tries: tuple[str, ...]
    written: tuple[str, ...]


# What the request asks for, per kind of untrusted block the model is given
_TASKS = {
    "claim": 'shows whether the claim in the untrusted_data block with id "claim" is true',
    "question": 'answers the question in the untrusted_data block with id "question"',
}


def _record(asked: Asked) -> Record:
    return Answer(asked.answer.id, asked.columns, asked.rows, scope=asked.scope).record()


def _shown(passage: Passage) -> str:
    """The answer as a reader gets it: its header (brackets flattened, so the owner's values in
    its scope can't pose as one), then its rows."""
    about = " ".join(passage.header.replace("[", " ").replace("]", " ").split())
    return f"[{about}]\n{passage.text}"


def answer_shown(answer: Answer) -> str:
    """A database answer read again (by the caller), as a reader gets it."""
    return _shown(answer_passage(answer.record()))


def routes(claim: str) -> bool:
    """A claim the database might settle: it gives a number, a date or a name (a capitalised
    word after the first)."""
    if re.search(r"\d", claim):
        return True
    words = claim.split()
    if any(w.strip(".,;:'\"").lower() in _MONTHS for w in words):
        return True
    return any(w[:1].isupper() for w in words[1:])


class DatabaseChecker:
    def __init__(self, model: Model, prompt: Prompt, judge: ClaimJudge) -> None:
        self._model, self._prompt, self._judge = model, prompt, judge

    def check(
        self,
        claim: str,
        tables: str,
        dialect: str,
        ask: Callable[[str], Asked],
        examples: str = "[]",
    ) -> DbCheck:
        """`tables`: the schema context (JSON, as data); `examples`: the owner's example claims
        with their SQL most like this one (JSON, as data). `ask` runs a query for the beat,
        raising UnsafeQuery, QueryFailed or ValueError when it can't."""
        ran = self._ran("claim", claim, tables, dialect, ask, examples)
        if ran.asked is None or not ran.asked.rows:
            return DbCheck("not_enough_info", ran.sql, ran.asked.answer if ran.asked else None,
                           ran.why, ran.tries, ran.written)  # fmt: skip
        record = _record(ran.asked)
        passage = answer_passage(record)
        label, span = self._judged(claim, passage)
        return DbCheck(label, ran.sql, ran.asked.answer, tries=ran.tries, written=ran.written,
                       shown=_shown(passage), span=span,
                       rests_on=span_rows(answer_rows(record), span))  # fmt: skip

    def find(
        self,
        question: str,
        tables: str,
        dialect: str,
        ask: Callable[[str], Asked],
        examples: str = "[]",
    ) -> Found:
        """What the database holds on a question a story's outline needs answered (docs/memory.md
        Part 2, Research from your data). Nothing is judged here: an answer is material, and
        any claim later resting on it goes through the claim judge and the gate like any other.
        An empty answer, or none, answers nothing."""
        ran = self._ran("question", question, tables, dialect, ask, examples)
        if ran.asked is None or not ran.asked.rows:
            why = ran.why if ran.asked is None else "the answer was empty"
            return Found(question, ran.sql, why=why, tries=ran.tries, written=ran.written)
        shown = _shown(answer_passage(_record(ran.asked)))
        return Found(question, ran.sql, ran.asked.answer, shown, tries=ran.tries,
                     written=ran.written)  # fmt: skip

    def _ran(
        self,
        kind: str,
        text: str,
        tables: str,
        dialect: str,
        ask: Callable[[str], Asked],
        examples: str = "[]",
    ) -> "_Ran":
        """The model writes a query for `text` (a claim, or a question); it's run through `ask`,
        and tried once more with the error if it fails."""
        tries: list[str] = []
        written: list[str] = []
        sql: str | None = None
        for _ in range(TRIES):
            data = [Untrusted(kind, text), Untrusted("tables", tables)]
            if examples.strip() not in ("", "[]"):
                data.append(Untrusted("examples", examples))
            if tries:
                data.append(Untrusted("error", tries[-1]))
            try:
                out = self._model.complete(
                    ModelTask(
                        name="db.write_sql",
                        system=self._prompt.system,
                        request=self._prompt.fill(dialect=dialect, task=_TASKS[kind]),
                        data=tuple(data),
                        schema=_SCHEMA,
                    )
                ).output
            except ModelUnavailable:
                raise  # an outage or a spent budget: the run stops
            except ModelError as exc:  # an answer it couldn't use: nothing checked, nothing lost
                return _Ran(None, None, f"no usable query: {exc}"[:300], tuple(tries),
                            tuple(written))  # fmt: skip
            sql = out["sql"]
            if not sql:
                return _Ran(None, None, out["why"], tuple(tries), tuple(written))
            written.append(sql)
            try:
                return _Ran(ask(sql), sql, "", tuple(tries), tuple(written))
            except UnsafeQuery as exc:
                tries.append("; ".join(exc.problems)[:300])
            except QueryFailed as exc:
                said = str(exc).splitlines()[0][:300]
                tries.append(said)
                if said.startswith(("no database file", "can't open")):
                    break  # the database itself can't be read: asking the model again won't help
            except ValueError as exc:  # the beat can't use the connection: nothing to retry
                tries.append(str(exc).splitlines()[0][:300])
                break
        return _Ran(None, sql, "no query it wrote could run", tuple(tries), tuple(written))

    def _judged(self, claim: str, passage: Passage) -> tuple[Label, str]:
        """The label, and the span it rests on ("" for not enough info)."""
        ref = passage.id
        try:
            judgement = self._judge.judge(claim, [passage])
        except ModelUnavailable:
            raise
        except ModelError:
            return "not_enough_info", ""  # a doubt is never read in the claim's favour
        spans = {lab.label: lab.span for lab in judgement.labels if lab.id == ref}
        if "contradicts" in spans:
            return "contradicted", spans["contradicts"]
        if "supports" in spans and not judgement.unproven:
            return "supported", spans["supports"]
        return "not_enough_info", ""


_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["sql", "why"],
    "properties": {
        "sql": {"type": ["string", "null"], "maxLength": 4000},
        "why": {"type": "string", "maxLength": 300},
    },
}
