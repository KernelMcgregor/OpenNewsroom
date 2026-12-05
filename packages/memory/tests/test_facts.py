"""The facts ledger (docs/memory.md Part 1, Dated facts; ADR 0074): what the newsroom has said
about the world, with when it was true and when we recorded it. A newer fact closes an older one
with the same entity and attribute, never deletes it; attributed statements and opinions never
supersede anything; a retracted fact is never current."""

import itertools
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import Engine

from newsroom_memory.claims import Fact, FactLedger
from newsroom_memory.db import migrate

DAY1 = datetime(2026, 11, 1, tzinfo=UTC)
DAY2 = datetime(2026, 11, 8, tzinfo=UTC)
DAY3 = datetime(2026, 11, 15, tzinfo=UTC)
NOW = datetime(2026, 12, 4, tzinfo=UTC)
BOUT = "event/a-vs-b"


@pytest.fixture
def ledger(engine: Engine) -> FactLedger:
    migrate(engine)
    return FactLedger(engine)


_CLAIMS = itertools.count()


def fact(text: str, value: str | None, valid_at: datetime, kind: str = "fact",
         entity: str | None = BOUT, key: str | None = "date", story: str = "st_1",
         position: int | None = None) -> Fact:  # fmt: skip
    """A claim of a story: each its own place in it unless one is given."""
    place = next(_CLAIMS) if position is None else position
    return Fact(story_id=story, position=place, beat="mma", text=text, kind=kind,  # type: ignore[arg-type]
                entity=entity, attribute_key=key, value=value, valid_at=valid_at,
                evidence=("ev_1",))  # fmt: skip


def test_a_newer_fact_closes_the_older_one_never_deleting_it(ledger: FactLedger) -> None:
    first = ledger.record(fact("The bout is on March 5", "2027-03-05", DAY1), NOW)
    moved = ledger.record(fact("The bout moved to March 12", "2027-03-12", DAY2, story="st_2"), NOW)
    [current] = ledger.current(entity=BOUT)
    assert current.id == moved.id and current.value == "2027-03-12"
    old, new = ledger.history(BOUT, "date")
    assert old.id == first.id and old.invalid_at == DAY2 and old.expired_at == NOW
    assert old.superseded_by == new.id and new.invalid_at is None


def test_a_fact_that_arrives_late_is_stored_already_invalidated(ledger: FactLedger) -> None:
    newer = ledger.record(fact("The bout is on March 12", "2027-03-12", DAY2), NOW)
    late = ledger.record(fact("The bout is on March 5", "2027-03-05", DAY1, story="st_2"), NOW)
    assert late.invalid_at == DAY2 and late.expired_at == NOW and late.superseded_by == newer.id
    assert [f.id for f in ledger.current(entity=BOUT)] == [newer.id]


def test_the_same_value_again_closes_nothing(ledger: FactLedger) -> None:
    ledger.record(fact("The bout is on March 12", "2027-03-12", DAY1), NOW)
    ledger.record(fact("It's set for March 12", " 2027-03-12 ", DAY2, story="st_2"), NOW)
    assert len(ledger.current(entity=BOUT)) == 2


def test_attributed_statements_and_opinions_never_supersede(ledger: FactLedger) -> None:
    """Adversarial (Part 1): two fan accounts trashing each other's fighter are two true
    records of what each said, never one replacing the other."""
    said_a = ledger.record(fact("@fanA said B is a coward", "coward", DAY1, kind="attributed",
                                key="character"), NOW)  # fmt: skip
    said_b = ledger.record(fact("@fanB said B is brave", "brave", DAY2, kind="attributed",
                                key="character", story="st_2"), NOW)  # fmt: skip
    mine = ledger.record(fact("B deserves the shot", "deserves", DAY1, kind="opinion",
                              key="title_shot"), NOW)  # fmt: skip
    yours = ledger.record(fact("B doesn't deserve it", "doesn't", DAY2, kind="opinion",
                               key="title_shot", story="st_2"), NOW)  # fmt: skip
    current = {f.id for f in ledger.current(entity=BOUT)}
    assert {said_a.id, said_b.id, mine.id, yours.id} <= current
    # And a fact never closes an attributed statement on the same key
    ledger.record(fact("B's character, officially", "settled", DAY3, key="character"), NOW)
    assert said_a.id in {f.id for f in ledger.current(entity=BOUT)}


def test_only_the_same_entity_and_attribute_supersede(ledger: FactLedger) -> None:
    """Graphiti's issue #1728, our narrower rule: unrelated facts never retire each other."""
    bout = ledger.record(fact("The bout is on March 5", "2027-03-05", DAY1), NOW)
    other = ledger.record(fact("C vs D is on March 12", "2027-03-12", DAY2,
                               entity="event/c-vs-d"), NOW)  # fmt: skip
    venue = ledger.record(fact("The bout is in Vegas", "Las Vegas", DAY2, key="venue"), NOW)
    keyless = ledger.record(fact("The bout sold out", None, DAY3, key=None), NOW)
    current = {f.id for f in ledger.current()}
    assert {bout.id, other.id, venue.id, keyless.id} <= current


