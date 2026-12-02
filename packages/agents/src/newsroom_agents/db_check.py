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

from newsroom_agents.claim_judge import ClaimJudge, Passage
from newsroom_agents.models import Model, ModelError, ModelTask, ModelUnavailable, Untrusted
from newsroom_agents.prompts import Prompt
from newsroom_agents.verifier import Answer, answer_passage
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

    def check(self, claim: str, tables: str, dialect: str, ask: Callable[[str], Asked]) -> DbCheck:
        """`tables`: the schema context (JSON, as data). `ask` runs a query for the beat, raising
        UnsafeQuery, QueryFailed or ValueError when it can't."""
        tries: list[str] = []
        written: list[str] = []
        asked: Asked | None = None
        sql: str | None = None
        for _ in range(TRIES):
            data = [Untrusted("claim", claim), Untrusted("tables", tables)]
            if tries:
                data.append(Untrusted("error", tries[-1]))
            try:
                out = self._model.complete(
                    ModelTask(
                        name="db.write_sql",
                        system=self._prompt.system,
                        request=self._prompt.fill(dialect=dialect),
                        data=tuple(data),
                        schema=_SCHEMA,
                    )
                ).output
            except ModelUnavailable:
                raise  # an outage or a spent budget: the run stops
            except ModelError as exc:  # an answer it couldn't use: nothing checked, nothing lost
                return DbCheck("not_enough_info", None, why=f"no usable query: {exc}"[:300],
                               tries=tuple(tries), written=tuple(written))  # fmt: skip
            sql = out["sql"]
            if not sql:
                return DbCheck("not_enough_info", None, why=out["why"], tries=tuple(tries),
                               written=tuple(written))  # fmt: skip
            written.append(sql)
            try:
                asked = ask(sql)
                break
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
        if asked is None:
            return DbCheck("not_enough_info", sql, why="no query it wrote could run",
                           tries=tuple(tries), written=tuple(written))  # fmt: skip
        if not asked.rows:
            return DbCheck("not_enough_info", sql, asked.answer, "the answer was empty",
                           tuple(tries), tuple(written))  # fmt: skip
        passage = answer_passage(
            Answer(asked.answer.id, asked.columns, asked.rows, scope=asked.scope).record()
        )
        about = " ".join(passage.header.replace("[", " ").replace("]", " ").split())
        return DbCheck(self._judged(claim, passage), sql, asked.answer, tries=tuple(tries),
                       written=tuple(written), shown=f"[{about}]\n{passage.text}")  # fmt: skip

    def _judged(self, claim: str, passage: Passage) -> Label:
        ref = passage.id
        try:
            judgement = self._judge.judge(claim, [passage])
        except ModelUnavailable:
            raise
        except ModelError:
            return "not_enough_info"  # a doubt is never read in the claim's favour
        labels = {lab.label for lab in judgement.labels if lab.id == ref}
        if "contradicts" in labels:
            return "contradicted"
        if "supports" in labels and not judgement.unproven:
            return "supported"
        return "not_enough_info"


_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["sql", "why"],
    "properties": {
        "sql": {"type": ["string", "null"], "maxLength": 4000},
        "why": {"type": "string", "maxLength": 300},
    },
}
