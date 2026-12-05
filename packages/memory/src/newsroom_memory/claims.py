"""The facts ledger (docs/memory.md Part 1, Dated facts, not overwritten facts; ADR 0074): what the
newsroom has said about the world, each claim with when it was true and when we recorded it.

Taken from Graphiti's bi-temporal model, with a narrower rule, in code:
- every fact keeps four times: `valid_at` and `invalid_at` (true in the world), `created_at` and
  `expired_at` (recorded and retired by us; `expired_at` is when it was first closed, kept);
- a new fact supersedes only a current fact with the same entity and the same attribute key,
  only when both are kind `fact` and their values differ. The older one is closed: its
  `invalid_at` is the newer one's `valid_at`, its `expired_at` is now. Nothing is deleted;
- a fact older than the current one (it arrived late) is stored already closed by it;
- entities and attribute keys are kept in one spelling (lower case, words joined by _), so
  "Fight Date" and "fight_date" are one key;
- after any change to a key, the whole key is settled by one rule (`_settle`), so duplicates,
  late reports, chains and retractions all come out the same;
- attributed statements ("A said B") and opinions never supersede anything and are never
  superseded: two accounts saying opposite things are two true records of what each said;
- a retracted fact is never current, and closes nothing: retracting the newer of two facts
  makes the older one current again.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import Connection, Engine, Row, and_, func, select, text, update
from sqlalchemy.dialects import postgresql, sqlite

from newsroom_memory.indexing import index_fact
from newsroom_memory.items import remove
from newsroom_memory.tables import facts, leads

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
        already if it arrived late. A story's claim is kept once: the same again returns it,
        anything else for that claim is refused (retract it to correct it)."""
        _aware(new.valid_at, now)
        new = replace(new, entity=_key(new.entity), attribute_key=_key(new.attribute_key))
        if (new.id is not None or new.retracted or new.invalid_at or new.expired_at
                or new.superseded_by is not None or new.created_at):  # fmt: skip
            raise ValueError("a new fact can't say it's stored, closed or retracted already")
        dialect = postgresql if self._engine.dialect.name == "postgresql" else sqlite
        with self._engine.begin() as conn:
            self._lock(conn, new)
            existing = self._existing(conn, new)
            if existing is not None:
                return _same(existing, new)
            # Another writer may record the same claim between the look and the insert (a
            # retract racing a publish in another process): the insert then does nothing, and
            # its row is read and held to the same rule
            new_id = conn.execute(dialect.insert(facts).values(
                story_id=new.story_id, position=new.position, beat=new.beat, text=new.text,
                kind=new.kind, entity=new.entity, attribute_key=new.attribute_key,
                value=new.value, valid_at=new.valid_at.astimezone(UTC),
                created_at=now.astimezone(UTC), retracted=False, evidence=list(new.evidence),
            ).on_conflict_do_nothing(index_elements=["story_id", "position"])
             .returning(facts.c.id)).scalar_one_or_none()  # fmt: skip
            if new_id is None:
                raced = self._existing(conn, new)
                assert raced is not None
                return _same(raced, new)
            if _supersedes(new):
                _settle(conn, new.entity, new.attribute_key, now)
            stored = conn.execute(select(facts).where(facts.c.id == new_id)).one()
            index_fact(conn, stored, now)  # in memory, as kept (ADR 0075)
        kept = self.get(int(new_id))
        assert kept is not None
        return kept

    def _existing(self, conn: Connection, new: Fact) -> Row[Any] | None:
        same_claim = and_(facts.c.story_id == new.story_id, facts.c.position == new.position)
        return conn.execute(select(facts).where(same_claim)).first()

    def retract(self, fact_id: int, now: datetime) -> bool:
        """Mark a fact retracted: never current again, and it closes nothing: what it alone
        had closed is current again. Whether it wasn't already retracted."""
        _aware(now)
        with self._engine.begin() as conn:
            row = conn.execute(select(facts).where(facts.c.id == fact_id)).first()
            if row is None:
                return False
            fact = _fact(row)
            self._lock(conn, fact)
            done = conn.execute(
                update(facts).where(facts.c.id == fact_id, facts.c.retracted.is_(False))
                .values(retracted=True,
                        expired_at=func.coalesce(facts.c.expired_at, now.astimezone(UTC)))
                .returning(facts.c.id)
            ).all()  # fmt: skip
            if not done:  # retracted already, maybe by another at the same moment
                return False
            if _supersedes(fact):
                _settle(conn, fact.entity, fact.attribute_key, now)
            _close_leads(conn, fact_id)
            remove(conn, "fact", str(fact_id))  # never in memory again (ADR 0075)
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
        self,
        entity: str | None = None,
        entities: Sequence[str] | None = None,
        beat: str | None = None,
        keyed: bool = False,
    ) -> list[Fact]:
        """What's true now as far as the newsroom has said: never superseded, never retracted.
        One beat's, and only keyed facts (a fact with an attribute), when asked. Newest first."""
        query = select(facts).where(facts.c.expired_at.is_(None), facts.c.retracted.is_(False))
        if beat is not None:
            query = query.where(facts.c.beat == beat)
        if keyed:
            query = query.where(facts.c.kind == "fact", facts.c.attribute_key.is_not(None))
        if entity is not None:
            query = query.where(facts.c.entity == _key(entity))
        if entities is not None:
            query = query.where(facts.c.entity.in_([_key(e) for e in entities]))
        with self._engine.connect() as conn:
            rows = conn.execute(query.order_by(facts.c.valid_at.desc(), facts.c.id.desc()))
            return [_fact(r) for r in rows]

    def of_stories(self, story_ids: Sequence[str]) -> dict[tuple[str, int], Fact]:
        """These stories' facts, current or not, by (story, claim position)."""
        if not story_ids:
            return {}
        query = select(facts).where(facts.c.story_id.in_(list(story_ids)))
        with self._engine.connect() as conn:
            return {(r.story_id, r.position): _fact(r) for r in conn.execute(query)}

    def history(self, entity: str, attribute_key: str) -> list[Fact]:
        """Every fact on one attribute, current or not, oldest first: what was said, and when."""
        query = (
            select(facts)
            .where(
                and_(facts.c.entity == _key(entity), facts.c.attribute_key == _key(attribute_key))
            )
            .order_by(facts.c.valid_at, facts.c.id)
        )
        with self._engine.connect() as conn:
            return [_fact(r) for r in conn.execute(query)]


