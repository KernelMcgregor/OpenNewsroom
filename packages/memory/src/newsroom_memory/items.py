"""Memory items and the keyword index (docs/memory.md Part 1, What gets kept, Every item carries
a label; ADR 0075).

Everything the newsroom keeps, once each (by kind and its own id): a story, its research notes,
outline and questions, evidence, a dated fact. Each with its labels: when it was said or true
and when we kept it, its source and that beat's trust in it, how many independent sources were
behind it, whether it's a fact, an attributed statement or an opinion, its beat of origin and
its entities. Text is cheap: everything is kept and findable by keyword and entity, cited or
not (embeddings, later, only for what was used).

Keyword search is SQLite's FTS5 (BM25) or Postgres's full-text search (ts_rank_cd), the index
made in migration 0025. A query is only ever words: its letters and digits, joined by OR,
never the engine's own syntax, so a query can't fail or steer the search. No model call.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import (
    Connection,
    DateTime,
    Engine,
    bindparam,
    case,
    delete,
    distinct,
    func,
    or_,
    select,
    text,
)
from sqlalchemy.dialects import postgresql, sqlite

from newsroom_memory.tables import memory_item_entities, memory_items

# imported: past coverage brought in from a feed or folder (ADR 0078), never checked by us
ItemKind = Literal["story", "notes", "outline", "question", "evidence", "fact", "imported"]
MAX_QUERY_WORDS = 64  # a candidate's 600 characters fit (ADR 0077)
# The evidence store's own cap: far under Postgres's 1MB a tsvector may hold
MAX_TEXT_CHARS = 100_000
MAX_TITLE_CHARS = 1_000
# Too common to look for: Postgres's english stop words, left out of every query on both
# backends alike, so both find the same items (FTS5 would match them)
_COMMON = frozenset({
    "i", "me", "my", "myself", "we", "our", "ours", "ourselves", "you", "your", "yours",
    "yourself", "yourselves", "he", "him", "his", "himself", "she", "her", "hers", "herself",
    "it", "its", "itself", "they", "them", "their", "theirs", "themselves", "what", "which",
    "who", "whom", "this", "that", "these", "those", "am", "is", "are", "was", "were", "be",
    "been", "being", "have", "has", "had", "having", "do", "does", "did", "doing", "a", "an",
    "the", "and", "but", "if", "or", "because", "as", "until", "while", "of", "at", "by", "for",
    "with", "about", "against", "between", "into", "through", "during", "before", "after",
    "above", "below", "to", "from", "up", "down", "in", "out", "on", "off", "over", "under",
    "again", "further", "then", "once", "here", "there", "when", "where", "why", "how", "all",
    "any", "both", "each", "few", "more", "most", "other", "some", "such", "no", "nor", "not",
    "only", "own", "same", "so", "than", "too", "very", "s", "t", "can", "will", "just", "don",
    "should", "now",
})  # fmt: skip
_WORD = re.compile(r"[^\W_]+")


# Never a fact a newer one replaced (or retracted): filtered inside the search, before any
# depth cut, so the current version is never crowded out by its own history
def current_facts_sql(table: str) -> str:
    """SQL keeping out facts a newer one replaced (or retracted), for the given table alias."""
    return (f"NOT ({table}.kind = 'fact' AND EXISTS (SELECT 1 FROM facts f "
            f"WHERE CAST(f.id AS VARCHAR) = {table}.ref AND (f.expired_at IS NOT NULL "
            "OR f.superseded_by IS NOT NULL OR f.retracted)))")  # fmt: skip


@dataclass(frozen=True)
class MemoryItem:
    kind: ItemKind
    ref: str  # the kept thing's own id: st_…, ev_…, a fact's id
    beat: str | None  # beat of origin
    title: str
    text: str
    as_of: datetime | None = None  # when it was said or true
    source: str | None = None  # the account or outlet
    trust: str | None = None  # its beat's trust in it when kept
    sourcing: int | None = None  # independent sources behind it when kept ("one source")
    claim_kind: str | None = None  # fact | attributed | opinion
    cited: bool = False  # a story or note used it
    story_id: str | None = None  # the story it belongs to
    entities: tuple[str, ...] = ()


@dataclass(frozen=True)
class StoredItem:
    id: int
    item: MemoryItem
    stored_at: datetime


@dataclass(frozen=True)
class Hit:
    """A keyword match: best first. `score` is the backend's own, comparable only within one
    search; Recall merges by rank, never by score."""

    item: MemoryItem
    id: int
    score: float


class MemoryIndex:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def put(self, new: MemoryItem, now: datetime, merge_entities: bool = False) -> int:
        """Keep an item, or replace what's kept for the same kind and id: see `put`."""
        with self._engine.begin() as conn:
            return put(conn, new, now, merge_entities)

    def remove(self, kind: ItemKind, ref: str) -> bool:
        """Forget an item (a rejected story, say). Whether there was one."""
        with self._engine.begin() as conn:
            return remove(conn, kind, ref)

    def get(self, item_id: int) -> StoredItem | None:
        found = self.load([item_id])
        return found[0] if found else None

    def find(self, kind: ItemKind, ref: str) -> StoredItem | None:
        with self._engine.connect() as conn:
            found = conn.execute(select(memory_items.c.id).where(
                memory_items.c.kind == kind, memory_items.c.ref == ref)).scalar()  # fmt: skip
        return self.get(int(found)) if found is not None else None

    def keyword(
        self,
        query: str,
        beats: Sequence[str] | None = None,
        entities: Sequence[str] | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 50,
        kinds: Sequence[ItemKind] | None = None,
        with_text: bool = True,
        current_only: bool = False,
    ) -> list[Hit]:
        """Items matching any of the query's words, best first: more of them, and in the title,
        count for more (on SQLite rarer words too: BM25; Postgres's ranking has no rarity).
        Filters: beat of origin, any of these entities, when it was said or true (an undated
        item passes no date filter)."""
        words = query_words(query)
        if not words:
            return []
        if any(f is not None and not f for f in (beats, entities, kinds)):
            return []  # filtered to nothing
        where, params = filters_sql(beats, entities, since, until, kinds)
        if current_only:
            where += " AND " + current_facts_sql("m")
        params["limit"] = limit
        if self._engine.dialect.name == "postgresql":
            params["q"] = " | ".join(words)
            sql = ("SELECT m.id, ts_rank_cd('{0.1, 0.1, 0.2, 1.0}', m.search, q) AS score "
                   "FROM memory_items m, to_tsquery('english', :q) q "
                   f"WHERE m.search @@ q{where} "
                   "ORDER BY score DESC, m.id LIMIT :limit")  # fmt: skip
        else:
            params["q"] = " OR ".join(f'"{w}"' for w in words)  # words only: nothing to escape
            sql = ("SELECT m.id, -bm25(memory_fts, 2.0, 1.0) AS score FROM memory_fts "
                   "JOIN memory_items m ON m.id = memory_fts.rowid "
                   f"WHERE memory_fts MATCH :q{where} "
                   "ORDER BY score DESC, m.id LIMIT :limit")  # fmt: skip
        statement = text(sql)
        for name in ("beats", "entities", "kinds"):
            if name in params:
                statement = statement.bindparams(bindparam(name, expanding=True))
        for name in ("since", "until"):  # stored as the table stores them, on both backends
            if name in params:
                statement = statement.bindparams(bindparam(name, type_=DateTime(timezone=True)))
        with self._engine.connect() as conn:
            rows = conn.execute(statement, params).all()
        loaded = {s.id: s for s in self.load([r.id for r in rows], with_text=with_text)}
        return [Hit(loaded[r.id].item, r.id, float(r.score)) for r in rows if r.id in loaded]

    def with_entities(
        self,
        entities: Sequence[str],
        beats: Sequence[str] | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 50,
        kinds: Sequence[ItemKind] | None = None,
        with_text: bool = True,
        current_only: bool = False,
    ) -> list[StoredItem]:
        """Items that name every one of these entities, newest first (as of, then kept): the
        entity links of "anything with both A and B", keyword or not."""
        wanted = sorted(set(entities))
        if not wanted:
            return []
        link = memory_item_entities.c
        having_all = (select(link.item_id).where(link.entity.in_(wanted))
                      .group_by(link.item_id)
                      .having(func.count(distinct(link.entity)) == len(wanted)))  # fmt: skip
        query = select(memory_items.c.id).where(memory_items.c.id.in_(having_all))
        if beats is not None:
            query = query.where(memory_items.c.beat.in_(list(beats)))
        if kinds is not None:
            query = query.where(memory_items.c.kind.in_(list(kinds)))
        if current_only:
            query = query.where(text(current_facts_sql("memory_items")))
        if since is not None:
            _aware(since)
            query = query.where(memory_items.c.as_of >= _utc(since))
        if until is not None:
            _aware(until)
            query = query.where(memory_items.c.as_of < _utc(until))
        query = query.order_by(memory_items.c.as_of.desc().nulls_last(),
                               memory_items.c.stored_at.desc(),
                               memory_items.c.id.desc()).limit(limit)  # fmt: skip
        with self._engine.connect() as conn:
            ids = [int(r.id) for r in conn.execute(query)]
        loaded = {s.id: s for s in self.load(ids, with_text=with_text)}
        return [loaded[i] for i in ids if i in loaded]

    def load(self, ids: Sequence[int], with_text: bool = True) -> list[StoredItem]:
        """These items, in this order (any not found left out). `with_text=False`: their labels
        only, the text left empty (cheap, for ranking many)."""
        if not ids:
            return []
        columns = [c for c in memory_items.c if with_text or c.name != "text"]
        with self._engine.connect() as conn:
            rows = conn.execute(select(*columns).where(memory_items.c.id.in_(list(ids))))
            items = {r.id: r for r in rows}
            named: dict[int, list[str]] = {}
            for link in conn.execute(select(memory_item_entities).where(
                    memory_item_entities.c.item_id.in_(list(ids)))):  # fmt: skip
                named.setdefault(link.item_id, []).append(link.entity)
        return [_stored(items[i], tuple(sorted(named.get(i, [])))) for i in ids if i in items]


