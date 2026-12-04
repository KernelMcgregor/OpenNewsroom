"""The story ledger: every story the newsroom has written, with its links (spec: Newsroom
memory). Saving a story replaces its previous version and link rows in one transaction.

Threads, entities and evidence are shared across stories. The first story to mention one
creates its row; later stories must agree with it (same beat; same url and kind) or the save
is refused. A source's trust is its beat's (ADR 0073), recorded by each story as written.

The ledger records whatever story it is given. Which status changes are allowed (a published
story never going back to draft, say) is the pipeline's state machine, not the ledger.
"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Connection, Engine, Table, delete, insert, select, update
from sqlalchemy.dialects import postgresql, sqlite

from newsroom_memory.indexing import index_story, recite
from newsroom_memory.items import remove, remove_story_items
from newsroom_memory.tables import (
    beat_evidence,
    claims,
    entities,
    evidence,
    stories,
    story_entities,
    story_related,
    story_research,
    story_sources,
    threads,
)
from newsroom_schema import Story, upgrade_story


class LedgerError(ValueError):
    """A story conflicts with itself or with what the ledger already holds."""


@dataclass(frozen=True)
class StoredStory:
    frontmatter: Story
    body: str


class StoryLedger:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def save(self, story: Story, body: str, expect_status: str | None = None) -> None:
        """Save the story's row and its links. With `expect_status`, only if the stored row
        still has that status, checked and changed in the same transaction: two writers of a
        waiting story can't both win (ADRs 0045, 0046)."""
        _check_no_repeats(story)
        if story.author != "human" and any(not claim.via for claim in story.claims):
            # Only a person's claims go unsourced (ADR 0046); the schema says so, and so does
            # the ledger, whatever path the story came by.
            raise LedgerError(f"{story.id}: an agent's claim needs at least one source")
        with self._engine.begin() as conn:
            if expect_status is not None:
                moved = conn.execute(
                    update(stories)
                    .where(stories.c.id == story.id, stories.c.status == expect_status)
                    .values(status=story.status)
                )
                if moved.rowcount != 1:
                    raise LedgerError(f"{story.id} is no longer {expect_status}")
            if story.thread:
                _ensure(conn, threads, {"id": story.thread, "beat": story.beat}, ["beat"])
            for entity_id in story.entities:
                _ensure(conn, entities, {"id": entity_id, "kind": entity_id.split("/", 1)[0]}, [])
            for s in story.sources:
                row = {"id": s.id, "url": s.url, "kind": s.kind, "trust": s.trust}
                # Trust is the beat's, and can change with its sources (issue #22, ADR 0073):
                # a story records the trust it was written with; the stored row's url and kind
                # never change. Only a row this save creates (a source never fetched) takes the
                # story's rating for its beat: a story never vouches for what was fetched.
                # Two saves racing on a new source can both see it unknown: harmless, the rating
                # insert is per (beat, item) and does nothing on conflict.
                known = conn.execute(select(evidence.c.id).where(evidence.c.id == s.id)).first()
                _ensure(conn, evidence, row, ["url", "kind"])
                if known is None:
                    rated = {"beat": story.beat, "evidence_id": s.id, "trust": s.trust}
                    conn.execute(_dialect(conn).insert(beat_evidence).values(**rated)
                                 .on_conflict_do_nothing())  # fmt: skip
            values: dict[str, Any] = {
                "beat": story.beat,
                "type": story.type,
                "status": story.status,
                "headline": story.headline,
                # SQLite drops offsets, so store the UTC instant on both backends.
                "created": story.created.astimezone(UTC),
                "thread_id": story.thread,
                "frontmatter": story.model_dump(mode="json", exclude_none=True),
                "body": body,
            }
            conn.execute(
                _dialect(conn)
                .insert(stories)
                .values(id=story.id, **values)
                .on_conflict_do_update(index_elements=["id"], set_=values)
            )
            cited = story_sources.c
            had = list(conn.execute(select(cited.evidence_id)
                                    .where(cited.story_id == story.id)).scalars())  # fmt: skip
            for table in (story_entities, story_sources, claims, story_related):
                conn.execute(delete(table).where(table.c.story_id == story.id))
            _insert_links(conn, story)
            index_story(conn, story, body, datetime.now(UTC))  # in memory, as kept (ADR 0075)
            recite(conn, had)  # a source it no longer cites goes back to how it was

    def delete(self, story_id: str) -> None:
        """Remove a story and its link rows (to undo a save that couldn't complete)."""
        with self._engine.begin() as conn:
            used = story_sources.c
            cited = list(conn.execute(select(used.evidence_id)
                                      .where(used.story_id == story_id)).scalars())  # fmt: skip
            for table in (story_entities, story_sources, claims, story_related, story_research):
                conn.execute(delete(table).where(table.c.story_id == story_id))
            conn.execute(delete(stories).where(stories.c.id == story_id))
            for kind in ("story", "notes", "outline"):
                remove(conn, kind, story_id)
            remove_story_items(conn, "question", story_id)
            recite(conn, cited)  # its sources, as they were before it

    def get(self, story_id: str) -> StoredStory | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(stories.c.frontmatter, stories.c.body).where(stories.c.id == story_id)
            ).first()
        if row is None:
            return None
        return StoredStory(frontmatter=_story(row.frontmatter), body=row.body)

    def recent(
        self, statuses: Iterable[str] | None = None, beat: str | None = None, limit: int = 100
    ) -> list[StoredStory]:
        """The newest stories first, optionally only those with these statuses or this beat."""
        query = select(stories.c.frontmatter, stories.c.body).order_by(stories.c.created.desc())
        if statuses is not None:
            query = query.where(stories.c.status.in_(list(statuses)))
        if beat is not None:
            query = query.where(stories.c.beat == beat)
        with self._engine.connect() as conn:
            rows = conn.execute(query.limit(limit)).all()
        return [StoredStory(_story(r.frontmatter), r.body) for r in rows]

    def ids_with_status(self, status: str) -> list[str]:
        """Ids of stories with a status, oldest first."""
        with self._engine.connect() as conn:
            return list(
                conn.scalars(
                    select(stories.c.id)
                    .where(stories.c.status == status)
                    .order_by(stories.c.created)
                )
            )

    def stories_for_entity(self, entity_id: str) -> list[str]:
        """Ids of stories that mention an entity, oldest id first."""
        with self._engine.connect() as conn:
            return list(
                conn.scalars(
                    select(story_entities.c.story_id)
                    .where(story_entities.c.entity_id == entity_id)
                    .order_by(story_entities.c.story_id)
                )
            )