def _close_leads(conn: Connection, fact_id: int, reopen: bool = False) -> None:
    """What we said stopped being current (a newer fact on its key replaced it, whatever that
    one says, or it was retracted): its open change leads are `covered` (ADR 0079, #308), so
    neither Needs you nor the desk is told about them again. `reopen`: it's current again (its
    closer was retracted), and so are the leads the ledger closed. A lead a person used or
    dismissed stays as they left it."""
    old, new = ("covered", "open") if reopen else ("open", "covered")
    conn.execute(update(leads).where(
        leads.c.kind == "change", leads.c.subject == f"fact:{fact_id}",
        leads.c.status == old).values(status=new))  # fmt: skip


def _settle(conn: Connection, entity: str | None, key: str | None, now: datetime) -> None:
    """The one rule, applied to a whole key at once: its facts (kind fact, with a value, never
    retracted) in the order they were true (ties: the one recorded later wins); each is closed
    by the first later fact with a different value, its `invalid_at` that fact's `valid_at`,
    its `expired_at` kept from when it was first closed; any other is current. So a duplicate
    of an old value, a late report and a chain all come out the same, and a retracted fact
    closes nothing. One backward pass."""
    rows = conn.execute(
        select(facts.c.id, facts.c.value, facts.c.valid_at, facts.c.superseded_by,
               facts.c.expired_at)
        .where(facts.c.kind == "fact", facts.c.entity == entity, facts.c.attribute_key == key,
               facts.c.retracted.is_(False), facts.c.value.is_not(None))
        .order_by(facts.c.valid_at, facts.c.id)
    ).all()  # fmt: skip
    rows = [r for r in rows if _norm(r.value)]  # a blank value says nothing either
    # Backwards: a row's closer is the next row when their values differ, else the next
    # row's own closer (the first later change of value is the same for both)
    later: Any = None
    later_closer: Any = None
    for row in reversed(rows):
        if later is None:
            closer = None
        elif _norm(later.value) != _norm(row.value):
            closer = later
        else:
            closer = later_closer
        if closer is None:
            if row.superseded_by is not None or row.expired_at is not None:
                conn.execute(update(facts).where(facts.c.id == row.id).values(
                    invalid_at=None, expired_at=None, superseded_by=None))  # fmt: skip
                _close_leads(conn, row.id, reopen=True)  # current again: so are its leads
        elif row.superseded_by != closer.id or row.expired_at is None:
            conn.execute(update(facts).where(facts.c.id == row.id).values(
                invalid_at=closer.valid_at, superseded_by=closer.id,
                expired_at=row.expired_at or now.astimezone(UTC)))  # fmt: skip
            _close_leads(conn, row.id)
        later, later_closer = row, closer


def _same(existing: Row[Any], new: Fact) -> Fact:
    """A story's claim recorded already: the same again returns it, anything else is refused."""
    if (existing.text, existing.kind, existing.entity, existing.attribute_key,
            existing.value) != (new.text, new.kind, new.entity, new.attribute_key,
                                new.value):  # fmt: skip
        raise ValueError(f"{new.story_id} claim {new.position} is recorded already, "
                         "differently: retract it to correct it")  # fmt: skip
    return _fact(existing)


def _aware(*moments: datetime) -> None:
    if any(m.tzinfo is None for m in moments):
        raise ValueError("pass times with a time zone (UTC), not naive datetimes")


def _supersedes(fact: Fact) -> bool:
    """Only a fact (never a statement or an opinion) with an entity, an attribute and a value:
    a claim nothing could be read from never closes, or is closed by, a known value."""
    return (fact.kind == "fact" and bool(fact.entity) and bool(fact.attribute_key)
            and bool(_norm(fact.value)))  # fmt: skip


def _key(name: str | None) -> str | None:
    """An entity or attribute as one spelling: lower case, words joined by _ ("Fight Date",
    "fight-date" and "fight_date" are one key; an entity id's / and - stay)."""
    if name is None or not name.strip():
        return None
    return "_".join(name.strip().casefold().replace("_", " ").split())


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