def put(conn: Connection, new: MemoryItem, now: datetime, merge_entities: bool = False) -> int:
    """Keep an item, or replace what's kept for the same kind and id (its text, labels and
    entities), in the caller's transaction: the index follows. Its beat of origin, once set,
    stays, and so do that beat's source, trust and sourcing when another beat puts it; once
    cited, it stays cited, and linked to its first story; an as-of or claim kind is never
    cleared; when it was first kept stays. `merge_entities` adds to what it names rather than
    replacing it (evidence: each story citing it, each beat fetching it, adds its own). Text
    past MAX_TEXT_CHARS isn't kept. Nothing is written when nothing would change: a re-save on
    a hot path (a story moving queued to published, a URL fetched again) costs one read."""
    _aware(now, *([new.as_of] if new.as_of else []))
    unchanged = _unchanged(conn, new, merge_entities)
    if unchanged is not None:
        return unchanged
    dialect = postgresql if conn.dialect.name == "postgresql" else sqlite
    values = {
        "kind": new.kind, "ref": new.ref, "beat": new.beat,
        "title": new.title[:MAX_TITLE_CHARS],
        "text": new.text[:MAX_TEXT_CHARS], "as_of": _utc(new.as_of), "stored_at": _utc(now),
        "source": new.source, "trust": new.trust, "sourcing": new.sourcing,
        "claim_kind": new.claim_kind, "cited": new.cited, "story_id": new.story_id,
    }  # fmt: skip
    insert = dialect.insert(memory_items).values(**values)
    changed: dict[str, Any] = {k: v for k, v in values.items()
                               if k not in ("kind", "ref", "stored_at")}  # fmt: skip
    # Its beat of origin stays, and with it that beat's labels: another beat putting the same
    # item (evidence is shared by URL) never takes it over (ADR 0073)
    mine = or_(memory_items.c.beat.is_(None), memory_items.c.beat == insert.excluded.beat)
    changed["beat"] = func.coalesce(memory_items.c.beat, insert.excluded.beat)
    for label in ("source", "trust", "sourcing"):
        changed[label] = case((mine, insert.excluded[label]), else_=memory_items.c[label])
    # Once used, always used: a later fetch never makes it uncited, nor unlinks the story that
    # used it, nor forgets when it was said or what kind of claim it is
    changed["cited"] = or_(memory_items.c.cited, insert.excluded.cited)
    changed["story_id"] = func.coalesce(memory_items.c.story_id, insert.excluded.story_id)
    for kept in ("as_of", "claim_kind"):
        changed[kept] = func.coalesce(insert.excluded[kept], memory_items.c[kept])
    item_id = int(conn.execute(
        insert.on_conflict_do_update(index_elements=["kind", "ref"], set_=changed)
        .returning(memory_items.c.id)
    ).scalar_one())  # fmt: skip
    link = memory_item_entities.c
    named = set(new.entities)
    if merge_entities:
        named |= set(conn.execute(select(link.entity).where(link.item_id == item_id)).scalars())
    conn.execute(delete(memory_item_entities).where(link.item_id == item_id))
    if named:
        conn.execute(memory_item_entities.insert(),
                     [{"item_id": item_id, "entity": e} for e in sorted(named)])  # fmt: skip
    return item_id


