"""What each kept thing is as a memory item (docs/memory.md Part 1; ADR 0075), indexed in the
same transaction as the save that keeps it, so nothing kept goes unindexed; and `reindex`,
which builds the index again from what's stored (after an upgrade, or to repair it).

- A story with copy is kept (a rejected one, a discarded draft, leaves the index; one waiting to
  be written has no copy yet). Its sources are evidence it used: cited, linked to the first
  story still citing them, naming its entities. Cited is worked out from the stories that
  still cite an item, so a rejected or undone story leaves its sources as they were before.
- Research notes, the outline and each perspective question, with their story's beat and
  entities. Saving research again replaces them.
- Every fetched item, cited or not, with what it names when the caller knows (the scout's
  mentions) and the beat's own trust in it.
- Each dated fact, with its kind and entity.
"""

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Connection, Engine, func, select, update

from newsroom_memory.items import MemoryItem, put, remove, remove_story_items
from newsroom_memory.tables import (
    beat_evidence,
    evidence,
    facts,
    memory_items,
    stories,
    story_entities,
    story_research,
    story_sources,
)

KEPT_STATUSES = frozenset({"queued", "approved", "published"})


def index_story(conn: Connection, front: Any, body: str, now: datetime) -> None:
    """A story as it's saved (`front` is its frontmatter): kept with copy, forgotten when
    rejected; its sources marked as evidence it used."""
    if front.status not in KEPT_STATUSES or not body.strip():
        remove(conn, "story", front.id)
    else:
        put(conn, MemoryItem(
            kind="story", ref=front.id, beat=front.beat, title=front.headline,
            text="\n\n".join(t for t in (front.dek, body) if t), as_of=_aware(front.created),
            sourcing=len({s.id for s in front.sources}), story_id=front.id,
            entities=tuple(front.entities),
        ), now)  # fmt: skip
    sources = sorted({s.id for s in front.sources})  # one order: two saves never deadlock
    if front.status in KEPT_STATUSES and body.strip():  # only a story kept with copy cites
        for source in sources:
            index_evidence(conn, source, front.beat, now, front.entities, cited_by=front.id)
    recite(conn, sources)


def recite(conn: Connection, evidence_ids: Iterable[str]) -> None:
    """Whether each item is cited, and by which story first, from the stories kept with copy
    that still cite it: so a rejected, deleted or waiting story's sources, or one a story no
    longer cites, go back to how they were."""
    for evidence_id in sorted(set(evidence_ids)):
        first = conn.execute(
            select(stories.c.id).join(story_sources, story_sources.c.story_id == stories.c.id)
            .where(story_sources.c.evidence_id == evidence_id,
                   stories.c.status.in_(KEPT_STATUSES),
                   func.length(func.trim(stories.c.body)) > 0)
            .order_by(stories.c.created, stories.c.id).limit(1)
        ).scalar()  # fmt: skip
        conn.execute(update(memory_items).where(
            memory_items.c.kind == "evidence", memory_items.c.ref == evidence_id,
        ).values(cited=first is not None, story_id=first))  # fmt: skip


def index_evidence(
    conn: Connection,
    evidence_id: str,
    beat: str | None,
    now: datetime,
    entities: Iterable[str] = (),
    cited_by: str | None = None,
) -> None:
    """A fetched item as stored (its first version), with this beat's trust in it and what it
    names: added to what it named before. `cited_by`: the story that used it. A placeholder a
    story made before anything was fetched is kept with no text: findable by entity, and filled
    in when it's fetched."""
    row = conn.execute(select(evidence).where(evidence.c.id == evidence_id)).first()
    if row is None:
        return
    if row.raw_text is None and row.fetched_at is not None:  # trimmed by retention (ADR 0078)
        remove(conn, "evidence", evidence_id)
        return
    trust = None
    if beat is not None:
        rated = beat_evidence.c
        trust = conn.execute(select(rated.trust).where(
            rated.beat == beat, rated.evidence_id == evidence_id)).scalar()  # fmt: skip
    when = row.published_at or row.fetched_at
    put(conn, MemoryItem(
        kind="evidence", ref=evidence_id, beat=beat, title=row.title or "",
        text=row.raw_text or "", as_of=_aware(when) if when else None, source=row.source,
        trust=trust or ("low" if beat is not None else None), cited=cited_by is not None,
        story_id=cited_by, entities=tuple(entities),
    ), now, merge_entities=True)  # fmt: skip