def test_a_retracted_fact_is_never_current_and_never_closes_another(ledger: FactLedger) -> None:
    wrong = ledger.record(fact("The bout is on March 5", "2027-03-05", DAY1), NOW)
    assert wrong.id is not None
    assert ledger.retract(wrong.id, NOW) and not ledger.retract(wrong.id, NOW)
    assert ledger.current(entity=BOUT) == []
    [kept] = ledger.history(BOUT, "date")
    assert kept.retracted and kept.expired_at == NOW
    # A new fact on the key is current, and the retracted one stays as it was
    right = ledger.record(fact("The bout is on March 12", "2027-03-12", DAY2), NOW)
    assert [f.id for f in ledger.current(entity=BOUT)] == [right.id]
    assert ledger.get(wrong.id or 0).superseded_by is None  # type: ignore[union-attr]


def test_an_old_value_repeated_then_changed_leaves_one_current(ledger: FactLedger) -> None:
    """Review blocker: s1 a, s2 a, s3 b. Both a's are history; only b is current."""
    ledger.record(fact("March 5", "2027-03-05", DAY1), NOW)
    ledger.record(fact("Still March 5", "2027-03-05", DAY2, story="st_2"), NOW)
    moved = ledger.record(fact("Now March 12", "2027-03-12", DAY3, story="st_3"), NOW)
    assert [f.id for f in ledger.current(entity=BOUT)] == [moved.id]
    assert all(f.superseded_by == moved.id for f in ledger.history(BOUT, "date")[:2])


def test_retracting_the_newer_fact_makes_the_older_current_again(ledger: FactLedger) -> None:
    """Review should-fix: a retracted fact closes nothing. A chain A, B, C with B retracted
    leaves A closed by C; with C retracted too, A is current, its window open again."""
    a = ledger.record(fact("March 5", "2027-03-05", DAY1), NOW)
    b = ledger.record(fact("March 12", "2027-03-12", DAY2, story="st_2"), NOW)
    c = ledger.record(fact("March 19", "2027-03-19", DAY3, story="st_3"), NOW)
    assert b.id is not None and c.id is not None and a.id is not None
    first_closed = ledger.get(a.id).expired_at  # type: ignore[union-attr]
    ledger.retract(b.id, NOW.replace(day=5))
    assert [f.id for f in ledger.current(entity=BOUT)] == [c.id]
    a_now = ledger.get(a.id)
    assert a_now is not None and a_now.superseded_by == c.id and a_now.invalid_at == DAY3
    assert a_now.expired_at == first_closed  # when it was first retired, never overwritten
    ledger.retract(c.id, NOW.replace(day=6))
    assert [f.id for f in ledger.current(entity=BOUT)] == [a.id]
    retracted = ledger.get(c.id)
    assert retracted is not None and retracted.expired_at == NOW.replace(day=6)


def test_several_late_facts_never_become_current(ledger: FactLedger) -> None:
    newest = ledger.record(fact("March 19", "2027-03-19", DAY3), NOW)
    ledger.record(fact("March 5", "2027-03-05", DAY1, story="st_2"), NOW)
    ledger.record(fact("March 12", "2027-03-12", DAY2, story="st_3"), NOW)
    assert [f.id for f in ledger.current(entity=BOUT)] == [newest.id]


def test_a_naive_time_is_refused(ledger: FactLedger) -> None:
    with pytest.raises(ValueError, match="time zone"):
        ledger.record(fact("March 5", "2027-03-05", DAY1.replace(tzinfo=None)), NOW)


@pytest.mark.postgres
def test_two_facts_on_a_key_recorded_at_once_leave_one_current(engine: Engine) -> None:
    """Review blocker: on Postgres two writers racing on a key must not both stay current."""
    import threading

    if engine.dialect.name != "postgresql":
        pytest.skip("Postgres only: SQLite serialises writers")
    migrate(engine)
    ledger = FactLedger(engine)
    ledger.record(fact("March 5", "2027-03-05", DAY1), NOW)
    start = threading.Barrier(2)

    def write(value: str, story: str) -> None:
        start.wait()
        ledger.record(fact(value, value, DAY2, story=story), NOW)

    threads = [threading.Thread(target=write, args=(v, s))
               for v, s in (("2027-03-12", "st_2"), ("2027-03-19", "st_3"))]  # fmt: skip
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(ledger.current(entity=BOUT)) == 1


def test_a_fact_with_no_value_never_closes_a_known_one(ledger: FactLedger) -> None:
    """Review: a claim nothing could be read from never wipes the known date."""
    known = ledger.record(fact("March 12", "2027-03-12", DAY1), NOW)
    ledger.record(fact("The date is set", None, DAY2, story="st_2"), NOW)
    ledger.record(fact("The date is set", "  ", DAY3, story="st_3"), NOW)
    assert known.id in {f.id for f in ledger.current(entity=BOUT)}
    assert ledger.get(known.id or 0).superseded_by is None  # type: ignore[union-attr]


