"""Open questions kept on their entities (docs/memory.md Part 1; ADR 0079; #305)."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import Engine

from newsroom_memory.db import migrate
from newsroom_memory.questions import OpenQuestion, OpenQuestions

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
WHY = "Why was the full council vote moved to March 12?"


def test_a_question_is_kept_once_on_each_entity(engine: Engine) -> None:
    migrate(engine)
    kept = OpenQuestions(engine)
    kept.keep("city-hall", ["event/transit-budget-vote", "org/city-council"], WHY, "st_1",
              "perspective", NOW)  # fmt: skip
    # Asked again by a later story: still the first story's, from when it was first asked
    kept.keep("city-hall", ["event/transit-budget-vote"], WHY, "st_2", "gap",
              NOW + timedelta(days=1))  # fmt: skip
    [first] = kept.open_on("city-hall", ["event/transit-budget-vote"])
    assert first == OpenQuestion(first.id, "city-hall", "event/transit-budget-vote", WHY,
                                 "st_1", "perspective", NOW, None, None)  # fmt: skip
    assert len(kept.open_on("city-hall")) == 2  # one per entity
    assert kept.open_on("transit") == []  # another beat's: never this one's


def test_an_answered_question_is_no_longer_open(engine: Engine) -> None:
    migrate(engine)
    kept = OpenQuestions(engine)
    kept.keep("city-hall", ["event/transit-budget-vote"], WHY, "st_1", "gap", NOW)
    [question] = kept.open_on("city-hall")
    assert kept.answer(question.id, "ev_0123456789abcdef", NOW + timedelta(hours=1))
    assert kept.open_on("city-hall") == []
    assert not kept.answer(question.id, "ev_fedcba9876543210", NOW)  # answered once
    # Asked again once answered: open again, as a new question
    kept.keep("city-hall", ["event/transit-budget-vote"], WHY, "st_3", "gap",
              NOW + timedelta(days=2))  # fmt: skip
    assert [q.story_id for q in kept.open_on("city-hall")] == ["st_3"]


def test_blank_questions_and_no_entities_keep_nothing(engine: Engine) -> None:
    migrate(engine)
    kept = OpenQuestions(engine)
    kept.keep("city-hall", [], WHY, "st_1", "gap", NOW)
    kept.keep("city-hall", ["org/city-council"], "   ", "st_1", "gap", NOW)
    assert kept.open_on("city-hall") == []
