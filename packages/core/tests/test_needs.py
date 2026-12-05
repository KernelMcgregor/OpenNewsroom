"""Needs you beyond stories (ADR 0072): a connection whose structure changed, unreviewed."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from newsroom_core.connections import Connections
from newsroom_core.home import open_home
from newsroom_core.needs import needs
from newsroom_memory.beats import BeatRecords, BeatRow
from newsroom_schema.connection import Connection

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
CITY_HALL_SQL = Path(__file__).parents[3] / "beats/examples/city-hall/data/city-hall.sql"


def test_a_changed_connection_needs_the_owner_until_reviewed(tmp_path: Path) -> None:
    home = open_home(tmp_path / "home")
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.executescript(CITY_HALL_SQL.read_text())
    connections = Connections(home)
    connections.add(Connection(name="hall", kind="sqlite", path=str(tmp_path / "hall.db")), None,
                    NOW)  # fmt: skip
    connections.read_schema("hall", NOW)
    connections.set_sampling("hall", True, NOW)
    BeatRecords(home.engine).save(BeatRow("city-hall", {}, {}, [], ""), NOW)
    BeatRecords(home.engine).save(BeatRow("transit", {}, {}, [], ""), NOW)
    connections.attach("hall", "city-hall", NOW)
    assert needs(home) == []
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("ALTER TABLE members RENAME COLUMN ward TO district")
    connections.read_schema("hall", LATER)
    [need] = needs(home)
    assert (need.kind, need.title, need.detail) == ("schema_changed", "Schema changed: hall",
                                                     "Review 2 changes")  # fmt: skip
    assert need.href == "/settings/connection?name=hall" and need.at == LATER
    assert needs(home, beat="city-hall") == [need] and needs(home, beat="transit") == []
    assert needs(home, beat="no-such-beat") == []
    # Waiting since the oldest open change, whatever came after
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("ALTER TABLE votes DROP COLUMN result")
    connections.read_schema("hall", LATER.replace(day=5))
    [both] = needs(home)
    assert both.at == LATER and both.detail == "Review 3 changes"
    connections.review_changes("hall", LATER, connections.changes("hall")[0].id)
    assert needs(home) == []


def test_needs_are_oldest_first_across_connections(tmp_path: Path) -> None:
    home = open_home(tmp_path / "home")
    connections = Connections(home)
    for name, found in (("late", LATER), ("early", NOW)):
        path = tmp_path / f"{name}.db"
        with sqlite3.connect(path) as db:
            db.executescript(CITY_HALL_SQL.read_text())
        connections.add(Connection(name=name, kind="sqlite", path=str(path)), None, NOW)
        connections.read_schema(name, NOW)
        with sqlite3.connect(path) as db:
            db.execute("ALTER TABLE votes DROP COLUMN result")
        connections.read_schema(name, found)
    assert [n.connection for n in needs(home)] == ["early", "late"]


def test_a_suggestion_needs_the_owner_on_its_storys_beat_until_settled(tmp_path: Path) -> None:
    from newsroom_core.storyfile import load_story
    from newsroom_memory.ledger import StoryLedger
    from newsroom_memory.suggestions import Suggestions

    home = open_home(tmp_path / "home")
    example = load_story(Path(__file__).parents[3] / "packages/schema/examples/"
                         "transit-budget-vote-delayed.md")  # fmt: skip
    front = example.frontmatter.model_copy(update={"beat": "city-hall", "status": "published"})
    StoryLedger(home.engine).save(front, example.body)
    kept = Suggestions(home.engine)
    kept.add(front.id, "correction", "hall", "q_0123456789abcdef", "h2", NOW, "votes changed")
    kept.add("st_gone", "correction", "hall", "q_0123456789abcdef", "h2", NOW, "no story")
    [need] = needs(home)
    assert need.kind == "suggestion" and need.title == f"Correction suggested: {front.headline}"
    assert need.href == f"/story?id={front.id}#suggested" and need.detail == "votes changed"
    assert need.suggestion is not None and needs(home, beat="transit") == []
    kept.settle(need.suggestion, "done", LATER)
    assert needs(home) == []


def test_leads_need_the_owner_until_used_or_dismissed(tmp_path: Path) -> None:
    """ADR 0079 (#311): a change and an answer, each in Needs you with what it says. Done or
    dismissed, it's gone; dismissing an answer reopens its question, on every copy."""
    from newsroom_core.needs import settle_lead
    from newsroom_memory.leads import Leads
    from newsroom_memory.questions import OpenQuestions

    home = open_home(tmp_path / "home")
    leads, questions = Leads(home.engine), OpenQuestions(home.engine)
    leads.keep("city-hall", "change", "event/transit-budget-vote", "fact:1",
               "The vote is set for March 12", "ev_new", "The vote moves to March 19.", NOW,
               story_id="st_1")  # fmt: skip
    why = "Why was the vote moved?"
    questions.keep("city-hall", ["event/transit-budget-vote", "org/city-council"], why,
                   "st_2", "gap", NOW)  # fmt: skip
    for q in questions.open_on("city-hall"):
        questions.answer(q.id, "ev_clerk", LATER)
    assert questions.open_on("city-hall") == []  # answered
    leads.keep("city-hall", "answer", "event/transit-budget-vote", "question:1", why,
               "ev_clerk", "because two members were out of town", LATER,
               story_id="st_2")  # fmt: skip
    change, answer = needs(home, "city-hall")
    assert (change.kind, change.lead_kind, change.title, change.detail, change.href) == (
        "lead", "change", "The vote is set for March 12", "Now: The vote moves to March 19.",
        "/story?id=st_1")  # fmt: skip
    assert (answer.lead_kind, answer.title, answer.detail, answer.evidence) == (
        "answer",
        why,
        "Answered: because two members were out of town",
        "ev_clerk",
    )
    assert needs(home, "transit") == []
    assert change.lead is not None and answer.lead is not None
    assert settle_lead(home, change.lead, "done") and not settle_lead(home, change.lead, "done")
    assert settle_lead(home, answer.lead, "dismissed")
    assert needs(home) == []
    assert len(questions.open_on("city-hall")) == 2  # open again, on both entities
    assert not settle_lead(home, 999, "done")


def test_a_lead_with_no_story_has_nowhere_to_open(tmp_path: Path) -> None:
    """Review (#311): a change whose fact has no story is still shown, with no link."""
    from newsroom_memory.leads import Leads

    home = open_home(tmp_path / "home")
    Leads(home.engine).keep("city-hall", "change", "event/x", "fact:9", "We said March 5",
                            "ev_1", "It moves to March 9.", NOW)  # fmt: skip
    [lead] = needs(home)
    assert lead.href == "" and lead.beat == "city-hall"


def test_dismissing_an_answer_reopens_by_id_and_together(tmp_path: Path) -> None:
    """Review (#313): a long question reopens (by its id, never its text), and a reopen that
    fails leaves the lead open too: settled and reopened together, or neither."""
    import pytest

    from newsroom_core.needs import settle_lead
    from newsroom_memory.leads import Leads
    from newsroom_memory.questions import OpenQuestions

    home = open_home(tmp_path / "home")
    questions, leads = OpenQuestions(home.engine), Leads(home.engine)
    long = "Why " + "really " * 120 + "was the vote moved?"
    questions.keep("city-hall", ["event/x"], long, "st_1", "gap", NOW)
    [q] = questions.open_on("city-hall")
    questions.answer(q.id, "ev_1", LATER)
    leads.keep("city-hall", "answer", "event/x", f"question:{q.id}", long, "ev_1", "because",
               LATER)  # fmt: skip
    [lead] = leads.open()

    def broken(*args: object, **kwargs: object) -> int:
        raise RuntimeError("database went away")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(OpenQuestions, "reopen", broken)
        with pytest.raises(RuntimeError):
            settle_lead(home, lead.id, "dismissed")
    assert [x.id for x in leads.open()] == [lead.id]  # still open: nothing half done
    assert settle_lead(home, lead.id, "dismissed")
    assert [x.id for x in questions.open_on("city-hall")] == [q.id]