def test_a_storys_claim_is_kept_once(ledger: FactLedger) -> None:
    first = ledger.record(fact("March 12", "2027-03-12", DAY1, position=7), NOW)
    again = ledger.record(fact("March 12", "2027-03-12", DAY1, position=7), NOW)
    assert again.id == first.id and len(ledger.current(entity=BOUT)) == 1
    with pytest.raises(ValueError, match="recorded already"):
        ledger.record(fact("March 19", "2027-03-19", DAY1, position=7), NOW)
    with pytest.raises(ValueError, match="stored, closed or retracted"):
        ledger.record(Fact(**{**fact("x", "x", DAY1).__dict__, "retracted": True}), NOW)


def test_an_entity_and_key_in_another_spelling_are_the_same(ledger: FactLedger) -> None:
    old = ledger.record(fact("March 5", "2027-03-05", DAY1, key="Fight Date"), NOW)
    new = ledger.record(fact("March 12", "2027-03-12", DAY2, entity="Event/A-vs-B",
                             key="fight_date"), NOW)  # fmt: skip
    assert [f.id for f in ledger.current(entity=BOUT)] == [new.id]
    assert ledger.get(old.id or 0).superseded_by == new.id  # type: ignore[union-attr]
    assert [f.id for f in ledger.current(entity="EVENT/a-vs-b")] == [new.id]
    assert len(ledger.history("Event/A-vs-B", "Fight Date")) == 2


def test_a_storys_facts_are_found_by_claim(ledger: FactLedger) -> None:
    """What the consistency judge asks (ADR 0074): which of a story's claims are still current."""
    old = ledger.record(fact("March 5", "2027-03-05", DAY1, story="st_a", position=0), NOW)
    ledger.record(fact("March 12", "2027-03-12", DAY2, story="st_b", position=0), NOW)
    found = ledger.of_stories(["st_a", "st_b", "st_none"])
    assert set(found) == {("st_a", 0), ("st_b", 0)}
    assert found[("st_a", 0)].id == old.id and found[("st_a", 0)].expired_at == NOW
    assert ledger.of_stories([]) == {}


def test_a_claim_recorded_by_another_writer_meanwhile_is_returned(
    ledger: FactLedger, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review: a retract racing a publish in another process both find no row and insert; the
    second gets the first's row (the same claim) or a refusal (a different one), never a crash."""
    first = ledger.record(fact("March 12", "2027-03-12", DAY1, story="st_race", position=0), NOW)
    looked = FactLedger._existing
    calls: list[int] = []

    def missed_it(self: FactLedger, conn: Any, new: Fact) -> Any:
        """The first look finds nothing, as if the other writer's insert came just after."""
        calls.append(1)
        return None if len(calls) % 2 == 1 else looked(self, conn, new)

    monkeypatch.setattr(FactLedger, "_existing", missed_it)
    again = ledger.record(fact("March 12", "2027-03-12", DAY1, story="st_race", position=0), NOW)
    assert again.id == first.id
    with pytest.raises(ValueError, match="recorded already"):
        ledger.record(fact("March 19", "2027-03-19", DAY1, story="st_race", position=0), NOW)


def test_a_change_lead_closes_once_its_fact_is_no_longer_current(
    ledger: FactLedger, engine: Engine
) -> None:
    """#308 (ADR 0079): we reported the change (a newer fact closes ours), or withdrew what we
    said (retracted): its change lead is done with. A dismissed one stays dismissed; a lead on
    another fact stays open."""
    from newsroom_memory.leads import Leads

    leads = Leads(engine)
    first = ledger.record(fact("The bout is on March 5", "2027-03-05", DAY1), NOW)
    other = ledger.record(fact("The venue is the arena", "the arena", DAY1, key="venue"), NOW)
    for subject, evidence in ((f"fact:{first.id}", "ev_a"), (f"fact:{first.id}", "ev_b"),
                              (f"fact:{other.id}", "ev_c")):  # fmt: skip
        leads.keep("mma", "change", BOUT, subject, "said", evidence, "now", NOW)
    [_, dismissed, _] = sorted(leads.open(), key=lambda lead: lead.evidence_id)
    assert leads.settle(dismissed.id, "dismissed")
    moved = ledger.record(fact("The bout moved to March 12", "2027-03-12", DAY2, story="st_2"),
                          NOW)  # fmt: skip
    assert [lead.subject for lead in leads.open()] == [f"fact:{other.id}"]
    assert leads.get(dismissed.id).status == "dismissed"  # type: ignore[union-attr]
    # Review (#315): the newer fact withdrawn, ours is current again, and so is its lead the
    # ledger closed; the one a person dismissed stays dismissed
    assert moved.id is not None and ledger.retract(moved.id, NOW)
    assert sorted(lead.evidence_id for lead in leads.open()) == ["ev_a", "ev_c"]
    assert other.id is not None and ledger.retract(other.id, NOW)
    assert [lead.evidence_id for lead in leads.open()] == ["ev_a"]
