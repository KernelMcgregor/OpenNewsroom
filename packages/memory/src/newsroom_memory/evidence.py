"""The evidence store: every fetched post and page (spec: Newsroom memory). Quote checks,
citations and no refetching all read from here.

Evidence is untrusted input. It is cleaned and capped on the way in, and a URL is stored once:
what we fetched first is the record, so a later edit can't rewrite what a story cited. A row a
story created before anything was fetched (no text yet) is filled in by the first fetch that
isn't a web search result (ADR 0015). Its url and kind never change once stored; its trust is
each beat's own (ADR 0073): read it through a store bound to the beat.
"""

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import Engine, and_, false, func, literal, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.sql.elements import ColumnElement

from newsroom_memory.indexing import index_evidence
from newsroom_memory.tables import beat_evidence, evidence

MAX_TEXT_CHARS = 100_000
MAX_SOURCE_CHARS = 200
# Control characters except tab and newline: they hide text from readers and break prompts.
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")

# search_result: a web search hit (title and the provider's snippet): a lead, never a source for
# a quote or for the sourcing rule (ADR 0015).
Kind = Literal["x_post", "article", "document", "video", "search_result", "other"]
Trust = Literal["high", "medium", "low"]


def evidence_id(url: str) -> str:
    """ev_ plus 16 hex characters of the URL's SHA-256: the same URL always gets the same id."""
    return "ev_" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class EvidenceItem:
    url: str
    kind: Kind
    trust: Trust
    text: str
    source: str | None = None
    title: str | None = None
    published_at: datetime | None = None


@dataclass(frozen=True)
class StoredEvidence:
    id: str
    item: EvidenceItem
    fetched_at: datetime | None  # None: a story cited it before it was fetched


class EvidenceStore:
    """Every fetched post and page, once per URL. Bound to a beat (`beat=`, or `for_beat`), it
    keeps and reads that beat's own trust in each item (issue #22, ADR 0073): two beats can
    rate the same source differently, and each reads its own rating. An item the beat never
    rated reads as low (a lead), never as another beat's rating."""

    def __init__(self, engine: Engine, beat: str | None = None) -> None:
        self._engine = engine
        self._beat = beat

    def for_beat(self, beat: str) -> "EvidenceStore":
        return EvidenceStore(self._engine, beat)

    def add(self, item: EvidenceItem, fetched_at: datetime, entities: Iterable[str] = ()) -> str:
        """Store an item and return its id. A URL already fetched keeps its first version.
        Bound to a beat, the item's trust is that beat's rating, its newest: a change to the
        beat's sources applies when the item is next fetched (or, for an article, when it
        corroborates). It's kept in memory too, cited or not, with the `entities` it names
        when the caller knows them (ADR 0075)."""
        ev = evidence_id(item.url)
        dialect = postgresql if self._engine.dialect.name == "postgresql" else sqlite
        # Only an empty placeholder is filled, and never by a search result (a lead, ADR 0015):
        # the placeholder's kind came from a story file, and a snippet must not borrow it. A
        # stored row's url and kind never change (the ledger checks them); its trust is each
        # beat's own (ADR 0073).
        replaceable: ColumnElement[bool] = evidence.c.raw_text.is_(None)
        if item.kind == "search_result":
            replaceable = false()
        fetched = {
            "raw_text": _clean(item.text),
            "source": _clean(item.source)[:MAX_SOURCE_CHARS] if item.source else None,
            "title": _clean(item.title) if item.title else None,
            "published_at": _utc(item.published_at),
            "fetched_at": _utc(fetched_at),
        }
        with self._engine.begin() as conn:
            conn.execute(
                dialect.insert(evidence)
                .values(id=ev, url=item.url, kind=item.kind, trust=item.trust, **fetched)
                .on_conflict_do_update(index_elements=["id"], set_=fetched, where=replaceable)
            )
            stored_url, stored_kind = conn.execute(
                select(evidence.c.url, evidence.c.kind).where(evidence.c.id == ev)
            ).one()
            if stored_url != item.url:  # raised inside the transaction, so nothing is written
                raise ValueError(f"{ev} is already stored for {stored_url}, not {item.url}")
            # The beat's newest rating of the item as stored; a search hit for a stored article
            # says nothing about it (ADR 0015): never a rating, so it never lowers one
            if self._beat is not None and stored_kind == item.kind:
                conn.execute(
                    dialect.insert(beat_evidence)
                    .values(beat=self._beat, evidence_id=ev, trust=item.trust)
                    .on_conflict_do_update(
                        index_elements=["beat", "evidence_id"], set_={"trust": item.trust}
                    )
                )
            index_evidence(conn, ev, self._beat, _utc(fetched_at) or fetched_at, entities)
        return ev

    def rate(self, evidence_id: str, trust: Trust) -> None:
        """Keep a rating as this beat's own, its newest."""
        if self._beat is None:
            return
        dialect = postgresql if self._engine.dialect.name == "postgresql" else sqlite
        with self._engine.begin() as conn:
            conn.execute(
                dialect.insert(beat_evidence)
                .values(beat=self._beat, evidence_id=evidence_id, trust=trust)
                .on_conflict_do_update(index_elements=["beat", "evidence_id"],
                                       set_={"trust": trust})
            )  # fmt: skip
            index_evidence(conn, evidence_id, self._beat, datetime.now(UTC))  # memory follows

    def get(self, evidence_id: str) -> StoredEvidence | None:
        """With a beat, the item's trust is the beat's rating; one it never rated reads as
        low."""
        query = select(evidence, self._rating()).where(evidence.c.id == evidence_id)
        if self._beat is not None:
            query = query.select_from(self._joined())
        with self._engine.connect() as conn:
            row = conn.execute(query).first()
        if row is None:
            return None
        item = EvidenceItem(
            url=row.url,
            kind=row.kind,
            trust=row.rated,
            text=row.raw_text or "",
            source=row.source,
            title=row.title,
            published_at=_utc(row.published_at),
        )
        return StoredEvidence(row.id, item, _utc(row.fetched_at))

    def _rating(self) -> Any:
        if self._beat is None:  # no beat, no rating: a lead (a missing binding fails safe)
            return literal("low").label("rated")
        # Never another beat's rating: an item this beat never rated is a lead to it
        return func.coalesce(beat_evidence.c.trust, literal("low")).label("rated")

    def _joined(self) -> Any:
        on = and_(beat_evidence.c.evidence_id == evidence.c.id, beat_evidence.c.beat == self._beat)
        return evidence.outerjoin(beat_evidence, on)

    def recent_articles(self, since: datetime, limit: int = 500) -> list[StoredEvidence]:
        """Articles fetched since `since`, newest first (corroboration, ADR 0030)."""
        query = (select(evidence.c.id).where(evidence.c.kind == "article")
                 .where(evidence.c.fetched_at >= _utc(since))
                 .order_by(evidence.c.fetched_at.desc()).limit(limit))  # fmt: skip
        with self._engine.connect() as conn:
            ids = [row.id for row in conn.execute(query)]
        return [e for e in map(self.get, ids) if e is not None]

    def by_url(self, url: str) -> str | None:
        ev = evidence_id(url)
        return ev if self.get(ev) is not None else None


def _clean(text: str) -> str:
    return _CONTROL.sub("", text)[:MAX_TEXT_CHARS]


def _utc(moment: datetime | None) -> datetime | None:
    """Store and return UTC; SQLite hands back naive datetimes, which are UTC here."""
    if moment is None:
        return None
    return moment.astimezone(UTC) if moment.tzinfo else moment.replace(tzinfo=UTC)
