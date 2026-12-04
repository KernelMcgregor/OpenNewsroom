"""What each kept thing is as a memory item (docs/memory.md Part 1; ADR 0075), indexed in the
same transaction as the save that keeps it, so nothing kept goes unindexed; and `reindex`,
which builds the index again from what's stored (after an upgrade, or to repair it).

- A story with copy is kept (a rejected one, a discarded draft, leaves the index; one waiting to
  be written has no copy yet). Its sources are evidence it used: cited, linked to it, naming
  its entities.
- Research notes, the outline and each perspective question, with their story's beat and
  entities. Saving research again replaces them.
- Every fetched item, cited or not, with what it names when the caller knows (the scout's
  mentions) and the beat's own trust in it.
- Each dated fact, with its kind and entity.
"""

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Connection, Engine, select

from newsroom_memory.items import MemoryItem, put, remove, remove_story_items
from newsroom_memory.tables import (
    beat_evidence,
    evidence,
    facts,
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
    if front.status == "rejected":
        return
    for source in front.sources:
        index_evidence(conn, source.id, front.beat, now, front.entities, cited_by=front.id)


def index_evidence(
    conn: Connection,
    evidence_id: str,
    beat: str | None,
    now: datetime,
    entities: Iterable[str] = (),
    cited_by: str | None = None,
) -> None:
    """A fetched item as stored (its first version), with this beat's trust in it and what it
    names: added to what it named before. `cited_by`: the story that used it."""
    row = conn.execute(select(evidence).where(evidence.c.id == evidence_id)).first()
    if row is None:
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
    """A dated fact, with its kind and the entity it's about."""
    put(conn, MemoryItem(
        kind="fact", ref=str(fact_row.id), beat=fact_row.beat, title="", text=fact_row.text,
        as_of=_aware(fact_row.valid_at), claim_kind=fact_row.kind, story_id=fact_row.story_id,
        entities=(fact_row.entity,) if fact_row.entity else (),
    ), now)  # fmt: skip


def reindex(engine: Engine, now: datetime) -> dict[str, int]:
    """Build the index again from what's stored: every story, its research, every fetched item
    and every fact. Safe to run again: each is kept once, and what an item named before (the
    scout's mentions) is kept too. How many of each kind it went over."""
    from newsroom_schema import Story, upgrade_story

    counts = {"story": 0, "research": 0, "evidence": 0, "fact": 0}
    with engine.begin() as conn:
        for row in conn.execute(select(stories.c.frontmatter, stories.c.body)).all():
            front = Story.model_validate(upgrade_story(row.frontmatter))
            index_story(conn, front, row.body or "", now)
            counts["story"] += 1
        for row in conn.execute(select(story_research)).all():
            index_research(conn, row.story_id, row.notes, row.outline, row.created, now)
            counts["research"] += 1
        cited = {r.evidence_id for r in conn.execute(select(story_sources.c.evidence_id))}
        for row in conn.execute(select(evidence.c.id)).all():
            if row.id not in cited:  # a cited one was indexed with its story above
                beats = sorted(conn.execute(select(beat_evidence.c.beat).where(
                    beat_evidence.c.evidence_id == row.id)).scalars())  # fmt: skip
                index_evidence(conn, row.id, beats[0] if beats else None, now)
            counts["evidence"] += 1
        for row in conn.execute(select(facts)).all():
            index_fact(conn, row, now)
            counts["fact"] += 1
    return counts


def _list(value: Any) -> Sequence[dict[str, Any]]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _aware(moment: datetime) -> datetime:
    """SQLite hands back naive datetimes, which are UTC here."""
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)