def _story(frontmatter: dict[str, Any]) -> Story:
    """A stored story, upgraded first if it was saved in an older format (ADR 0038)."""
    return Story.model_validate(upgrade_story(frontmatter))


def _check_no_repeats(story: Story) -> None:
    # The JSON Schema forbids these, but a Story built in code skips it; the link tables can't
    # hold repeats.
    for field, ids in (
        ("entities", story.entities),
        ("related", story.related or []),
        ("sources", [s.id for s in story.sources]),
    ):
        repeated = sorted(i for i, n in Counter(ids).items() if n > 1)
        if repeated:
            raise LedgerError(f"{field} repeats {', '.join(repeated)}")


def _ensure(conn: Connection, table: Table, row: dict[str, Any], must_match: list[str]) -> None:
    """Insert a shared row if it's missing (safe under concurrent saves), then check that
    the stored row agrees with this story on the must_match columns."""
    conn.execute(
        _dialect(conn).insert(table).values(**row).on_conflict_do_nothing(index_elements=["id"])
    )
    if not must_match:
        return
    stored = conn.execute(
        select(*(table.c[col] for col in must_match)).where(table.c.id == row["id"])
    ).one()
    expected = tuple(row[col] for col in must_match)
    if tuple(stored) != expected:
        raise LedgerError(
            f"{row['id']} is already stored with {dict(zip(must_match, stored, strict=True))}, "
            f"not {dict(zip(must_match, expected, strict=True))}"
        )


def _dialect(conn: Connection) -> Any:
    """The dialect module whose insert() supports ON CONFLICT (both do, with the same API)."""
    return postgresql if conn.dialect.name == "postgresql" else sqlite


def _insert_links(conn: Connection, story: Story) -> None:
    links: list[tuple[Table, list[dict[str, Any]]]] = [
        (story_entities, [{"entity_id": e} for e in story.entities]),
        (
            story_sources,
            [{"evidence_id": s.id, "position": i} for i, s in enumerate(story.sources)],
        ),
        (
            claims,
            [
                {"position": i, "text": c.text, "verdict": c.verdict, "via": c.via}
                for i, c in enumerate(story.claims)
            ],
        ),
        (
            story_related,
            [{"related_id": r, "position": i} for i, r in enumerate(story.related or [])],
        ),
    ]
    for table, rows in links:
        if rows:
            conn.execute(insert(table), [{"story_id": story.id, **row} for row in rows])