def index_research(
    conn: Connection,
    story_id: str,
    notes: dict[str, Any] | None,
    outline: dict[str, Any] | None,
    at: datetime,
    now: datetime,
) -> None:
    """A story's research as it's saved, replacing what it had: its notes, outline and each
    perspective question, with the story's beat and entities."""
    beat = conn.execute(select(stories.c.beat).where(stories.c.id == story_id)).scalar()
    linked = story_entities.c
    named = tuple(conn.execute(select(linked.entity_id)
                               .where(linked.story_id == story_id)).scalars())  # fmt: skip
    remove(conn, "notes", story_id)
    remove(conn, "outline", story_id)
    remove_story_items(conn, "question", story_id)

    def keep(kind: Any, ref: str, title: str, text: str) -> None:
        if text.strip():
            put(conn, MemoryItem(kind=kind, ref=ref, beat=beat, title=title, text=text,
                                 as_of=_aware(at), story_id=story_id, entities=named),
                now)  # fmt: skip

    if notes:
        facts_found = [str(t.get("fact", "")) for s in _list(notes.get("sources"))
                       for t in _list(s.get("takeaways"))]  # fmt: skip
        keep("notes", story_id, "Research notes",
             "\n".join([str(notes.get("summary") or ""), *facts_found]))  # fmt: skip
        for n, question in enumerate(_list(notes.get("questions"))):
            title = "Answered question" if question.get("answered") else "Open question"
            keep("question", f"{story_id}#q{n}", title, str(question.get("question") or ""))
    if outline:
        points = [str(p.get("text", "")) for p in _list(outline.get("points"))]
        keep("outline", story_id, "Outline", "\n".join([str(outline.get("lede") or ""), *points]))


def index_fact(conn: Connection, fact_row: Any, now: datetime) -> None:
    """A dated fact, with its kind and the entity it's about. A retracted one is never in
    memory; a superseded one stays as history, Recall reading which is current from the ledger
    (docs/memory.md, Corrections in memory)."""
    if fact_row.retracted:
        remove(conn, "fact", str(fact_row.id))
        return
    put(conn, MemoryItem(
        kind="fact", ref=str(fact_row.id), beat=fact_row.beat, title="", text=fact_row.text,
        as_of=_aware(fact_row.valid_at), claim_kind=fact_row.kind, story_id=fact_row.story_id,
        entities=(fact_row.entity,) if fact_row.entity else (),
    ), now)  # fmt: skip


def reindex(engine: Engine, now: datetime, batch: int = 200) -> dict[str, int]:
    """Build the index again from what's stored: every fetched item, every story (oldest first,
    so each source links to the first story citing it), its research and every fact. A batch at
    a time, so a running newsroom isn't locked out for the whole of it. Safe to run again: each
    is kept once, and what an item named before (the scout's mentions) and its beat of origin
    are kept too. On an emptied index the beat of origin of an item two beats fetched is a best
    guess: which fetched it first isn't stored. How many of each it went over."""
    from newsroom_schema import Story, upgrade_story

    with engine.connect() as conn:
        evidence_ids = list(conn.execute(select(evidence.c.id).order_by(evidence.c.id)).scalars())
        story_ids = list(conn.execute(
            select(stories.c.id).order_by(stories.c.created, stories.c.id)).scalars())  # fmt: skip
        researched = story_research.c.story_id
        research_ids = list(conn.execute(select(researched).order_by(researched)).scalars())
        fact_ids = list(conn.execute(select(facts.c.id).order_by(facts.c.id)).scalars())

    def each(ids: list[Any], step: Any) -> None:
        for start in range(0, len(ids), batch):
            with engine.begin() as conn:
                for one in ids[start : start + batch]:
                    step(conn, one)

    def one_evidence(conn: Connection, evidence_id: str) -> None:
        beats = sorted(conn.execute(select(beat_evidence.c.beat).where(
            beat_evidence.c.evidence_id == evidence_id)).scalars())  # fmt: skip
        index_evidence(conn, evidence_id, beats[0] if beats else None, now)

    def one_story(conn: Connection, story_id: str) -> None:
        row = conn.execute(select(stories.c.frontmatter, stories.c.body)
                           .where(stories.c.id == story_id)).first()  # fmt: skip
        if row is None:  # deleted since it was listed (the pipeline's undo): nothing to keep
            return
        front = Story.model_validate(upgrade_story(row.frontmatter))
        index_story(conn, front, row.body or "", now)

    def one_research(conn: Connection, story_id: str) -> None:
        row = conn.execute(select(story_research)
                           .where(story_research.c.story_id == story_id)).first()  # fmt: skip
        if row is None:
            return
        index_research(conn, story_id, row.notes, row.outline, row.created, now)

    def one_fact(conn: Connection, fact_id: int) -> None:
        row = conn.execute(select(facts).where(facts.c.id == fact_id)).first()
        if row is not None:
            index_fact(conn, row, now)

    each(evidence_ids, one_evidence)
    each(story_ids, one_story)
    each(research_ids, one_research)
    each(fact_ids, one_fact)
    each(evidence_ids, lambda conn, ev: recite(conn, [ev]))
    return {"story": len(story_ids), "research": len(research_ids),
            "evidence": len(evidence_ids), "fact": len(fact_ids)}  # fmt: skip


def _list(value: Any) -> Sequence[dict[str, Any]]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _aware(moment: datetime) -> datetime:
    """SQLite hands back naive datetimes, which are UTC here."""
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)
