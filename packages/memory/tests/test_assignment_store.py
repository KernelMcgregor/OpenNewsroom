from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine

from newsroom_memory.assignments import AssignmentStore
from newsroom_memory.db import migrate

T = datetime(2026, 11, 24, 18, 0, tzinfo=UTC)


@pytest.fixture
def store(engine: Engine) -> Iterator[AssignmentStore]:
    migrate(engine)
    yield AssignmentStore(engine)


def test_an_assignment_is_pitched_then_written(store: AssignmentStore) -> None:
    store.add("as_1", "city-hall", "the transit budget", T, {"angles": [{"angle": "A"}]})
    [found] = store.list("city-hall")
    assert (found.topic, found.status, found.created) == ("the transit budget", "pitched", T)
    store.mark("as_1", "written", "st_01")
    after = store.get("as_1")
    assert after is not None and (after.status, after.story_id) == ("written", "st_01")
    assert store.list("parks") == [] and store.get("nope") is None
