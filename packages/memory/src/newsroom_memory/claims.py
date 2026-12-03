"""The facts ledger (docs/memory.md Part 1, Dated facts, not overwritten facts; ADR 0074): what the
newsroom has said about the world, each claim with when it was true and when we recorded it.

Taken from Graphiti's bi-temporal model, with a narrower rule, in code:
- every fact keeps four times: `valid_at` and `invalid_at` (true in the world), `created_at` and
  `expired_at` (recorded and retired by us);
- a new fact supersedes only a current fact with the same entity and the same attribute key,
  only when both are kind `fact` and their values differ. The older one is closed: its
  `invalid_at` is the newer one's `valid_at`, its `expired_at` is now. Nothing is deleted;
- a fact older than the current one (it arrived late) is stored already closed by it;
- attributed statements ("A said B") and opinions never supersede anything and are never
  superseded: two accounts saying opposite things are two true records of what each said;
- a retracted fact is never current, and never closes or is closed by another.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import Engine, Row, and_, select, update

from newsroom_memory.tables import facts

Kind = Literal["fact", "attributed", "opinion"]


@dataclass(frozen=True)
class Fact:
    story_id: str
    position: int  # the claim's place in its story
    beat: str
    text: str
    kind: Kind
    entity: str | None  # who or what it's about (an entity id)
    attribute_key: str | None  # which of its attributes: "date", "record", "title"
    value: str | None  # what it says that attribute is
    valid_at: datetime  # when it was true from (when said, for a statement)
    evidence: tuple[str, ...] = ()
    id: int | None = None
    invalid_at: datetime | None = None
    created_at: datetime | None = None
    expired_at: datetime | None = None
    superseded_by: int | None = None
    retracted: bool = field(default=False)


class FactLedger:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def record(self, new: Fact, now: datetime) -> Fact:
        """Keep a fact, closing what it supersedes, or closed already if it arrived late."""
        with self._engine.begin() as conn:
            rival = None
            if _supersedes(new):
                same = conn.execute(
                    select(facts).where(
                        facts.c.kind == "fact",
                        facts.c.entity == new.entity,
                        facts.c.attribute_key == new.attribute_key,
                        facts.c.expired_at.is_(None),
                        facts.c.retracted.is_(False),
                    )
                ).all()
                differing = [r for r in same if _norm(r.value) != _norm(new.value)]
                rival = max(differing, key=lambda r: _utc(r.valid_at), default=None)
            values = {
                "story_id": new.story_id, "position": new.position, "beat": new.beat,
                "text": new.text, "kind": new.kind, "entity": new.entity,
                "attribute_key": new.attribute_key, "value": new.value,
                "valid_at": new.valid_at.astimezone(UTC), "created_at": now.astimezone(UTC),
                "retracted": False, "evidence": list(new.evidence),
            }  # fmt: skip
            late = rival is not None and new.valid_at < _utc(rival.valid_at)
            if late and rival is not None:  # older than what's current: closed by it already
                values |= {"invalid_at": _utc(rival.valid_at), "expired_at": now.astimezone(UTC),
                           "superseded_by": rival.id}  # fmt: skip
            new_id = conn.execute(facts.insert().values(**values).returning(facts.c.id)).scalar()
            if rival is not None and not late:
                conn.execute(
                    update(facts).where(facts.c.id == rival.id).values(
                        invalid_at=new.valid_at.astimezone(UTC),
                        expired_at=now.astimezone(UTC), superseded_by=new_id)
                )  # fmt: skip
        kept = self.get(int(new_id or 0))
        assert kept is not None
        return kept

    def retract(self, fact_id: int, now: datetime) -> bool:
        """Mark a fact retracted: never current again. Whether it wasn't already."""
        with self._engine.begin() as conn:
            done = conn.execute(
                update(facts)
                .where(facts.c.id == fact_id, facts.c.retracted.is_(False))
                .values(retracted=True, expired_at=now.astimezone(UTC))
                .returning(facts.c.id)
            ).all()
        return bool(done)

    def forget_story(self, story_id: str) -> None:
        """A story saved again before it went out: its facts go, and any fact they had closed
        is current again (a retracted one stays retracted)."""
        with self._engine.begin() as conn:
            gone = [r.id for r in conn.execute(select(facts.c.id).where(
                facts.c.story_id == story_id))]  # fmt: skip
            if not gone:
                return
            conn.execute(
                update(facts)
                .where(facts.c.superseded_by.in_(gone), facts.c.retracted.is_(False),
                       facts.c.story_id != story_id)
                .values(invalid_at=None, expired_at=None, superseded_by=None)
            )  # fmt: skip
            conn.execute(facts.delete().where(facts.c.story_id == story_id))

    def get(self, fact_id: int) -> Fact | None:
        with self._engine.connect() as conn:
            row = conn.execute(select(facts).where(facts.c.id == fact_id)).first()
        return _fact(row) if row is not None else None

    def current(
        self, entity: str | None = None, entities: Sequence[str] | None = None
    ) -> list[Fact]:
        """What's true now as far as the newsroom has said: never superseded, never retracted.
        Newest first."""
        query = select(facts).where(facts.c.expired_at.is_(None), facts.c.retracted.is_(False))
        if entity is not None:
            query = query.where(facts.c.entity == entity)
        if entities is not None:
            query = query.where(facts.c.entity.in_(list(entities)))
        with self._engine.connect() as conn:
            rows = conn.execute(query.order_by(facts.c.valid_at.desc(), facts.c.id.desc()))
            return [_fact(r) for r in rows]

    def history(self, entity: str, attribute_key: str) -> list[Fact]:
        """Every fact on one attribute, current or not, oldest first: what was said, and when."""
        query = (
            select(facts)
            .where(and_(facts.c.entity == entity, facts.c.attribute_key == attribute_key))
            .order_by(facts.c.valid_at, facts.c.id)
        )
        with self._engine.connect() as conn:
            return [_fact(r) for r in conn.execute(query)]


def _supersedes(fact: Fact) -> bool:
    return fact.kind == "fact" and bool(fact.entity) and bool(fact.attribute_key)


def _norm(value: str | None) -> str:
    return " ".join((value or "").split()).casefold()


def _utc(at: datetime) -> datetime:
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def _fact(r: Row[Any]) -> Fact:
    return Fact(
        story_id=r.story_id, position=r.position, beat=r.beat, text=r.text, kind=r.kind,
        entity=r.entity, attribute_key=r.attribute_key, value=r.value,
        valid_at=_utc(r.valid_at), evidence=tuple(r.evidence or ()), id=r.id,
        invalid_at=_utc(r.invalid_at) if r.invalid_at else None,
        created_at=_utc(r.created_at) if r.created_at else None,
        expired_at=_utc(r.expired_at) if r.expired_at else None,
        superseded_by=r.superseded_by, retracted=bool(r.retracted),
    )  # fmt: skip