def _unchanged(conn: Connection, new: MemoryItem, merge_entities: bool) -> int | None:
    """The stored item's id when putting `new` would change nothing (by `put`'s own rules)."""
    old = conn.execute(select(memory_items).where(
        memory_items.c.kind == new.kind, memory_items.c.ref == new.ref)).first()  # fmt: skip
    if old is None:
        return None
    link = memory_item_entities.c
    named = set(conn.execute(select(link.entity).where(link.item_id == old.id)).scalars())
    mine = old.beat is None or old.beat == new.beat
    after = {
        "beat": old.beat or new.beat,
        "title": new.title[:MAX_TITLE_CHARS], "text": new.text[:MAX_TEXT_CHARS],
        "source": new.source if mine else old.source,
        "trust": new.trust if mine else old.trust,
        "sourcing": new.sourcing if mine else old.sourcing,
        "cited": bool(old.cited) or new.cited, "story_id": old.story_id or new.story_id,
        "as_of": _utc(new.as_of) if new.as_of else _from_db(old.as_of),
        "claim_kind": new.claim_kind or old.claim_kind,
        "entities": named | set(new.entities) if merge_entities else set(new.entities),
    }  # fmt: skip
    before = {k: getattr(old, k) for k in after if k not in ("entities", "as_of", "cited")}
    before |= {"entities": named, "as_of": _from_db(old.as_of), "cited": bool(old.cited)}
    return int(old.id) if after == before else None


