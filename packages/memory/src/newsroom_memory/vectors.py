"""Vectors for what was used (docs/memory.md Part 1, keep everything, embed what was used; Part
2, embeddings are optional; ADR 0076).

What's embedded: stories, research notes, outlines, questions and evidence a story cited, cut
into overlapping chunks. Never uncited evidence (findable by keyword and entity) or a fact
(keyword only). Each vector records the model that made it and its size: a model's vectors are
all one size, and a new model re-embeds an item rather than mixing two models' vectors.

The vector is each backend's own column (migration 0026): a float32 blob compared with
sqlite-vec's `vec_distance_cosine`, or a pgvector `vector` compared with `<=>`. Search is an
exact scan within one model's vectors, filtered as Recall filters (beat, date, kind, current
facts only); an approximate index needs a fixed size per model and waits until an archive
needs it. Nothing here calls a model: the embedder is the caller's.
"""

import hashlib
import math
import struct
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import DateTime, Engine, bindparam, delete, select, text

from newsroom_memory.items import ItemKind, current_facts_sql, filters_sql
from newsroom_memory.tables import memory_items, memory_vectors

CHUNK_CHARS = 1200
OVERLAP_CHARS = 200
MAX_CHUNKS = 20
EMBEDDED_KINDS: tuple[ItemKind, ...] = ("story", "notes", "outline", "question")
_USED = (f"(m.kind IN ({', '.join(repr(k) for k in EMBEDDED_KINDS)}) "
         "OR (m.kind = 'evidence' AND m.cited))")  # fmt: skip


@dataclass(frozen=True)
class Pending:
    """An item that was used and has no vector from this model for its current text."""

    item_id: int
    kind: ItemKind
    chunks: list[str]
    text_hash: str


