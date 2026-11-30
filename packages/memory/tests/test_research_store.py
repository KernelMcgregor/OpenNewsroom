"""Each story's research notes and outline, stored beside its row and gone with it."""

from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine
from sqlalchemy.exc import IntegrityError

from newsroom_memory.db import migrate
from newsroom_memory.ledger import StoryLedger
from newsroom_memory.research import Research, ResearchStore
from newsroom_schema import Story

T = datetime(2026, 11, 29, 20, 0, tzinfo=UTC)
NOTES = {"sources": [{"id": "ev_a", "takeaways": [{"fact": "Moved.", "quotes": []}]}],
         "summary": "Moved to March 12.", "dropped_quotes": []}  # fmt: skip


def test_notes_are_stored_replaced_and_deleted_with_their_story(
    engine: Engine, make_story: Callable[..., tuple[Story, str]]
) -> None:
    migrate(engine)
    ledger, research = StoryLedger(engine), ResearchStore(engine)
    story, body = make_story()
    assert research.get(story.id) is None
    ledger.save(story, body)
    research.save(story.id, T, notes=NOTES)
    assert research.get(story.id) == Research(NOTES, None)
    outline = {"lede": "Moved.", "points": [{"text": "Date.", "via": ["ev_a"]}]}
    research.save(story.id, T, outline=outline)
    assert research.get(story.id) == Research(None, outline)
    ledger.delete(story.id)
    assert research.get(story.id) is None


def test_notes_need_their_story(engine: Engine) -> None:
    migrate(engine)
    with pytest.raises(IntegrityError):
        ResearchStore(engine).save("st_01JE0000000000000000000000", T, notes=NOTES)


def test_there_must_be_something_to_keep(engine: Engine) -> None:
    migrate(engine)
    with pytest.raises(ValueError, match="nothing to keep: no notes, outline or plan"):
        ResearchStore(engine).save("st_01JE0000000000000000000000", T)


def test_a_missing_part_is_sql_null(
    engine: Engine, make_story: Callable[..., tuple[Story, str]]
) -> None:
    from sqlalchemy import select

    from newsroom_memory.tables import story_research

    migrate(engine)
    story, body = make_story()
    StoryLedger(engine).save(story, body)
    ResearchStore(engine).save(story.id, T, outline={"lede": "Moved.", "points": []})
    with engine.connect() as conn:
        row = conn.execute(select(story_research.c.notes.is_(None))).scalar_one()
    assert row


def test_a_waiting_story_keeps_the_desks_plan(
    engine: Engine, make_story: Callable[..., tuple[Story, str]]
) -> None:
    migrate(engine)
    story, body = make_story()
    StoryLedger(engine).save(story, body)
    plan = {"angle": "Moved.", "story_type": "breaking", "evidence_ids": ["ev_a"]}
    ResearchStore(engine).save(story.id, T, notes=NOTES, plan=plan)
    assert ResearchStore(engine).get(story.id) == Research(NOTES, None, plan)
