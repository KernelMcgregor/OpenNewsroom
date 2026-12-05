"""Follow-up leads from memory (docs/memory.md Part 1; ADR 0079; #306)."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import Engine

from newsroom_memory.db import migrate
from newsroom_memory.leads import Leads

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
VOTE = "event/transit-budget-vote"


def test_a_lead_is_kept_once_and_a_dismissed_one_never_comes_back(engine: Engine) -> None:
    migrate(engine)
    kept = Leads(engine)
    assert kept.keep("city-hall", "change", VOTE, "fact:1", "set for March 5", "ev_1",
                     "The vote moves to\nMarch 12.", NOW, story_id="st_1")  # fmt: skip
    assert not kept.keep("city-hall", "change", VOTE, "fact:1", "set for March 5", "ev_1",
                         "again", NOW + timedelta(hours=1))  # fmt: skip
    [lead] = kept.open("city-hall")
    assert (lead.kind, lead.subject, lead.story_id, lead.status) == (
        "change", "fact:1", "st_1", "open")  # fmt: skip
    assert lead.now_says == "The vote moves to March 12." and lead.found_at == NOW  # one line
    assert kept.open("transit") == []
    assert kept.settle(lead.id, "dismissed") and not kept.settle(lead.id, "used")
    assert kept.open() == []
    assert not kept.keep("city-hall", "change", VOTE, "fact:1", "set for March 5", "ev_1",
                         "x", NOW)  # dismissed: never back for the same evidence  # fmt: skip
    # Other evidence on the same fact is another lead
    assert kept.keep("city-hall", "change", VOTE, "fact:1", "set for March 5", "ev_2", "y", NOW)


def test_open_leads_of_some_evidence(engine: Engine) -> None:
    migrate(engine)
    kept = Leads(engine)
    kept.keep("city-hall", "change", VOTE, "fact:1", "a", "ev_1", "b", NOW)
    kept.keep("city-hall", "change", VOTE, "fact:2", "a", "ev_2", "b", NOW)
    assert [lead.evidence_id for lead in kept.open("city-hall", ["ev_2"])] == ["ev_2"]
    assert kept.open("city-hall", []) == []
