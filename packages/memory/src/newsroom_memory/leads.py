"""Follow-up leads memory finds for the desk (docs/memory.md Part 1; ADR 0079).

A `change`: new evidence on an entity states a date or score other than the one we published
as current (#306). An `answer`: new evidence answers a question a story's research left open
(#237). Each is kept once per kind, subject and evidence, open until a person (or the desk)
uses or dismisses it. What either side says is our copy or scraped text: shown as plain text,
passed to agents as data only.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import Connection, Engine, select, update
from sqlalchemy.dialects import postgresql, sqlite

from newsroom_memory.tables import leads

Kind = Literal["change", "answer"]
# covered: closed by the ledger when what we said stopped being current (#308), and open again
# if it's current again; used and dismissed are a person's, and stay
Status = Literal["open", "dismissed", "used", "covered"]
MAX_CHARS = 500


@dataclass(frozen=True)
class Lead:
    id: int
    beat: str
    kind: Kind
    entity: str
    subject: str  # fact:<id> or question:<id>
    story_id: str | None  # the story that said it, for a change
    said: str  # what we said, or the open question
    evidence_id: str
    now_says: str  # what the evidence says
    found_at: datetime
    status: Status


class Leads:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def keep(
        self,
        beat: str,
        kind: Kind,
        entity: str,
        subject: str,
        said: str,
        evidence_id: str,
        now_says: str,
        now: datetime,
        story_id: str | None = None,
    ) -> bool:
        """Keep a lead, open. Whether it's new: one already kept (open, used or dismissed)
        stays as it is, so a dismissed lead never comes back for the same evidence."""
        if now.tzinfo is None:
            raise ValueError("pass a time with a time zone (UTC), not a naive datetime")
        dialect: Any = postgresql if self._engine.dialect.name == "postgresql" else sqlite
        with self._engine.begin() as conn:
            done = conn.execute(
                dialect.insert(leads).values(
                    beat=beat, kind=kind, entity=entity, subject=subject, story_id=story_id,
                    said=_line(said), evidence_id=evidence_id, now_says=_line(now_says),
                    found_at=now.astimezone(UTC), status="open",
                ).on_conflict_do_nothing(index_elements=["kind", "subject", "evidence_id"])
                .returning(leads.c.id)  # exact on both backends, where rowcount isn't
            ).first()  # fmt: skip
            return done is not None

    def open(
        self, beat: str | None = None, evidence_ids: Sequence[str] | None = None
    ) -> list[Lead]:
        """Open leads, newest first; one beat's, or every beat's; only those these evidence
        items raised, when given."""
        query = select(leads).where(leads.c.status == "open")
        if beat is not None:
            query = query.where(leads.c.beat == beat)
        if evidence_ids is not None:
            query = query.where(leads.c.evidence_id.in_(list(evidence_ids)))
        with self._engine.connect() as conn:
            rows = conn.execute(query.order_by(leads.c.found_at.desc(), leads.c.id.desc()))
            return [_lead(r) for r in rows]

    def get(self, lead_id: int) -> Lead | None:
        with self._engine.connect() as conn:
            row = conn.execute(select(leads).where(leads.c.id == lead_id)).first()
            return _lead(row) if row is not None else None

    def settle(
        self, lead_id: int, status: Literal["dismissed", "used"], conn: Connection | None = None
    ) -> bool:
        """A person used or dismissed it (#238). Whether it was open. In `conn`'s transaction
        when given."""
        if conn is None:
            with self._engine.begin() as own:
                return self.settle(lead_id, status, own)
        done = conn.execute(update(leads).where(
            leads.c.id == lead_id, leads.c.status == "open").values(status=status))  # fmt: skip
        return bool(done.rowcount)


def _line(text: str) -> str:
    return " ".join(text.split())[:MAX_CHARS].rstrip()


def _lead(row: Any) -> Lead:
    found = row.found_at if row.found_at.tzinfo else row.found_at.replace(tzinfo=UTC)
    return Lead(row.id, row.beat, row.kind, row.entity, row.subject, row.story_id, row.said,
                row.evidence_id, row.now_says, found, row.status)  # fmt: skip