def chunks(body: str, title: str = "") -> list[str]:
    """The text to embed, cut into chunks of at most CHUNK_CHARS that overlap by about
    OVERLAP_CHARS, on spaces where it can; the title leads the first. At most MAX_CHUNKS."""
    whole = (f"{title}\n\n{body}" if title else body).strip()
    if not whole:
        return []  # nothing to embed
    if len(whole) <= CHUNK_CHARS:
        return [whole]
    parts: list[str] = []
    start = 0
    while start < len(whole) and len(parts) < MAX_CHUNKS:
        end = min(start + CHUNK_CHARS, len(whole))
        if end < len(whole):
            space = whole.rfind(" ", start + CHUNK_CHARS // 2, end)
            end = space if space > 0 else end
        parts.append(whole[start:end].strip())
        if end >= len(whole):
            break
        back = whole.find(" ", max(end - OVERLAP_CHARS, start + 1), end)
        start = back + 1 if back > 0 else end
    return [p for p in parts if p]


def _usable(vectors: Sequence[Sequence[float]]) -> None:
    """Every vector finite and with a direction: a NaN or a vector of zeros can't be compared."""
    for vector in vectors:
        if not all(math.isfinite(x) for x in vector):
            raise ValueError("a vector with a NaN or an infinity can't be compared")
        if not any(vector):
            raise ValueError("a vector of zeros has no direction: nothing to compare it by")


def text_hash(body: str, title: str = "") -> str:
    return hashlib.sha256(f"{title}\n\n{body}".encode()).hexdigest()[:16]


class VectorStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine
        self._postgres = engine.dialect.name == "postgresql"
        self._checked = False

    def pending(self, model: str, limit: int = 100) -> list[Pending]:
        """What was used and waits for this model: never embedded by it, or embedded from text
        that has changed since. Oldest kept first."""
        used = (memory_items.c.kind.in_(EMBEDDED_KINDS)
                | ((memory_items.c.kind == "evidence") & memory_items.c.cited))  # fmt: skip
        done = select(memory_vectors.c.item_id, memory_vectors.c.text_hash).where(
            memory_vectors.c.model == model, memory_vectors.c.chunk == 0)  # fmt: skip
        waiting: list[Pending] = []
        with self._engine.connect() as conn:
            embedded = {r.item_id: r.text_hash for r in conn.execute(done)}
            rows = conn.execute(select(memory_items.c.id, memory_items.c.kind,
                                       memory_items.c.title, memory_items.c.text)
                                .where(used).order_by(memory_items.c.id))  # fmt: skip
            for row in rows:
                current = text_hash(row.text, row.title)
                parts = chunks(row.text, row.title)
                if parts and embedded.get(row.id) != current:  # blank text: nothing to embed
                    waiting.append(Pending(row.id, row.kind, parts, current))
                    if len(waiting) >= limit:
                        break
        return waiting

    def save(
        self,
        item_id: int,
        model: str,
        vectors: Sequence[Sequence[float]],
        hashed: str,
        now: datetime,
    ) -> None:
        """An item's vectors, one per chunk in order, replacing any it had (from any model)."""
        if now.tzinfo is None:
            raise ValueError("pass a time with a time zone (UTC), not a naive datetime")
        sizes = {len(v) for v in vectors}
        if len(sizes) != 1 or 0 in sizes:
            raise ValueError("an item's vectors must all be one size, and not empty")
        dims = sizes.pop()
        _usable(vectors)
        self._ready()
        with self._engine.begin() as conn:
            known = conn.execute(select(memory_vectors.c.dims).where(
                memory_vectors.c.model == model, memory_vectors.c.item_id != item_id
            ).limit(1)).scalar()  # fmt: skip
            if known is not None and known != dims:
                # The same name, a new size (a model updated under its tag, or its size
                # changed): its old vectors are another model's now, and all wait again
                conn.execute(delete(memory_vectors).where(memory_vectors.c.model == model))
            conn.execute(delete(memory_vectors).where(memory_vectors.c.item_id == item_id))
            cast = "CAST(:embedding AS vector)" if self._postgres else ":embedding"
            insert = text(
                "INSERT INTO memory_vectors (item_id, chunk, model, dims, text_hash, "
                f"embedded_at, embedding) VALUES (:item_id, :chunk, :model, :dims, :hash, "
                f":at, {cast})"
            ).bindparams(bindparam("at", type_=DateTime(timezone=True)))
            for chunk, vector in enumerate(vectors):
                conn.execute(insert, {
                    "item_id": item_id, "chunk": chunk, "model": model, "dims": dims,
                    "hash": hashed, "at": now.astimezone(UTC), "embedding": self._bind(vector),
                })  # fmt: skip

    def nearest(
        self,
        vector: Sequence[float],
        model: str,
        limit: int = 50,
        beats: Sequence[str] | None = None,
        kinds: Sequence[ItemKind] | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        current_only: bool = True,
    ) -> list[tuple[int, float]]:
        """Items nearest in meaning (cosine distance, smaller is nearer), each as near as its
        nearest chunk: only this model's vectors, only what's still used, filtered as Recall
        filters."""
        if any(f is not None and not f for f in (beats, kinds)):
            return []
        if not vector or not all(math.isfinite(x) for x in vector) or not any(vector):
            return []  # no direction (a query with no words): nothing is near it
        self._ready()
        where, params = filters_sql(beats, None, since, until, kinds)
        if current_only:
            where += " AND " + current_facts_sql("m")
        distance = ("v.embedding <=> CAST(:q AS vector)" if self._postgres
                    else "vec_distance_cosine(v.embedding, :q)")  # fmt: skip
        sql = (f"SELECT v.item_id, MIN({distance}) AS distance FROM memory_vectors v "
               "JOIN memory_items m ON m.id = v.item_id "
               f"WHERE v.model = :model AND v.dims = :dims AND {_USED}{where} "
               f"GROUP BY v.item_id HAVING MIN({distance}) IS NOT NULL "
               "ORDER BY distance, v.item_id LIMIT :limit")  # fmt: skip
        statement = text(sql)
        for name in ("beats", "kinds"):
            if name in params:
                statement = statement.bindparams(bindparam(name, expanding=True))
        for name in ("since", "until"):
            if name in params:
                statement = statement.bindparams(bindparam(name, type_=DateTime(timezone=True)))
        params |= {"q": self._bind(vector), "model": model, "dims": len(vector), "limit": limit}
        with self._engine.connect() as conn:
            return [(int(r.item_id), float(r.distance)) for r in conn.execute(statement, params)]

    def _ready(self) -> None:
        """sqlite-vec, which SQLite's vectors need, loaded (db.create_engine loads it where the
        Python allows): said plainly when it isn't."""
        if self._postgres or self._checked:
            return
        try:
            with self._engine.connect() as conn:
                conn.execute(text("SELECT vec_version()"))
        except Exception as exc:
            raise RuntimeError(
                "meaning search needs sqlite-vec, which this Python can't load: use a Python "
                "that can load SQLite extensions (uv's own does; ADR 0002)") from exc  # fmt: skip
        self._checked = True

    def models(self) -> dict[str, int]:
        """How many items each model has vectors for."""
        query = (select(memory_vectors.c.model, memory_vectors.c.item_id)
                 .where(memory_vectors.c.chunk == 0))  # fmt: skip
        counts: dict[str, int] = {}
        with self._engine.connect() as conn:
            for row in conn.execute(query):
                counts[row.model] = counts.get(row.model, 0) + 1
        return counts

    def _bind(self, vector: Sequence[float]) -> Any:
        if self._postgres:
            return "[" + ",".join(repr(float(x)) for x in vector) + "]"
        return struct.pack(f"{len(vector)}f", *vector)
