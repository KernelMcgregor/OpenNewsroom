"""The story ledger: save, reload, replace, link tables, evidence integrity."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine, func, insert, select, update
from sqlalchemy.exc import IntegrityError

from newsroom_memory.db import migrate
from newsroom_memory.ledger import LedgerError, StoredStory, StoryLedger
from newsroom_memory.tables import claims, evidence, stories, story_entities
from newsroom_schema import Story

MakeStory = Callable[..., tuple[Story, str]]

OTHER_ID = "st_01JE0000000000000000000000"


@pytest.fixture
def ledger(engine: Engine) -> Iterator[StoryLedger]:
    migrate(engine)
    yield StoryLedger(engine)


def _count(engine: Engine, table: object) -> int:
    with engine.connect() as conn:
        return int(conn.execute(select(func.count()).select_from(table)).scalar_one())  # type: ignore[arg-type]


def test_saved_story_reloads_identically(ledger: StoryLedger, make_story: MakeStory) -> None:
    story, body = make_story()
    ledger.save(story, body)
    assert ledger.get(story.id) == StoredStory(frontmatter=story, body=body)


def test_a_story_stored_in_version_1_loads_without_its_disclosure(
    ledger: StoryLedger, make_story: MakeStory, engine: Engine
) -> None:
    story, body = make_story()
    ledger.save(story, body)
    old = {**story.model_dump(mode="json", exclude_none=True), "schema_version": 1,
           "ai_disclosure": "Researched and drafted with AI agents."}  # fmt: skip
    with engine.begin() as conn:
        conn.execute(update(stories).where(stories.c.id == story.id).values(frontmatter=old))
    assert ledger.get(story.id) == StoredStory(frontmatter=story, body=body)  # ADR 0038
    assert ledger.recent()[0].frontmatter == story
    ledger.save(story, body)  # the next save writes version 2
    with engine.connect() as conn:
        query = select(stories.c.frontmatter).where(stories.c.id == story.id)
        raw = conn.execute(query).scalar_one()
    assert raw["schema_version"] == 3 and "ai_disclosure" not in raw


def test_unknown_story_is_none(ledger: StoryLedger) -> None:
    assert ledger.get(OTHER_ID) is None


def test_resaving_replaces_claims_and_links(
    ledger: StoryLedger, engine: Engine, make_story: MakeStory
) -> None:
    story, body = make_story()
    ledger.save(story, body)
    assert _count(engine, claims) == 2
    revised = story.model_copy(
        update={"claims": story.claims[:1], "entities": ["org/city-council"]}
    )
    ledger.save(revised, body + "\nUpdated.\n")
    reloaded = ledger.get(story.id)
    assert reloaded == StoredStory(frontmatter=revised, body=body + "\nUpdated.\n")
    assert _count(engine, claims) == 1
    assert ledger.stories_for_entity("person/maria-alvarez") == []
    assert ledger.stories_for_entity("org/city-council") == [story.id]


def test_entity_index_finds_stories(ledger: StoryLedger, make_story: MakeStory) -> None:
    story, body = make_story()
    ledger.save(story, body)
    other, _ = make_story(id=OTHER_ID, entities=["person/maria-alvarez"])
    ledger.save(other, body)
    assert ledger.stories_for_entity("person/maria-alvarez") == sorted([story.id, OTHER_ID])


def test_shared_evidence_is_stored_once(
    ledger: StoryLedger, engine: Engine, make_story: MakeStory
) -> None:
    story, body = make_story()
    ledger.save(story, body)
    other, _ = make_story(id=OTHER_ID)
    ledger.save(other, body)
    assert _count(engine, evidence) == 2


def test_conflicting_evidence_is_refused_and_nothing_is_saved(
    ledger: StoryLedger, make_story: MakeStory
) -> None:
    story, body = make_story()
    ledger.save(story, body)
    sources = [s.model_copy(update={"url": "https://example.com/other"}) for s in story.sources]
    other, _ = make_story(id=OTHER_ID)
    other = other.model_copy(update={"sources": sources})
    with pytest.raises(LedgerError, match="ev_123"):
        ledger.save(other, body)
    assert ledger.get(OTHER_ID) is None


def test_foreign_keys_are_enforced(ledger: StoryLedger, engine: Engine) -> None:
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(insert(story_entities).values(story_id=OTHER_ID, entity_id="org/nobody"))


def test_channel_order_survives_the_round_trip(ledger: StoryLedger, make_story: MakeStory) -> None:
    # Postgres JSONB would re-sort these keys (shorter first) and break byte-identical reloads.
    channels = {"site_markdown": {"status": "published"}, "x_thread": {"status": "pending"}}
    story, body = make_story(channels=channels)
    ledger.save(story, body)
    stored = ledger.get(story.id)
    assert stored is not None
    assert list(stored.frontmatter.channels or {}) == ["site_markdown", "x_thread"]


def test_created_is_stored_as_utc(
    ledger: StoryLedger, engine: Engine, make_story: MakeStory
) -> None:
    story, body = make_story(created="2026-11-24T23:30:00+05:00")
    ledger.save(story, body)
    with engine.connect() as conn:
        created = conn.execute(select(stories.c.created)).scalar_one()
    assert created.replace(tzinfo=created.tzinfo or UTC) == datetime(
        2026, 11, 24, 18, 30, tzinfo=UTC
    )


@pytest.mark.parametrize("field", ["entities", "related", "sources"])
def test_repeated_items_raise_ledger_error(
    ledger: StoryLedger, make_story: MakeStory, field: str
) -> None:
    story, body = make_story()
    items = getattr(story, field)
    story = story.model_copy(update={field: [*items, items[0]]})
    with pytest.raises(LedgerError, match=field):
        ledger.save(story, body)


def test_thread_beat_conflict_is_refused(ledger: StoryLedger, make_story: MakeStory) -> None:
    story, body = make_story()
    ledger.save(story, body)
    other, _ = make_story(id=OTHER_ID, beat="parks")
    with pytest.raises(LedgerError, match="thread/transit-budget"):
        ledger.save(other, body)


def test_a_later_story_may_record_a_changed_rating_of_a_source(
    ledger: StoryLedger, make_story: MakeStory
) -> None:
    """Trust is the beat's, and a beat's sources.yaml can change (ADR 0073): a story records
    the trust it was written with, never refused for an older rating. The url and kind of a
    stored row still never change."""
    story, body = make_story()
    ledger.save(story, body)
    sources = [s.model_copy(update={"trust": "low"}) for s in story.sources]
    other, _ = make_story(id=OTHER_ID)
    ledger.save(other.model_copy(update={"sources": sources}), body)
    moved = [s.model_copy(update={"kind": "article"}) for s in story.sources]
    third, _ = make_story(id="st_01HZY0K9QX8T2Q4A5B6C7D8E9G")
    with pytest.raises(LedgerError, match="kind"):
        ledger.save(third.model_copy(update={"sources": moved}), body)


def test_save_is_a_single_upsert(
    ledger: StoryLedger, engine: Engine, make_story: MakeStory
) -> None:
    story, body = make_story()
    ledger.save(story, body)
    ledger.save(story.model_copy(update={"status": "draft"}), body)
    with engine.connect() as conn:
        assert conn.execute(select(stories.c.status)).scalars().all() == ["draft"]


def test_delete_removes_a_story_and_its_links(
    ledger: StoryLedger, engine: Engine, make_story: MakeStory
) -> None:
    story, body = make_story()
    ledger.save(story, body)
    ledger.delete(story.id)
    assert ledger.get(story.id) is None and _count(engine, claims) == 0
    assert ledger.stories_for_entity("org/city-council") == []


def test_recent_lists_newest_first_by_status_beat_and_limit(
    ledger: StoryLedger, make_story: MakeStory
) -> None:
    rows = [
        ("st_01JD8K3Q5Z7X9V2B4N6M8P0R10", "queued", "city-hall", "2026-11-20T10:00:00Z"),
        ("st_01JD8K3Q5Z7X9V2B4N6M8P0R11", "published", "city-hall", "2026-11-22T10:00:00Z"),
        ("st_01JD8K3Q5Z7X9V2B4N6M8P0R12", "queued", "parks", "2026-11-24T10:00:00Z"),
    ]
    for story_id, status, beat, created in rows:
        thread = f"thread/{beat}-story"  # a thread belongs to one beat
        story, body = make_story(id=story_id, status=status, beat=beat, created=created,
                                 thread=thread)  # fmt: skip
        ledger.save(story, body)
    assert [s.frontmatter.id[-2:] for s in ledger.recent()] == ["12", "11", "10"]
    assert [s.frontmatter.id[-2:] for s in ledger.recent(["queued"])] == ["12", "10"]
    assert [s.frontmatter.id[-2:] for s in ledger.recent(beat="city-hall")] == ["11", "10"]
    assert [s.frontmatter.id[-2:] for s in ledger.recent(limit=1)] == ["12"]
    assert ledger.recent(["rejected"]) == []


def test_a_guarded_save_wins_only_if_the_status_is_still_what_it_was(
    ledger: StoryLedger, make_story: MakeStory
) -> None:
    """Two writers of a waiting story (ADRs 0045, 0046): the second finds it moved on."""
    story, body = make_story()
    waiting = story.model_copy(update={"status": "ready_to_write", "claims": []})
    ledger.save(waiting, body)
    ledger.save(story, body, expect_status="ready_to_write")  # the first writer
    with pytest.raises(LedgerError, match="no longer ready_to_write"):
        ledger.save(story, body, expect_status="ready_to_write")  # the second


def test_an_agents_claim_without_sources_is_refused(
    ledger: StoryLedger, make_story: MakeStory
) -> None:
    from newsroom_schema import Story as S

    story, body = make_story()
    data = story.model_dump(mode="json", exclude_none=True)
    data["claims"] = [{"text": "x", "verdict": "needs_review", "via": []}]
    with pytest.raises(LedgerError, match="needs at least one source"):
        ledger.save(S.model_validate(data), body)
    ledger.save(S.model_validate({**data, "author": "human"}), body)  # a person's: kept
