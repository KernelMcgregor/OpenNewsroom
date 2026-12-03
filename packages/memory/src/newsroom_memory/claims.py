"""The facts ledger (docs/memory.md Part 1, Dated facts, not overwritten facts; ADR 0074): what the
newsroom has said about the world, each claim with when it was true and when we recorded it.

Taken from Graphiti's bi-temporal model, with a narrower rule, in code:
- every fact keeps four times: `valid_at` and `invalid_at` (true in the world), `created_at` and
  `expired_at` (recorded and retired by us);
- a new fact supersedes only a current fact with the same entity and the same attribute key,
  only when both are kind `fact` and their values differ. The older one is closed: its
  `invalid_at` is the newer one's `valid_at`, its `expired_at` is now. Nothing is deleted;
- a fact older than the current one (it arrived late) is stored already closed by it;
- after any change to a key, the whole key is settled by one rule (`_settle`), so duplicates,
  late reports, chains and retractions all come out the same;
- attributed statements ("A said B") and opinions never supersede anything and are never
  superseded: two accounts saying opposite things are two true records of what each said;
- a retracted fact is never current, and closes nothing: retracting the newer of two facts
  makes the older one current again.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import Connection, Engine, Row, and_, func, select, text, update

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
        """Keep a fact; then its key is settled: what it supersedes is closed, or it's closed
        already if it arrived late."""
        _aware(new.valid_at, now)
        with self._engine.begin() as conn:
            self._lock(conn, new)
            new_id = conn.execute(facts.insert().values(
                story_id=new.story_id, position=new.position, beat=new.beat, text=new.text,
                kind=new.kind, entity=new.entity, attribute_key=new.attribute_key,
                value=new.value, valid_at=new.valid_at.astimezone(UTC),
                created_at=now.astimezone(UTC), retracted=False, evidence=list(new.evidence),
            ).returning(facts.c.id)).scalar_one()  # fmt: skip
            if _supersedes(new):
                _settle(conn, new.entity, new.attribute_key, now)
        kept = self.get(int(new_id))
        assert kept is not None
        return kept

    def retract(self, fact_id: int, now: datetime) -> bool:
        """Mark a fact retracted: never current again, and it closes nothing: what it alone
        had closed is current again. Whether it wasn't already retracted."""
        _aware(now)
        with self._engine.begin() as conn:
            row = conn.execute(select(facts).where(facts.c.id == fact_id)).first()
            if row is None or row.retracted:
                return False
            self._lock(conn, _fact(row))
            conn.execute(update(facts).where(facts.c.id == fact_id).values(
                retracted=True,
                expired_at=func.coalesce(facts.c.expired_at, now.astimezone(UTC))))  # fmt: skip
            if row.kind == "fact" and row.entity and row.attribute_key:
                _settle(conn, row.entity, row.attribute_key, now)
        return True

    def _lock(self, conn: Connection, fact: Fact) -> None:
        """One writer per key at a time on Postgres (SQLite serialises writers already), so
        two facts on a key recorded at once can't both stay current."""
        if conn.dialect.name == "postgresql" and _supersedes(fact):
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
                         {"key": f"facts:{fact.entity}/{fact.attribute_key}"})  # fmt: skip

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


def _settle(conn: Connection, entity: str | None, key: str | None, now: datetime) -> None:
    """The one rule, applied to a whole key at once: its facts (kind fact, never retracted) in
    the order they were true (ties: the one recorded later wins); each is closed by the first
    later fact with a different value, its `invalid_at` that fact's `valid_at`, its
    `expired_at` kept from when it was first closed; any other is current. So a duplicate of
    an old value, a late report and a chain all come out the same, and a retracted fact
    closes nothing."""
    rows = conn.execute(
        select(facts).where(
            facts.c.kind == "fact", facts.c.entity == entity, facts.c.attribute_key == key,
            facts.c.retracted.is_(False),
        ).order_by(facts.c.valid_at, facts.c.id)
    ).all()  # fmt: skip
    for n, row in enumerate(rows):
        closer = next((r for r in rows[n + 1 :] if _norm(r.value) != _norm(row.value)), None)
        if closer is None:
            if row.superseded_by is not None or row.expired_at is not None:
                conn.execute(update(facts).where(facts.c.id == row.id).values(
                    invalid_at=None, expired_at=None, superseded_by=None))  # fmt: skip
        elif row.superseded_by != closer.id or row.expired_at is None:
            conn.execute(update(facts).where(facts.c.id == row.id).values(
                invalid_at=closer.valid_at, superseded_by=closer.id,
                expired_at=row.expired_at or now.astimezone(UTC)))  # fmt: skip


def _aware(*moments: datetime) -> None:
    if any(m.tzinfo is None for m in moments):
        raise ValueError("pass times with a time zone (UTC), not naive datetimes")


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
