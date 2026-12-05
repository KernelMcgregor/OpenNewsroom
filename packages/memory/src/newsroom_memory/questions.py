"""Open questions kept on their entities (docs/memory.md Part 1, Open questions as leads;
ADR 0079).

What a story's research left open: a perspective question its sources didn't answer, or an
outline need nothing answered. Kept on each entity it concerns, once per beat, entity and
question, so new evidence on that entity can be checked against it later (#237). A question is
model text: it's shown as plain text and only ever reaches an agent as data.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import Connection, Engine, select, update
from sqlalchemy.dialects import postgresql, sqlite

from newsroom_memory.tables import open_questions

Source = Literal["perspective", "gap"]
# A question, not a paragraph; also keeps the unique key well under Postgres's btree limit
MAX_CHARS = 500


@dataclass(frozen=True)
class OpenQuestion:
    id: int
    beat: str
    entity: str
    question: str  # model text: show as plain text
    story_id: str  # the story whose research asked it first
    source: Source
    asked_at: datetime
    answered_at: datetime | None
    answered_by: str | None  # the evidence that answered it


class OpenQuestions:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def keep(
        self,
        beat: str,
        entities: Iterable[str],
        question: str,
        story_id: str,
        source: Source,
        now: datetime,
    ) -> None:
        """Keep a question open on each entity. One already open stays as it was (the story
        that asked it first, and when); one answered since is asked again, open from now."""
        if now.tzinfo is None:
            raise ValueError("pass a time with a time zone (UTC), not a naive datetime")
        text = " ".join(question.split())[:MAX_CHARS].rstrip()
        if not text:
            return
        dialect: Any = postgresql if self._engine.dialect.name == "postgresql" else sqlite
        asked = {"story_id": story_id, "source": source, "asked_at": now.astimezone(UTC),
                 "answered_at": None, "answered_by": None}  # fmt: skip
        with self._engine.begin() as conn:
            for entity in dict.fromkeys(entities):
                insert = dialect.insert(open_questions).values(
                    beat=beat, entity=entity, question=text, **asked
                )
                conn.execute(insert.on_conflict_do_update(
                    index_elements=["beat", "entity", "question"], set_=asked,
                    where=open_questions.c.answered_at.is_not(None),
                ))  # fmt: skip

    def open_on(self, beat: str, entities: Sequence[str] | None = None) -> list[OpenQuestion]:
        """The beat's questions still open, on these entities (all of them when None), oldest
        first."""
        query = select(open_questions).where(
            open_questions.c.beat == beat, open_questions.c.answered_at.is_(None)
        )
        if entities is not None:
            query = query.where(open_questions.c.entity.in_(list(entities)))
        with self._engine.connect() as conn:
            rows = conn.execute(query.order_by(open_questions.c.asked_at, open_questions.c.id))
            return [_question(r) for r in rows]

    def reopen(self, question_id: int, evidence_id: str, conn: Connection | None = None) -> int:
        """A person said `evidence_id` doesn't answer it after all (ADR 0079): the question, and
        every copy of it in its beat that evidence answered (same wording), open again. By the
        question's id, never its text (a lead keeps a shortened copy). How many. In `conn`'s
        transaction when given."""
        if conn is None:
            with self._engine.begin() as own:
                return self.reopen(question_id, evidence_id, own)
        asked = conn.execute(select(open_questions.c.beat, open_questions.c.question).where(
            open_questions.c.id == question_id)).first()  # fmt: skip
        if asked is None:
            return 0
        rows = conn.execute(select(open_questions.c.id, open_questions.c.question).where(
            open_questions.c.beat == asked.beat,
            open_questions.c.answered_by == evidence_id)).all()  # fmt: skip
        ids = [r.id for r in rows if wording(r.question) == wording(asked.question)]
        if ids:
            conn.execute(update(open_questions).where(open_questions.c.id.in_(ids))
                         .values(answered_at=None, answered_by=None))  # fmt: skip
        return len(ids)

    def answer(self, question_id: int, evidence_id: str, now: datetime) -> bool:
        """Mark a question answered by a piece of evidence (#237). Whether it was open."""
        with self._engine.begin() as conn:
            done = conn.execute(
                update(open_questions)
                .where(open_questions.c.id == question_id, open_questions.c.answered_at.is_(None))
                .values(answered_at=now.astimezone(UTC), answered_by=evidence_id)
            )
            return bool(done.rowcount)


def wording(question: str) -> str:
    """A question's wording, case and trailing punctuation aside: the same question asked in
    the same words by two stories, or kept on two entities, is one."""
    return " ".join(question.lower().split()).rstrip(" ?.!")


def _question(row: Any) -> OpenQuestion:
    return OpenQuestion(
        row.id, row.beat, row.entity, row.question, row.story_id, row.source,
        _aware(row.asked_at), _aware(row.answered_at) if row.answered_at else None,
        row.answered_by,
    )  # fmt: skip


def _aware(moment: datetime) -> datetime:
    """SQLite hands back naive datetimes, which are UTC here."""
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)
