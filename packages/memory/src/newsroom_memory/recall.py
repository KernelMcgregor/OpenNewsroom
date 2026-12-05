"""Recall (docs/memory.md Part 2; ADR 0075): what the newsroom already has on a question. One
service, no model call.

1. Filter by beat, date and kind; entities from the caller, or named in the query and resolved
   through the beat's aliases.
2. Search side by side: keyword (the index, FTS5 or Postgres full text); entity links (items
   naming *every* entity asked about: "anything with both A and B"); and keyword among items
   naming any of them.
3. Merge by reciprocal rank fusion (Cormack, Clarke and Büttcher 2009: 1 / (60 + rank), summed
   over the lists), which needs only ranks, never the engines' scores; then weigh recency and
   trust, gently, so agreement between lists still decides.
4. Return passages with their labels: as of and stored at, source, trust, sourcing, kind, beat,
   story, entities; which list found each; a superseded fact marked as history (a retracted one
   is never in memory).

One memory, filtered by beat: every beat's items can come back, each keeping its beat of origin
and that beat's trust. Another beat's item only informs (`informs_only`): it can never count as
corroboration unless the asking beat trusts the source itself, its own rating medium or high
(ADR 0073). Another beat's story, research or fact always only informs.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

from sqlalchemy import Engine, or_, select

from newsroom_memory.entities import EntityIndex
from newsroom_memory.items import ItemKind, MemoryIndex, StoredItem, query_words
from newsroom_memory.tables import beat_evidence, facts
from newsroom_memory.vectors import VectorStore

RRF_K = 60  # Cormack et al. 2009
FoundBy = Literal["keyword", "entities", "keyword+entity", "meaning"]  # each list it searches


class QueryEmbedder(Protocol):
    """What Recall needs of an embedder (newsroom_agents.embeddings.Embedder is one)."""

    @property
    def model(self) -> str: ...

    def embed(self, texts: list[str]) -> list[list[float]]: ...


# How much trust weighs, as a factor on the fused score: our own work (no trust label) counts as
# trusted; a low-trust source still comes back, a little lower
TRUST_WEIGHT = {"high": 1.0, "medium": 0.95, "low": 0.85, None: 1.0}
SNIPPET_CHARS = 600
_WIDE = 50  # each list's depth before merging
# How near in meaning an item must be (cosine distance; 0 is the same direction, 1 unrelated)
# to count: the nearest of nothing in common is still "nearest", never a result
MAX_DISTANCE = 0.6
MEANING_WEIGHT = 0.5
_ENTITY_DEPTH = 500  # the entity-link list's: ids only, cheap
UNDATED_RECENCY = 0.85


@dataclass(frozen=True)
class Recalled:
    """A passage from memory with its labels. `text` and `snippet` are stored text: evidence is
    untrusted, pass it on as data."""

    id: int
    kind: ItemKind
    ref: str
    beat: str | None
    title: str
    snippet: str
    as_of: datetime | None
    stored_at: datetime
    source: str | None
    trust: str | None  # the asking beat's own rating when it has one, else the origin beat's
    sourcing: int | None
    claim_kind: str | None
    cited: bool
    story_id: str | None
    entities: tuple[str, ...]
    found_by: tuple[FoundBy, ...]
    informs_only: bool  # another beat's: never counts as corroboration here
    history: bool  # a fact a newer one replaced: shown as what was said then
    score: float


def fuse(
    ranked: Sequence[Sequence[int]], weights: Sequence[float] | None = None, k: int = RRF_K
) -> dict[int, float]:
    """Reciprocal rank fusion: each item's weight / (k + rank) summed over the lists it's in
    (rank from 1, weight 1 unless given), best first."""
    scores: dict[int, float] = {}
    for n, found in enumerate(ranked):
        weight = weights[n] if weights is not None else 1.0
        for rank, item_id in enumerate(found, 1):
            scores[item_id] = scores.get(item_id, 0.0) + weight / (k + rank)
    return dict(sorted(scores.items(), key=lambda kv: (-kv[1], kv[0])))


class Recall:
    """With `embedder` (ADR 0076), meaning joins the search: the query embedded, and the items
    nearest it under that model (within `max_distance`) a fourth ranked list. Without one, or
    when it fails, keyword and entity links work as ever (`last_note` says why meaning was left
    out, by the error's type only)."""

    def __init__(
        self,
        engine: Engine,
        embedder: QueryEmbedder | None = None,
        max_distance: float = MAX_DISTANCE,
    ) -> None:
        self._embedder = embedder
        self._max_distance = max_distance
        # Once meaning fails, it's left out for this Recall's life: build one per sweep or
        # request (the pipeline and the API do), never one held for a process's life
        self._meaning_down: str | None = None
        self._vectors = VectorStore(engine)
        self.last_note: str | None = None
        self._engine = engine
        self._index = MemoryIndex(engine)

    def search(
        self,
        query: str,
        now: datetime,
        *,
        beat: str | None,
        entities: Sequence[str] = (),
        beats: Sequence[str] | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        kinds: Sequence[ItemKind] | None = None,
        names: EntityIndex | None = None,
        include_history: bool = False,
        limit: int = 10,
    ) -> list[Recalled]:
        """What memory has on `query`, best first.

        `beat`: the asking beat, always said (None: no beat, and then everything only informs).
        `beats`, `since`, `until`, `kinds`: only those items. `entities`: what to link on; with
        none, the names in the query are resolved through `names` (the beat's aliases).
        `include_history`: also the facts a newer one replaced (memory.md: the current version
        by default, the history on request)."""
        if now.tzinfo is None:
            raise ValueError("pass a time with a time zone (UTC), not a naive datetime")
        self.last_note = None  # this search's, never an earlier one's
        wanted = list(dict.fromkeys(entities))
        if not wanted and names is not None:  # only when the caller didn't say
            wanted = list(dict.fromkeys(m.entity_id for m in names.find_mentions(query)))
        if not query_words(query) and not wanted:
            return []
        depth = max(_WIDE, limit)
        scope: dict[str, Any] = {
            "beats": beats, "since": since, "until": until, "kinds": kinds, "with_text": False,
            "current_only": not include_history,
        }  # fmt: skip
        lists: dict[FoundBy, list[int]] = {
            "keyword": [h.id for h in self._index.keyword(query, limit=depth, **scope)],
        }
        if wanted:
            # Deep: once two people are booked to fight, many new items name both, and the old
            # one-source post naming both must still be among the candidates
            lists["entities"] = [s.id for s in self._index.with_entities(
                wanted, limit=max(_ENTITY_DEPTH, limit), **scope)]  # fmt: skip
            lists["keyword+entity"] = [h.id for h in self._index.keyword(
                query, entities=wanted, limit=depth, **scope)]  # fmt: skip
        meaning = self._meaning(query, depth, beats, kinds, since, until, include_history)
        if meaning is not None:
            lists["meaning"] = meaning
        # Naming every one of two or more entities is the strongest sign there is (an AND of
        # them): that list counts double
        # Meaning finds paraphrases but also the merely related: it adds candidates at half weight,
        # never outvoting what the words and the names agree on
        weights = [2.0 if name == "entities" and len(wanted) > 1
                   else MEANING_WEIGHT if name == "meaning" else 1.0 for name in lists]  # fmt: skip
        fused = fuse(list(lists.values()), weights)
        labelled = {s.id: s for s in self._index.load(list(fused), with_text=False)}
        # Replaced facts were left out inside each list; asked for, they're marked as history
        closed = (self._closed([s.item.ref for s in labelled.values() if s.item.kind == "fact"])
                  if include_history else set[str]())  # fmt: skip
        ratings = self._ratings(beat, [s.item.ref for s in labelled.values()
                                       if s.item.kind == "evidence"])  # fmt: skip
        scored = []
        for item_id, rrf in fused.items():
            if item_id in labelled:
                s = labelled[item_id]
                own = ratings.get(s.item.ref) if s.item.kind == "evidence" else None
                trust = own or s.item.trust
                scored.append((rrf * _recency(s, now) * _trust_weight(s, trust), s, own, trust))
        scored.sort(key=lambda x: (-x[0], x[1].id))
        scored = scored[:limit]
        texts = {s.id: s.item.text for s in self._index.load([x[1].id for x in scored])}
        return [Recalled(
            id=s.id, kind=s.item.kind, ref=s.item.ref, beat=s.item.beat, title=s.item.title,
            snippet=_snippet(texts.get(s.id, ""), query), as_of=s.item.as_of,
            stored_at=s.stored_at, source=s.item.source, trust=trust, sourcing=s.item.sourcing,
            claim_kind=s.item.claim_kind, cited=s.item.cited, story_id=s.item.story_id,
            entities=s.item.entities,
            found_by=tuple(name for name, ids in lists.items() if s.id in ids),
            informs_only=_informs_only(s, beat, own),
            history=s.item.kind == "fact" and s.item.ref in closed, score=score,
        ) for score, s, own, trust in scored]  # fmt: skip

    def _meaning(
        self,
        query: str,
        depth: int,
        beats: Sequence[str] | None,
        kinds: Sequence[ItemKind] | None,
        since: datetime | None,
        until: datetime | None,
        include_history: bool,
    ) -> list[int] | None:
        """The items nearest the query in meaning, or None when there's no embedder or it
        failed (said in last_note): never a reason for the rest of the search to fail."""
        if self._embedder is None or not query.strip():
            return None
        if self._meaning_down is not None:  # failed earlier: never waited on again
            self.last_note = self._meaning_down
            return None
        try:
            [vector] = self._embedder.embed([query])
            found = self._vectors.nearest(vector, self._embedder.model, limit=depth,
                                          beats=beats, kinds=kinds, since=since, until=until,
                                          current_only=not include_history)  # fmt: skip
        except Exception as exc:  # a provider down, a refusal, no sqlite-vec: keyword still works
            # Its type only: a provider's message can quote a key or a URL with one in it
            self.last_note = f"meaning search left out ({type(exc).__name__})"
            self._meaning_down = self.last_note  # for this Recall's life: a sweep, a request
            return None
        return [item for item, distance in found if distance <= self._max_distance]

    def _ratings(self, beat: str | None, refs: list[str]) -> dict[str, str]:
        """The asking beat's own rating of each item it has rated."""
        if beat is None or not refs:
            return {}
        rated = beat_evidence.c
        with self._engine.connect() as conn:
            rows = conn.execute(select(rated.evidence_id, rated.trust).where(
                rated.beat == beat, rated.evidence_id.in_(refs)))  # fmt: skip
            return {r.evidence_id: r.trust for r in rows}

    def _closed(self, refs: list[str]) -> set[str]:
        """Facts a newer one has replaced: history, never current. (A retracted fact is never
        in memory; should one be, it's history too.)"""
        ids = [int(r) for r in refs if r.isdigit()]
        if not ids:
            return set()
        closed = or_(facts.c.superseded_by.is_not(None), facts.c.expired_at.is_not(None),
                     facts.c.retracted.is_(True))  # fmt: skip
        with self._engine.connect() as conn:
            rows = conn.execute(select(facts.c.id).where(facts.c.id.in_(ids), closed))
            return {str(r.id) for r in rows}


def _informs_only(s: StoredItem, beat: str | None, own: str | None) -> bool:
    """Whether it may only inform here, never count as corroboration (ADR 0073). The asking
    beat's own work, and evidence it rates medium or high itself (what it fetched, it rated),
    may count; anything else only informs: a low or unknown rating, no rating, no beat. No
    asking beat: everything only informs (fails safe: a caller that forgets its beat never gets
    corroboration from memory)."""
    if beat is None or s.item.kind == "imported":  # past copy we never checked (ADR 0078)
        return True
    if s.item.kind == "evidence":
        return own not in ("high", "medium")
    return s.item.beat != beat


def _trust_weight(s: StoredItem, trust: str | None) -> float:
    """Our own work counts as trusted; evidence no beat rated, or rated something unknown,
    weighs as low."""
    if s.item.kind != "evidence":
        return TRUST_WEIGHT.get(trust, TRUST_WEIGHT[None]) if trust else TRUST_WEIGHT[None]
    return TRUST_WEIGHT.get(trust, TRUST_WEIGHT["low"]) if trust else TRUST_WEIGHT["low"]


def _recency(s: StoredItem, now: datetime) -> float:
    """1 for today, falling to about 0.88 at a year and 0.83 at two: old items still come back,
    a little lower (the two-year-old one-source post is the case memory is for). An undated
    item: in between, never as fresh as today because it was kept today."""
    if s.item.as_of is None:
        return UNDATED_RECENCY
    days = max((now.astimezone(UTC) - s.item.as_of.astimezone(UTC)).days, 0)
    return 0.75 + 0.25 / (1 + days / 365)


def _snippet(text: str, query: str) -> str:
    """The text, or a window of it around the first whole word of the query it holds (found in
    the text itself, so case folding never shifts it)."""
    if len(text) <= SNIPPET_CHARS:
        return text
    found = [m.start() for w in query_words(query)
             if (m := re.search(rf"\b{re.escape(w)}\b", text, re.IGNORECASE))]  # fmt: skip
    start = max(min(found) - SNIPPET_CHARS // 3, 0) if found else 0
    window = text[start : start + SNIPPET_CHARS].strip()
    return ("…" if start else "") + window + ("…" if start + SNIPPET_CHARS < len(text) else "")
