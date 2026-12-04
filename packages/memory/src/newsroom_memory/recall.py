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

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import Engine, select

from newsroom_memory.entities import EntityIndex
from newsroom_memory.items import ItemKind, MemoryIndex, StoredItem, query_words
from newsroom_memory.tables import beat_evidence, facts

RRF_K = 60  # Cormack et al. 2009
# How much trust weighs, as a factor on the fused score: our own work (no trust label) counts as
# trusted; a low-trust source still comes back, a little lower
TRUST_WEIGHT = {"high": 1.0, "medium": 0.95, "low": 0.85, None: 1.0}
SNIPPET_CHARS = 600
_WIDE = 50  # each list's depth before merging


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
    found_by: tuple[str, ...]  # "keyword", "entities", "keyword+entity"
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
    def __init__(self, engine: Engine) -> None:
        self._engine = engine
        self._index = MemoryIndex(engine)

    def search(
        self,
        query: str,
        now: datetime,
        entities: Sequence[str] = (),
        beat: str | None = None,
        beats: Sequence[str] | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        kinds: Sequence[ItemKind] | None = None,
        names: EntityIndex | None = None,
        limit: int = 10,
    ) -> list[Recalled]:
        """What memory has on `query`, best first. `beat`: the asking beat (whose trust
        decides what only informs); `beats`: only these beats' items. `names`: the beat's
        entity index, to resolve names in the query (aliases too) into entities."""
        if now.tzinfo is None:
            raise ValueError("pass a time with a time zone (UTC), not a naive datetime")
        wanted = list(dict.fromkeys(entities))
        if names is not None:
            wanted += [m.entity_id for m in names.find_mentions(query)
                       if m.entity_id not in wanted]  # fmt: skip
        if not query_words(query) and not wanted:
            return []
        lists: dict[str, list[int]] = {
            "keyword": [h.id for h in self._index.keyword(query, beats=beats, since=since,
                                                           until=until, limit=_WIDE)],
        }  # fmt: skip
        if wanted:
            lists["entities"] = [s.id for s in self._index.with_entities(
                wanted, beats=beats, since=since, until=until, limit=_WIDE)]  # fmt: skip
            lists["keyword+entity"] = [h.id for h in self._index.keyword(
                query, beats=beats, entities=wanted, since=since, until=until,
                limit=_WIDE)]  # fmt: skip
        # Naming every one of two or more entities is the strongest sign there is (an AND of
        # them): that list counts double
        weights = [2.0 if name == "entities" and len(wanted) > 1 else 1.0 for name in lists]
        fused = fuse(list(lists.values()), weights)
        stored = {s.id: s for s in self._index.load(list(fused))}
        if kinds is not None:
            stored = {i: s for i, s in stored.items() if s.item.kind in kinds}
        ratings = self._ratings(beat, [s.item.ref for s in stored.values()
                                       if s.item.kind == "evidence"])  # fmt: skip
        closed = self._closed([s.item.ref for s in stored.values() if s.item.kind == "fact"])
        passages = []
        for item_id, rrf in fused.items():
            if item_id not in stored:
                continue
            s = stored[item_id]
            own = ratings.get(s.item.ref) if s.item.kind == "evidence" else None
            trust = own or s.item.trust
            score = rrf * _recency(s, now) * TRUST_WEIGHT.get(trust, 1.0)
            passages.append(Recalled(
                id=s.id, kind=s.item.kind, ref=s.item.ref, beat=s.item.beat, title=s.item.title,
                snippet=_snippet(s.item.text, query), as_of=s.item.as_of, stored_at=s.stored_at,
                source=s.item.source, trust=trust, sourcing=s.item.sourcing,
                claim_kind=s.item.claim_kind, cited=s.item.cited, story_id=s.item.story_id,
                entities=s.item.entities,
                found_by=tuple(name for name, ids in lists.items() if item_id in ids),
                informs_only=_informs_only(s, beat, own),
                history=s.item.kind == "fact" and s.item.ref in closed, score=score,
            ))  # fmt: skip
        passages.sort(key=lambda p: (-p.score, p.id))
        return passages[:limit]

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
        """Facts a newer one has replaced: history, never current."""
        ids = [int(r) for r in refs if r.isdigit()]
        if not ids:
            return set()
        with self._engine.connect() as conn:
            rows = conn.execute(select(facts.c.id).where(
                facts.c.id.in_(ids), facts.c.expired_at.is_not(None)))  # fmt: skip
            return {str(r.id) for r in rows}


def _informs_only(s: StoredItem, beat: str | None, own: str | None) -> bool:
    """Another beat's item, unless this beat trusts the source itself (evidence it rated medium
    or high). No asking beat: nothing to corroborate, so nothing is held back."""
    if beat is None or s.item.beat in (None, beat):
        return False
    return not (s.item.kind == "evidence" and own in ("high", "medium"))


def _recency(s: StoredItem, now: datetime) -> float:
    """1 for today, falling to about 0.88 at a year and 0.83 at two: old items still come back,
    a little lower (the two-year-old one-source post is the case memory is for)."""
    when = s.item.as_of or s.stored_at
    days = max((now.astimezone(UTC) - when.astimezone(UTC)).days, 0)
    return 0.75 + 0.25 / (1 + days / 365)


def _snippet(text: str, query: str) -> str:
    """The text, or a window of it around the first of the query's words it holds."""
    if len(text) <= SNIPPET_CHARS:
        return text
    lowered = text.lower()
    hits = [i for w in query_words(query) if (i := lowered.find(w)) >= 0]
    start = max(min(hits) - SNIPPET_CHARS // 3, 0) if hits else 0
    window = text[start : start + SNIPPET_CHARS]
    return (
        ("…" if start else "") + window.strip() + ("…" if start + SNIPPET_CHARS < len(text) else "")
    )
