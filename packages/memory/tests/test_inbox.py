"""Each beat's inbox: evidence its desk hasn't decided on yet."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine

from newsroom_memory.db import migrate
from newsroom_memory.evidence import EvidenceItem, EvidenceStore
from newsroom_memory.inbox import MAX_ATTEMPTS, Inbox

NOW = datetime(2026, 11, 24, 14, 0, tzinfo=UTC)
DAY_AGO = NOW - timedelta(days=1)


@pytest.fixture
def stored(engine: Engine) -> Iterator[tuple[Inbox, list[str]]]:
    migrate(engine)
    store = EvidenceStore(engine)
    ids = [
        store.add(EvidenceItem(f"https://example.com/{n}", "article", "medium", "x"), NOW)
        for n in range(3)
    ]
    yield Inbox(engine), ids


def test_pending_until_considered(stored: tuple[Inbox, list[str]]) -> None:
    inbox, (a, b, old) = stored
    inbox.add("city-hall", [a, b], NOW)
    inbox.add("city-hall", [old], NOW - timedelta(days=2))
    assert inbox.pending("city-hall", DAY_AGO) == sorted([a, b])
    inbox.mark_considered("city-hall", [a], NOW)
    assert inbox.pending("city-hall", DAY_AGO) == [b]
    inbox.add("city-hall", [a], NOW + timedelta(hours=1))  # read again: stays considered
    assert inbox.pending("city-hall", DAY_AGO) == [b]


def test_beats_have_their_own_inboxes(stored: tuple[Inbox, list[str]]) -> None:
    inbox, (a, _, _) = stored
    inbox.add("city-hall", [a], NOW)
    inbox.add("parks", [a], NOW)
    inbox.mark_considered("city-hall", [a], NOW)
    assert inbox.pending("city-hall", DAY_AGO) == []
    assert inbox.pending("parks", DAY_AGO) == [a]


def test_evidence_that_keeps_failing_leaves_the_inbox(stored: tuple[Inbox, list[str]]) -> None:
    inbox, (a, _, _) = stored
    inbox.add("city-hall", [a], NOW)
    for _ in range(MAX_ATTEMPTS - 1):
        inbox.record_failure("city-hall", [a], NOW)
    assert inbox.pending("city-hall", DAY_AGO) == [a]
    inbox.record_failure("city-hall", [a], NOW)
    assert inbox.pending("city-hall", DAY_AGO) == []


def test_recently_considered_evidence_is_there_for_context(stored: tuple[Inbox, list[str]]) -> None:
    inbox, (a, b, old) = stored
    inbox.add("city-hall", [a, b], NOW)
    inbox.add("city-hall", [old], NOW - timedelta(days=2))
    inbox.mark_considered("city-hall", [a, old], NOW)
    inbox.add("parks", [b], NOW)
    inbox.mark_considered("parks", [b], NOW)
    assert inbox.considered_since("city-hall", DAY_AGO) == [a]


def test_evidence_left_undecided_for_too_long_is_expired_and_counted(
    stored: tuple[Inbox, list[str]],
) -> None:
    inbox, (a, b, _) = stored
    inbox.add("city-hall", [a], NOW - timedelta(days=2))
    inbox.add("city-hall", [b], NOW)
    assert inbox.expire("city-hall", DAY_AGO, NOW) == 1
    assert inbox.expire("city-hall", DAY_AGO, NOW) == 0  # once
    assert inbox.pending("city-hall", NOW - timedelta(days=3)) == [b]


def test_a_failure_leaves_decided_context_decided(stored: tuple[Inbox, list[str]]) -> None:
    inbox, (a, b, _) = stored
    inbox.add("city-hall", [a, b], NOW)
    inbox.mark_considered("city-hall", [a], NOW)
    for _ in range(MAX_ATTEMPTS):
        inbox.record_failure("city-hall", [a, b], NOW)
    assert inbox.pending("city-hall", DAY_AGO) == []
    assert inbox.considered_since("city-hall", DAY_AGO) == [a, b]
