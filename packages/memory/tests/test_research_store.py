"""Each story's research notes, stored beside its row and gone with it."""

from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine
from sqlalchemy.exc import IntegrityError

from newsroom_memory.db import migrate
from newsroom_memory.ledger import StoryLedger
from newsroom_memory.research import ResearchStore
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
    research.save(story.id, NOTES, T)
    assert research.get(story.id) == NOTES
    research.save(story.id, {**NOTES, "summary": "Again."}, T)
    assert research.get(story.id) == {**NOTES, "summary": "Again."}
    ledger.delete(story.id)
    assert research.get(story.id) is None


def test_notes_need_their_story(engine: Engine) -> None:
    migrate(engine)
    with pytest.raises(IntegrityError):
        ResearchStore(engine).save("st_01JE0000000000000000000000", NOTES, T)
