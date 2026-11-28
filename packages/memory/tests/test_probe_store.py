"""Beat probe sessions (ADR 0035): kept in the database until the owner confirms them."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine

from newsroom_memory.db import migrate
from newsroom_memory.probes import ProbeRow, ProbeStore

T = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)


@pytest.fixture
def store(engine: Engine) -> Iterator[ProbeStore]:
    migrate(engine)
    yield ProbeStore(engine)


def _row(**changes: object) -> ProbeRow:
    values: dict[str, object] = {
        "id": "pr_1",
        "name": "Cage Notes",
        "description": "UFC news for hardcore fans",
        "status": "asking",
        "profile": {"scope_in": {"state": "inferred", "confidence": 0.8, "value": ["UFC"]}},
        "questions": [],
        "beat": None,
        "created": T,
        "updated": T,
    }
    values.update(changes)
    return ProbeRow(**values)  # type: ignore[arg-type]


def test_a_session_is_added_then_read_back(store: ProbeStore) -> None:
    store.add(_row())
    found = store.get("pr_1")
    assert found == _row()
    assert store.get("pr_nope") is None


def test_saving_keeps_created_and_replaces_the_rest(store: ProbeStore) -> None:
    store.add(_row())
    later = T + timedelta(minutes=5)
    question = {"id": "q1", "slot": "scope_out", "mode": "open", "text": "What's out?",
                "chips": ["Boxing", "Nothing"], "answer": "Boxing"}  # fmt: skip
    store.save(_row(status="confirmed", questions=[question], beat="cage-notes", updated=later,
                    created=later))  # fmt: skip
    found = store.get("pr_1")
    assert found is not None
    assert (found.status, found.beat, found.questions) == ("confirmed", "cage-notes", [question])
    assert (found.created, found.updated) == (T, later)


def test_a_session_keeps_its_example_stories(store: ProbeStore) -> None:
    store.add(_row())
    assert store.get("pr_1") == _row(examples=[])  # none until the questions end
    example = {"id": "e1", "kind": "hypothetical", "headline": "A title fight is set",
               "reaction": "cover", "reasons": ["Big news"]}  # fmt: skip
    store.save(_row(status="reacting", examples=[example]))
    found = store.get("pr_1")
    assert found is not None and (found.status, found.examples) == ("reacting", [example])


def test_saving_an_unknown_session_is_an_error(store: ProbeStore) -> None:
    with pytest.raises(KeyError, match="pr_nope"):
        store.save(_row(id="pr_nope"))