def remove(conn: Connection, kind: ItemKind, ref: str) -> bool:
    """Forget an item, in the caller's transaction. Whether there was one."""
    found = conn.execute(select(memory_items.c.id).where(
        memory_items.c.kind == kind, memory_items.c.ref == ref)).scalar()  # fmt: skip
    if found is None:
        return False
    conn.execute(delete(memory_item_entities).where(memory_item_entities.c.item_id == found))
    conn.execute(delete(memory_items).where(memory_items.c.id == found))
    return True


def remove_story_items(conn: Connection, kind: ItemKind, story_id: str) -> None:
    """Forget every item of this kind belonging to a story (its questions, before new ones)."""
    ids = list(conn.execute(select(memory_items.c.id).where(
        memory_items.c.kind == kind, memory_items.c.story_id == story_id)).scalars())  # fmt: skip
    if ids:
        conn.execute(delete(memory_item_entities)
                     .where(memory_item_entities.c.item_id.in_(ids)))  # fmt: skip
        conn.execute(delete(memory_items).where(memory_items.c.id.in_(ids)))


def content_words(text: str) -> set[str]:
    """Every uncommon word in `text`, lower case, uncapped (query_words caps a query's)."""
    return {w for w in _WORD.findall(text.lower()) if w not in _COMMON}


def query_words(query: str) -> list[str]:
    """The query's words, lower case, without the most common ones: letters and digits only,
    so nothing in a query is ever the engine's syntax."""
    # lower(), not casefold(): neither index folds "ß" to "ss", so neither may the query
    words = [w for w in _WORD.findall(query.lower()) if w not in _COMMON]
    return list(dict.fromkeys(words))[:MAX_QUERY_WORDS]


def filters_sql(
    beats: Sequence[str] | None,
    entities: Sequence[str] | None,
    since: datetime | None,
    until: datetime | None,
    kinds: Sequence[str] | None = None,
) -> tuple[str, dict[str, Any]]:
    where, params = "", dict[str, Any]()
    if kinds is not None:
        where += " AND m.kind IN :kinds"
        params["kinds"] = list(kinds)
    if beats is not None:
        where += " AND m.beat IN :beats"
        params["beats"] = list(beats)
    if entities is not None:
        where += (" AND EXISTS (SELECT 1 FROM memory_item_entities e "
                  "WHERE e.item_id = m.id AND e.entity IN :entities)")  # fmt: skip
        params["entities"] = list(entities)
    if since is not None:
        _aware(since)
        where += " AND m.as_of >= :since"
        params["since"] = _utc(since)
    if until is not None:
        _aware(until)
        where += " AND m.as_of < :until"
        params["until"] = _utc(until)
    return where, params


def _stored(r: Any, entities: tuple[str, ...]) -> StoredItem:
    item = MemoryItem(
        kind=r.kind, ref=r.ref, beat=r.beat, title=r.title, text=getattr(r, "text", ""),
        as_of=_from_db(r.as_of), source=r.source, trust=r.trust, sourcing=r.sourcing,
        claim_kind=r.claim_kind, cited=bool(r.cited), story_id=r.story_id, entities=entities,
    )  # fmt: skip
    stored = _from_db(r.stored_at)
    assert stored is not None
    return StoredItem(int(r.id), item, stored)


def _aware(*moments: datetime) -> None:
    if any(m.tzinfo is None for m in moments):
        raise ValueError("pass times with a time zone (UTC), not naive datetimes")


def _utc(moment: datetime | None) -> datetime | None:
    return moment.astimezone(UTC) if moment is not None else None


def _from_db(moment: datetime | None) -> datetime | None:
    """SQLite hands back naive datetimes, which are UTC here."""
    if moment is None:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)
