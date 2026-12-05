"""The per-story pipeline on the real city-hall pack: scout -> desk -> writer -> verifier (with
up to two revisions) -> story file + ledger, every step logged. Model answers are scripted."""

import hashlib
import json
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from newsroom_agents.models import ModelTask, ScriptedModel
from newsroom_agents.scout import FixtureXSource, Scout
from newsroom_core.beatpack import BeatPack, load_beat
from newsroom_core.pipeline import Pipeline
from newsroom_core.storyfile import StoryFile
from newsroom_memory.db import create_engine, migrate
from newsroom_memory.events import EventLog
from newsroom_memory.evidence import EvidenceStore, evidence_id
from newsroom_memory.ledger import StoryLedger

CITY_HALL = Path(__file__).parents[3] / "beats" / "examples" / "city-hall"
NOW = datetime(2026, 11, 24, 18, 0, tzinfo=UTC)
COUNCIL = evidence_id("https://x.com/CityCouncil/status/1861000000000000000")
MAYOR = evidence_id("https://x.com/MayorAlvarez/status/1861000000000000101")
NEWS = evidence_id("https://x.com/CityHallNews/status/1861000000000000202")

PITCH = {"action": "pitch", "reason": "Official date change.", "story_type": "breaking",
         "angle": "The council vote moves to March 12.", "follows": None,
         "evidence_ids": [COUNCIL, MAYOR]}  # fmt: skip
STORY: dict[str, Any] = {
    "headline": "Council vote on transit budget moves to March 12",
    "dek": "The plan cleared committee 7-2.",
    "body": (
        "The full council vote on the transit budget moves to March 12, the council said.\n\n"
        "The plan cleared committee 7-2 on Nov. 17.\n\n"
        '"We\'re not done yet," Mayor Maria Alvarez wrote.'
    ),
    "claims": [
        {"text": "The full council vote moves to March 12", "via": [COUNCIL]},
        {"text": "The plan cleared committee 7-2 on Nov. 17", "via": ["data:votes/5521"]},
        {
            "text": "Mayor Maria Alvarez wrote that she is not done",
            "via": [MAYOR, "data:people/1234"],
        },
    ],
}
FABRICATED = {**STORY, "body": STORY["body"] + '\n\n"We will win this vote," she added.'}


def _hall(engine: Any) -> EvidenceStore:
    """The city-hall beat's store: evidence as that beat rated it (ADR 0073)."""
    return EvidenceStore(engine, beat="city-hall")


def stored(engine: Any, story_id: str | None) -> StoryFile:
    """The story as the ledger holds it: the source of truth (ADR 0033)."""
    assert story_id is not None
    row = StoryLedger(engine).get(story_id)
    assert row is not None
    return StoryFile(row.frontmatter, row.body)


@pytest.fixture
def setup(tmp_path: Path) -> Iterator[tuple[BeatPack, Any, Path]]:
    pack = load_beat(CITY_HALL)
    engine = create_engine(f"sqlite:///{tmp_path / 'newsroom.db'}")
    migrate(engine)
    yield pack, engine, tmp_path / "stories"
    engine.dispose()


def run(setup: tuple[BeatPack, Any, Path], answers: dict[str, Any], pack: BeatPack | None = None):  # type: ignore[no-untyped-def]
    base, engine, _ = setup
    pack = pack or base
    store = _hall(engine)
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = (
        Scout(pack.sources, pack.index, store, x=x)
        .sweep(datetime(2026, 11, 24, tzinfo=UTC), NOW)
        .candidates
    )
    model = ScriptedModel(answers)
    pipeline = Pipeline.open(pack, engine, model, model)
    return pipeline.process(candidate, NOW), engine, model


def test_a_clean_story_is_written_verified_and_queued_for_a_person(setup) -> None:  # type: ignore[no-untyped-def]
    result, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    assert result.action == "queued"
    story = stored(engine, result.story_id)  # validates against the schema
    assert not setup[2].exists()  # the row is the story: no file at queue time (ADR 0033)
    assert story.frontmatter.status == "queued"
    assert [c.verdict for c in story.frontmatter.claims] == ["pass", "pass", "pass"]
    assert {s.id for s in story.frontmatter.sources} == {COUNCIL, MAYOR}
    assert story.frontmatter.schema_version == 3 and story.frontmatter.author == "agent"
    assert story.frontmatter.label is None  # the example's voice sets no opinion
    assert "ai_disclosure" not in story.frontmatter.model_dump()  # no disclosure (ADR 0038)
    assert StoryLedger(engine).get(story.frontmatter.id) is not None
    statuses = [e.status for e in EventLog(engine).history(story.frontmatter.id)]
    assert statuses == ["planned", "researched", "drafted", "verified", "queued"]


def test_auto_approval_is_ignored_while_the_verifier_is_v1(setup) -> None:  # type: ignore[no-untyped-def]
    base, _, _ = setup
    auto = replace(base, beat=base.beat.model_copy(update={"approval": "auto"}))
    result, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]}, pack=auto)
    assert result.action == "queued"
    assert stored(engine, result.story_id).frontmatter.status == "queued"
    last = EventLog(engine).history(result.story_id)[-1]
    assert last.status == "queued" and "verifier v1" in last.note["human_reasons"][0]


def test_a_fabricated_quote_is_revised_away(setup) -> None:  # type: ignore[no-untyped-def]
    result, engine, model = run(
        setup, {"desk.decide": [PITCH], "writer.write": [FABRICATED], "writer.revise": [STORY]}
    )
    assert result.action == "queued"
    revise: ModelTask = next(t for t in model.tasks if t.name == "writer.revise")
    assert "We will win this vote" in revise.data[1].text  # the verifier's problem, as data
    statuses = [e.status for e in EventLog(engine).history(result.story_id)]
    assert statuses == [
        "planned",
        "researched",
        "drafted",
        "fixable",
        "revised",
        "verified",
        "queued",
    ]


def test_a_quote_still_fabricated_after_two_revisions_is_blocked(setup) -> None:  # type: ignore[no-untyped-def]
    answers = {"desk.decide": [PITCH], "writer.write": [FABRICATED],
               "writer.revise": [FABRICATED, FABRICATED]}  # fmt: skip
    result, engine, _ = run(setup, answers)
    assert result.action == "blocked"
    story = stored(engine, result.story_id)
    assert story.frontmatter.status == "queued"  # waits for a person; never approved
    last = EventLog(engine).history(result.story_id)[-1]
    assert last.status == "queued" and last.note["blocked"] is True
    assert any("We will win this vote" in p for p in last.note["problems"])


PLACEHOLDER = (
    "Add 3 to 5 articles you admire here, or link them. Examples teach voice better than rules."
)
EXAMPLES = "Residents packed the chamber and stayed long after the vote."
COPYING = {**STORY, "body": STORY["body"] + "\n\nResidents packed the chamber and stayed long."}


def test_a_story_that_copies_the_voice_examples_is_revised_away(setup) -> None:  # type: ignore[no-untyped-def]
    """ADR 0055: the copy guard sends the story back to the writer, naming the words."""
    base, _, _ = setup
    assert PLACEHOLDER in base.style
    voiced = replace(base, style=base.style.replace(PLACEHOLDER, EXAMPLES))
    answers = {"desk.decide": [PITCH], "writer.write": [COPYING], "writer.revise": [STORY]}
    result, _, model = run(setup, answers, pack=voiced)
    assert result.action == "queued"
    revise: ModelTask = next(t for t in model.tasks if t.name == "writer.revise")
    assert "Residents packed the chamber and stayed long" in revise.data[1].text


def test_a_story_still_copying_after_two_revisions_is_blocked(setup) -> None:  # type: ignore[no-untyped-def]
    base, _, _ = setup
    voiced = replace(base, style=base.style.replace(PLACEHOLDER, EXAMPLES))
    answers = {"desk.decide": [PITCH], "writer.write": [COPYING],
               "writer.revise": [COPYING, COPYING]}  # fmt: skip
    result, engine, _ = run(setup, answers, pack=voiced)
    assert result.action == "blocked"
    last = EventLog(engine).history(result.story_id)[-1]
    assert any("example articles" in p for p in last.note["problems"])


def test_a_desk_skip_writes_nothing(setup) -> None:  # type: ignore[no-untyped-def]
    skip = {**PITCH, "action": "skip", "story_type": None, "angle": None}
    result, _, model = run(setup, {"desk.decide": [skip]})
    assert (result.action, result.story_id) == ("skipped", None)
    assert [t.name for t in model.tasks] == ["desk.decide"]
    assert not setup[2].exists()


def test_a_follow_up_links_the_story_it_follows(setup) -> None:  # type: ignore[no-untyped-def]
    first, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    _, _, _ = setup
    earlier = stored(engine, first.story_id).frontmatter.id
    follow = {
        **PITCH,
        "action": "follow_up",
        "story_type": "follow_up",
        "follows": earlier,
        "evidence_ids": [NEWS],
    }  # fmt: skip  (the earlier story already cites the rest)
    pack = load_beat(CITY_HALL)
    store = _hall(engine)
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = (
        Scout(pack.sources, pack.index, store, x=x)
        .sweep(datetime(2026, 11, 24, tzinfo=UTC), NOW)
        .candidates
    )
    claims = [{"text": "Mayor Maria Alvarez says the delay gives residents time", "via": [NEWS]}]
    body = "Mayor Maria Alvarez says the delay gives residents more time to weigh in."
    model = ScriptedModel({"desk.decide": [follow],
                           "writer.write": [{**STORY, "headline": "Mayor: not done yet",
                                             "dek": "Alvarez wrote on X.", "body": body,
                                             "claims": claims}]})  # fmt: skip
    result = Pipeline.open(pack, engine, model, model).process(candidate, NOW)
    assert result.story_id is not None
    frontmatter = stored(engine, result.story_id).frontmatter
    assert frontmatter.related == [earlier] and frontmatter.type == "follow_up"
    assert frontmatter.claims[0].verdict == "needs_review"  # one medium-trust source


def test_a_blocked_story_says_so_in_its_own_record(setup) -> None:  # type: ignore[no-untyped-def]
    answers = {"desk.decide": [PITCH], "writer.write": [FABRICATED],
               "writer.revise": [FABRICATED, FABRICATED]}  # fmt: skip
    result, engine, _ = run(setup, answers)
    review = stored(engine, result.story_id).frontmatter.review
    assert review is not None and review.outcome == "block"
    assert any("We will win this vote" in p for p in review.problems)
    assert review.needs_human and "verifier v1" in review.needs_human[0]
    statuses = [e.status for e in EventLog(engine).history(result.story_id)]
    assert statuses == ["planned", "researched", "drafted", "fixable", "revised", "fixable",
                        "revised", "queued"]  # fmt: skip
    assert "verified" not in statuses


def test_a_clean_story_records_its_review_too(setup) -> None:  # type: ignore[no-untyped-def]
    result, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    review = stored(engine, result.story_id).frontmatter.review
    assert review is not None and (review.outcome, review.problems) == ("pass", [])


def test_a_vanished_data_row_blocks_on_the_first_pass(setup) -> None:  # type: ignore[no-untyped-def]
    """The mayor's row exists when the story is written and is gone when it's verified."""
    from newsroom_agents.verifier import Verifier

    base, engine, _ = setup
    store = _hall(engine)
    assert base.sources.x_fixture
    x = FixtureXSource(base.root / base.sources.x_fixture)
    [candidate] = (
        Scout(base.sources, base.index, store, x=x)
        .sweep(datetime(2026, 11, 24, tzinfo=UTC), NOW)
        .candidates
    )
    model = ScriptedModel({"desk.decide": [PITCH], "writer.write": [STORY]})
    pipeline = Pipeline.open(base, engine, model, model)

    class Vanished:
        def __getattr__(self, name: str) -> Any:
            return getattr(pipeline.facts, name)

        def get_record(self, table: str, key: str) -> Any:
            return (
                None
                if (table, key) == ("people", "1234")
                else pipeline.facts.get_record(table, key)
            )

    pipeline.verifier = Verifier(Vanished())
    result = pipeline.process(candidate, NOW)
    assert result.action == "blocked"
    assert [t.name for t in model.tasks] == ["desk.decide", "writer.write"]  # no revision
    assert result.story_id is not None
    statuses = [e.status for e in EventLog(engine).history(result.story_id)]
    assert statuses == ["planned", "researched", "drafted", "queued"]


def test_a_failure_mid_run_ends_the_chain_and_stores_nothing(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_agents.models import ModelError

    _, engine, _ = setup
    with pytest.raises(ModelError):
        run(setup, {"desk.decide": [PITCH], "writer.write": []})
    rows = engine.connect().exec_driver_sql("SELECT story_id, status, note FROM story_events").all()
    assert rows[-1][1] == "rejected" and "error" in rows[-1][2]
    assert not setup[2].exists()


def test_naive_times_are_refused(setup) -> None:  # type: ignore[no-untyped-def]
    base, engine, _ = setup
    pipeline = Pipeline.open(base, engine, ScriptedModel({}), ScriptedModel({}))
    with pytest.raises(ValueError, match="time zone"):
        pipeline.process(None, datetime(2026, 11, 24))  # type: ignore[arg-type]


def test_a_failure_after_the_ledger_save_undoes_the_row(setup, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    original = EventLog.record

    def broken(self: EventLog, story_id: str, status: str, *args: Any, **kwargs: Any) -> None:
        if status == "queued":
            raise RuntimeError("log unavailable")
        original(self, story_id, status, *args, **kwargs)

    monkeypatch.setattr(EventLog, "record", broken)
    _, engine, _ = setup
    with pytest.raises(RuntimeError, match="log unavailable"):
        run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    assert not setup[2].exists()  # no story file is ever written at queue time
    count = engine.connect().exec_driver_sql("SELECT count(*) FROM stories").scalar()
    assert count == 0


def test_the_original_error_survives_a_failing_log(setup, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    original = EventLog.record

    def broken(self: EventLog, story_id: str, status: str, *args: Any, **kwargs: Any) -> None:
        if status == "rejected":
            raise RuntimeError("log down too")
        original(self, story_id, status, *args, **kwargs)

    monkeypatch.setattr(EventLog, "record", broken)
    from newsroom_agents.models import ModelError

    with pytest.raises(ModelError):
        run(setup, {"desk.decide": [PITCH], "writer.write": []})


def test_evidence_a_quote_comes_from_is_always_a_listed_source(setup) -> None:  # type: ignore[no-untyped-def]
    no_mayor_claim = {**STORY, "claims": STORY["claims"][:2]}  # the mayor's quote, but no claim
    result, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [no_mayor_claim]})
    assert MAYOR in {s.id for s in stored(engine, result.story_id).frontmatter.sources}


THREAD = "thread/event-transit-budget-vote"


def _again(
    setup: Any, engine: Any, desk_answer: dict[str, Any], pack: BeatPack | None = None
) -> Any:
    """The same candidate a second time, with a new desk answer and a follow-up story."""
    _, _, _ = setup
    pack = pack or load_beat(CITY_HALL)
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = (
        Scout(pack.sources, pack.index, _hall(engine), x=x)
        .sweep(datetime(2026, 11, 24, tzinfo=UTC), NOW)
        .candidates
    )
    claims = [{"text": "Mayor Maria Alvarez says the delay gives residents time", "via": [NEWS]}]
    body = "Mayor Maria Alvarez says the delay gives residents more time to weigh in."
    model = ScriptedModel({"desk.decide": [desk_answer],
                           "writer.write": [{**STORY, "headline": "Mayor: not done yet",
                                             "dek": "Alvarez wrote on X.", "body": body,
                                             "claims": claims}]})  # fmt: skip
    return Pipeline.open(pack, engine, model, model).process(candidate, NOW)


def test_a_new_story_starts_the_thread_of_its_event(setup) -> None:  # type: ignore[no-untyped-def]
    result, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    assert stored(engine, result.story_id).frontmatter.thread == THREAD


def test_a_pitch_on_an_existing_thread_becomes_a_follow_up(setup) -> None:  # type: ignore[no-untyped-def]
    first, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    earlier = stored(engine, first.story_id).frontmatter.id
    result = _again(setup, engine, {**PITCH, "evidence_ids": [NEWS]})  # the desk says "new story"
    frontmatter = stored(engine, result.story_id).frontmatter
    assert (frontmatter.type, frontmatter.related, frontmatter.thread) == (
        "follow_up", [earlier], THREAD)  # fmt: skip
    planned = next(e for e in EventLog(engine).history(result.story_id) if e.status == "planned")
    assert planned.note["action"] == "follow_up" and planned.note["thread"] == THREAD
    assert "thread" in planned.note["reason"]


def _decision(
    action: str = "pitch", story_type: str = "breaking", follows: str | None = None
) -> Any:
    from newsroom_agents.desk import DeskDecision

    return DeskDecision(action, "News.", story_type, "An angle.", follows, (NEWS,))  # type: ignore[arg-type]


def _candidate(*entities: str) -> Any:
    from newsroom_agents.scout import Candidate

    return Candidate(tuple(sorted(entities)), (NEWS,), NOW, NOW, "high")


@pytest.mark.parametrize(
    ("entities", "decision", "threads", "expected"),
    [
        # A thread with no story yet: the decision stands, the story starts the thread.
        (["event/a", "person/p"], _decision(), {}, ("thread/event-a", "pitch", None, "breaking")),
        # Two anchors: the thread with our most recent story wins (threads are newest first).
        (["event/a", "event/b"], _decision(), {"st_2": "thread/event-b", "st_1": "thread/event-a"},
         ("thread/event-b", "follow_up", "st_2", "follow_up")),
        # A follow-up of a story off the thread is pointed at the thread's latest.
        (["event/a"], _decision("follow_up", "follow_up", "st_x"),
         {"st_x": None, "st_1": "thread/event-a"},
         ("thread/event-a", "follow_up", "st_1", "follow_up")),
        # A follow-up of an older story on the same thread is the desk's call.
        (["event/a"], _decision("follow_up", "follow_up", "st_1"),
         {"st_2": "thread/event-a", "st_1": "thread/event-a"},
         ("thread/event-a", "follow_up", "st_1", "follow_up")),
        # A preview on a running thread stays a preview; only "breaking" becomes a follow-up.
        (["event/a"], _decision("pitch", "preview"), {"st_1": "thread/event-a"},
         ("thread/event-a", "follow_up", "st_1", "preview")),
        # No anchor: a follow-up inherits the thread of the story it follows.
        (["person/p"], _decision("follow_up", "follow_up", "st_1"), {"st_1": "thread/event-a"},
         ("thread/event-a", "follow_up", "st_1", "follow_up")),
        (["person/p"], _decision(), {"st_1": "thread/event-a"}, (None, "pitch", None, "breaking")),
    ],
)  # fmt: skip
def test_the_thread_rule(setup, entities, decision, threads, expected) -> None:  # type: ignore[no-untyped-def]
    pack, engine, _ = setup
    pipeline = Pipeline.open(pack, engine, ScriptedModel({}), ScriptedModel({}))
    thread, out = pipeline._thread(_candidate(*entities), decision, threads)
    assert (thread, out.action, out.follows, out.story_type) == expected


def test_a_blocked_story_does_not_anchor_its_thread(setup) -> None:  # type: ignore[no-untyped-def]
    answers = {"desk.decide": [PITCH], "writer.write": [FABRICATED],
               "writer.revise": [FABRICATED, FABRICATED]}  # fmt: skip
    first, engine, _ = run(setup, answers)
    assert first.action == "blocked"
    result = _again(setup, engine, {**PITCH, "evidence_ids": [NEWS]})
    frontmatter = stored(engine, result.story_id).frontmatter
    assert frontmatter.type == "brief" and not frontmatter.related  # one source: a brief
    assert frontmatter.thread == THREAD


def test_the_writer_always_sees_the_story_it_follows(setup, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    first, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    earlier = stored(engine, first.story_id).frontmatter.id
    original = Pipeline._coverage

    def crowded(self: Pipeline, entities: Any, *more: Any) -> Any:  # pushed off the list
        _, cited, threads = original(self, entities, *more)
        return [], cited, threads

    monkeypatch.setattr(Pipeline, "_coverage", crowded)
    _, _, _ = setup
    pack = load_beat(CITY_HALL)
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = Scout(pack.sources, pack.index, _hall(engine), x=x).sweep(
        datetime(2026, 11, 24, tzinfo=UTC), NOW).candidates  # fmt: skip
    model = ScriptedModel({"desk.decide": [{**PITCH, "evidence_ids": [NEWS]}]})
    with pytest.raises(Exception, match="no scripted answer"):  # stop at the writer
        Pipeline.open(pack, engine, model, model).process(candidate, NOW)
    write = next(t for t in model.tasks if t.name == "writer.write")
    assert any(item.id == earlier for item in write.data)


def test_a_skip_on_a_thread_stays_a_skip(setup) -> None:  # type: ignore[no-untyped-def]
    run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    _, engine, _ = setup
    skip = {**PITCH, "action": "skip", "story_type": None, "angle": None, "evidence_ids": [NEWS]}
    assert _again(setup, engine, skip).action == "skipped"


def test_a_beat_can_turn_threads_off(setup) -> None:  # type: ignore[no-untyped-def]
    base, _, _ = setup
    none = replace(base, beat=base.beat.model_copy(update={"thread_kinds": []}))
    first, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]}, pack=none)
    assert stored(engine, first.story_id).frontmatter.thread is None
    result = _again(setup, engine, {**PITCH, "evidence_ids": [NEWS]}, pack=none)
    assert (
        stored(engine, result.story_id).frontmatter.type == "brief"
    )  # nothing to follow; one source


def test_a_story_from_before_threads_still_anchors_its_event(setup) -> None:  # type: ignore[no-untyped-def]
    base, _, _ = setup
    unthreaded = replace(base, beat=base.beat.model_copy(update={"thread_kinds": []}))
    first, engine, _ = run(
        setup, {"desk.decide": [PITCH], "writer.write": [STORY]}, pack=unthreaded
    )
    assert stored(engine, first.story_id).frontmatter.thread is None  # as slice 4 wrote them
    result = _again(setup, engine, {**PITCH, "evidence_ids": [NEWS]})
    frontmatter = stored(engine, result.story_id).frontmatter
    assert frontmatter.type == "follow_up" and frontmatter.related == [first.story_id]
    assert frontmatter.thread == THREAD


def test_a_preview_on_a_running_thread_is_a_valid_story(setup) -> None:  # type: ignore[no-untyped-def]
    first, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    result = _again(setup, engine, {**PITCH, "story_type": "preview", "evidence_ids": [NEWS]})
    frontmatter = stored(engine, result.story_id).frontmatter  # validates against the story schema
    assert (frontmatter.type, frontmatter.related) == ("preview", [first.story_id])


def test_a_search_result_is_never_listed_as_where_a_quote_came_from(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_agents.verifier import Verification
    from newsroom_agents.writer import Draft, DraftClaim
    from newsroom_memory.evidence import EvidenceItem, StoredEvidence

    pack, engine, _ = setup
    pipeline = Pipeline.open(pack, engine, ScriptedModel({}), ScriptedModel({}))
    mayor = StoredEvidence("ev_mayor", EvidenceItem("https://x.com/m/1", "x_post", "high",
                           "We're not done yet.", "@MayorAlvarez", None, NOW), NOW)  # fmt: skip
    snippet = StoredEvidence("ev_hit", EvidenceItem("https://news.example/x", "search_result",
                             "low", "Alvarez: We're not done yet.", "news.example", None, NOW),
                             NOW)  # fmt: skip
    draft = Draft("Mayor: not done", "Dek.", '"We\'re not done yet," she wrote.',
                  (DraftClaim("The mayor wrote she is not done", ("ev_mayor",)),))  # fmt: skip
    verification = Verification("pass", (), (), ("v1",))
    candidate = _candidate("person/maria-alvarez")
    pool = {"ev_mayor": mayor, "ev_hit": snippet}
    story = pipeline._story("st_01JE0000000000000000000000", NOW, candidate, "breaking", draft,
                            verification, pool, None, None)  # fmt: skip
    assert [s.id for s in story.frontmatter.sources] == ["ev_mayor"]


def test_only_what_we_published_is_compared_with_a_new_story(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_memory.ledger import StoryLedger

    first, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    pack, _, _ = setup
    pipeline = Pipeline.open(pack, engine, ScriptedModel({}), ScriptedModel({}))
    entities = ("event/transit-budget-vote",)
    assert pipeline._published_claims(entities) == []  # queued: not something we published
    stored = StoryLedger(engine).get(first.story_id)
    assert stored is not None
    approved = stored.frontmatter.model_copy(update={"status": "approved"})
    StoryLedger(engine).save(approved, stored.body)  # approved, but nothing went live
    assert pipeline._published_claims(entities) == []
    live = stored.frontmatter.model_validate(
        stored.frontmatter.model_dump(mode="json", exclude_none=True)
        | {"status": "approved", "channels": {"site_markdown": {"status": "published"}}}
    )
    StoryLedger(engine).save(live, stored.body)  # approved, and a channel went live
    assert len(pipeline._published_claims(entities)) == len(live.claims)
    published = stored.frontmatter.model_copy(update={"status": "published"})
    StoryLedger(engine).save(published, stored.body)
    past = pipeline._published_claims(entities)
    assert [p.text for p in past] == [c.text for c in published.claims]
    assert past[0].id == f"{first.story_id}#0" and past[0].header.startswith("our story")


def test_the_editor_flags_sentences_and_the_writer_fixes_only_those(setup) -> None:  # type: ignore[no-untyped-def]
    flagged = "The plan cleared committee 7-2 on Nov. 17."
    notes = {"readability": 3, "line": 3,
             "issues": [{"sentence": flagged, "label": "buried_news"}]}  # fmt: skip
    edited = {**STORY, "headline": "Council vote moves to March 12"}
    pack, engine, _ = setup
    answers: dict[str, Any] = {"desk.decide": [PITCH], "writer.write": [STORY],
                               "judge.writing": [notes], "writer.edit": [edited]}  # fmt: skip
    model = ScriptedModel(answers)
    store = _hall(engine)
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = Scout(pack.sources, pack.index, store, x=x).sweep(
        datetime(2026, 11, 24, tzinfo=UTC), NOW).candidates  # fmt: skip
    pipeline = Pipeline.open(pack, engine, model, model, editor=model)
    result = pipeline.process(candidate, NOW)
    edit = next(t for t in model.tasks if t.name == "writer.edit")
    assert any(flagged in d.text and "buried_news" in d.text for d in edit.data)
    assert result.story_id is not None
    assert stored(engine, result.story_id).frontmatter.headline == "Council vote moves to March 12"
    statuses = [e.status for e in EventLog(engine).history(result.story_id)]
    assert statuses[:4] == ["planned", "researched", "drafted", "edited"]


def test_a_clean_draft_is_not_edited(setup) -> None:  # type: ignore[no-untyped-def]
    clean = {"readability": 5, "line": 5, "issues": []}
    pack, engine, _ = setup
    model = ScriptedModel({"desk.decide": [PITCH], "writer.write": [STORY],
                           "judge.writing": [clean]})  # fmt: skip
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = Scout(pack.sources, pack.index, _hall(engine), x=x).sweep(
        datetime(2026, 11, 24, tzinfo=UTC), NOW).candidates  # fmt: skip
    Pipeline.open(pack, engine, model, model, editor=model).process(candidate, NOW)
    assert not any(t.name == "writer.edit" for t in model.tasks)


# --- thin material: a lead, a brief, or a story (spec: tweets are leads, not facts) ---


def _store(engine: Any, url: str, kind: str, trust: str, source: str, text: str) -> str:
    from newsroom_memory.evidence import EvidenceItem

    return _hall(engine).add(EvidenceItem(url, kind, trust, text, source, None, NOW), NOW)  # type: ignore[arg-type]


def test_one_source_with_the_beats_data_becomes_a_brief(setup) -> None:  # type: ignore[no-untyped-def]
    council_only = {**STORY, "body": "The full council vote on the transit budget moves to "
                    "March 12, the council said.\n\nThe plan cleared committee 7-2 on Nov. 17.",
                    "claims": STORY["claims"][:2]}  # fmt: skip
    result, engine, model = run(setup, {"desk.decide": [{**PITCH, "evidence_ids": [COUNCIL]}],
                                   "writer.write": [council_only]})  # fmt: skip
    write = next(t for t in model.tasks if t.name == "writer.write")
    assert "Story type: brief" in write.request and "about 60 words" in write.request
    assert stored(engine, result.story_id).frontmatter.type == "brief"


def test_one_low_trust_source_and_no_data_is_a_lead_not_a_story(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_agents.scout import Candidate

    pack, engine, _ = setup
    ev = _store(engine, "https://x.com/rumor/1", "x_post", "medium", "@CityHallNews",
                "Word is the parks director may resign.")  # fmt: skip
    candidate = Candidate(("org/parks-board-example",), (ev,), NOW, NOW, "medium")
    pitch = {**PITCH, "evidence_ids": [ev]}
    model = ScriptedModel({"desk.decide": [pitch]})
    result = Pipeline.open(pack, engine, model, model).process(candidate, NOW)
    assert result.action == "skipped" and "lead" in result.reason
    assert not any(t.name == "writer.write" for t in model.tasks)


def test_two_independent_sources_make_a_full_story(setup) -> None:  # type: ignore[no-untyped-def]
    result, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    assert stored(engine, result.story_id).frontmatter.type == "breaking"


def test_a_thin_follow_up_keeps_its_type_and_is_kept_short(setup, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    requests: list[str] = []
    original = ScriptedModel.complete

    def spy(self: ScriptedModel, task: ModelTask) -> Any:
        if task.name == "writer.write":
            requests.append(task.request)
        return original(self, task)

    monkeypatch.setattr(ScriptedModel, "complete", spy)
    _, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    result = _again(setup, engine, {**PITCH, "evidence_ids": [NEWS]})
    assert stored(engine, result.story_id).frontmatter.type == "follow_up"
    assert "about 60 words" in requests[-1]


def _single(setup: Any, entities: tuple[str, ...], trust: str, kind: str = "x_post") -> Any:
    from newsroom_agents.scout import Candidate

    pack, engine, _ = setup
    ev = _store(engine, f"https://x.com/someone/{trust}{kind}", kind, trust, "@Someone",
                "The mayor may present a new plan.")  # fmt: skip
    candidate = Candidate(entities, (ev,), NOW, NOW, "medium")
    model = ScriptedModel({"desk.decide": [{**PITCH, "evidence_ids": [ev]}],
                           "writer.write": [STORY]})  # fmt: skip
    try:
        return Pipeline.open(pack, engine, model, model).process(candidate, NOW), model
    except Exception as exc:  # past the sourcing rule: the scripted story doesn't fit this lead
        return exc, model


def test_a_rumor_about_someone_the_data_knows_is_still_a_lead(setup) -> None:  # type: ignore[no-untyped-def]
    result, _ = _single(setup, ("person/maria-alvarez",), "medium")
    assert result.action == "skipped" and "lead" in result.reason


def test_one_source_with_data_on_the_storys_event_is_kept_short(setup) -> None:  # type: ignore[no-untyped-def]
    _, model = _single(setup, ("event/transit-budget-vote",), "medium")
    write = next(t for t in model.tasks if t.name == "writer.write")
    assert "Story type: brief" in write.request


def test_only_search_results_are_a_lead(setup) -> None:  # type: ignore[no-untyped-def]
    result, _ = _single(setup, ("event/transit-budget-vote",), "high", kind="search_result")
    assert result.action == "skipped" and "lead" in result.reason


def test_an_edit_that_changes_a_quote_is_still_caught(setup) -> None:  # type: ignore[no-untyped-def]
    notes = {"readability": 3, "line": 3,
             "issues": [{"sentence": "The plan cleared committee 7-2 on Nov. 17.",
                         "label": "buried_news"}]}  # fmt: skip
    answers: dict[str, Any] = {"desk.decide": [PITCH], "writer.write": [STORY],
                               "judge.writing": [notes], "writer.edit": [FABRICATED],
                               "writer.revise": [FABRICATED, FABRICATED]}  # fmt: skip
    pack, engine, _ = setup
    model = ScriptedModel(answers)
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = Scout(pack.sources, pack.index, _hall(engine), x=x).sweep(
        datetime(2026, 11, 24, tzinfo=UTC), NOW).candidates  # fmt: skip
    result = Pipeline.open(pack, engine, model, model, editor=model).process(candidate, NOW)
    assert result.action == "blocked" and "We will win this vote" in result.reason


def test_an_unusable_editor_is_skipped_and_a_spent_budget_stops_the_run(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_agents.budget import BudgetReached

    pack, engine, _ = setup
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = Scout(pack.sources, pack.index, _hall(engine), x=x).sweep(
        datetime(2026, 11, 24, tzinfo=UTC), NOW).candidates  # fmt: skip
    model = ScriptedModel({"desk.decide": [PITCH], "writer.write": [STORY]})  # no judge answer
    result = Pipeline.open(pack, engine, model, model, editor=model).process(candidate, NOW)
    assert result.action == "queued" and result.story_id
    assert "edit_skipped" in [e.status for e in EventLog(engine).history(result.story_id)]

    class Spent:
        def complete(self, task: ModelTask) -> Any:
            raise BudgetReached("judge.writing: daily model budget reached")

    # The first story cites the council and mayor posts; the news post is still choosable.
    claims = [{"text": "Mayor Maria Alvarez says the delay gives residents time", "via": [NEWS]}]
    news_story = {**STORY, "body": "Mayor Maria Alvarez says the delay gives residents more "
                  "time to weigh in.", "claims": claims}  # fmt: skip
    model2 = ScriptedModel({"desk.decide": [{**PITCH, "evidence_ids": [NEWS]}],
                            "writer.write": [news_story]})  # fmt: skip
    pipeline = Pipeline.open(pack, engine, model2, model2, editor=Spent())
    with pytest.raises(BudgetReached):
        pipeline.process(candidate, NOW)


def test_a_pipeline_with_a_judge_sets_up_every_check(setup) -> None:  # type: ignore[no-untyped-def]
    pack, engine, _ = setup
    model = ScriptedModel({})
    pipeline = Pipeline.open(pack, engine, model, model, judge=model)
    from newsroom_agents.writer import Draft

    result = pipeline.verifier.verify(Draft("h", "d", "b", ()), {})
    assert result.fully_checked


def test_two_low_trust_strangers_are_still_a_lead(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_agents.scout import Candidate

    pack, engine, _ = setup
    a = _store(engine, "https://x.com/a/1", "x_post", "low", "@StrangerA", "The vote moved.")
    b = _store(engine, "https://x.com/b/2", "x_post", "low", "@StrangerB", "The vote moved!")
    candidate = Candidate(("event/transit-budget-vote",), (a, b), NOW, NOW, "low")
    model = ScriptedModel({"desk.decide": [{**PITCH, "evidence_ids": [a, b]}]})
    result = Pipeline.open(pack, engine, model, model).process(candidate, NOW)
    assert result.action == "skipped" and "lead" in result.reason


def test_a_supplied_decision_obeys_the_desks_rules(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_agents.desk import DeskDecision
    from newsroom_agents.models import ModelError
    from newsroom_agents.scout import Candidate

    _, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    pack, _, _ = setup
    pipeline = Pipeline.open(pack, engine, ScriptedModel({}), ScriptedModel({}))
    candidate = Candidate(("event/transit-budget-vote",), (COUNCIL, MAYOR), NOW, NOW, "high")
    with pytest.raises(ValueError, match="own evidence"):
        pipeline.process(candidate, NOW, DeskDecision("pitch", "r", "breaking", "A.", None,
                                                      (NEWS,)))  # fmt: skip
    with pytest.raises(ModelError, match="pitch is a new story"):
        pipeline.process(candidate, NOW, DeskDecision("pitch", "r", "follow_up", "A.", None,
                                                      (COUNCIL,)))  # fmt: skip
    # Everything it would use is already cited by our story: nothing new to write.
    covered = pipeline.process(candidate, NOW, DeskDecision("pitch", "r", "breaking", "A.", None,
                                                            (COUNCIL, MAYOR)))  # fmt: skip
    assert covered.action == "skipped" and "cited" in covered.reason


def test_the_story_types_template_reaches_the_writer(setup) -> None:  # type: ignore[no-untyped-def]
    _, _, model = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    write = next(t for t in model.tasks if t.name == "writer.write")
    assert "Template for this story type" in write.system and "Inverted pyramid" in write.system


# --- single_source_briefs: one medium-trust outlet makes a brief, when the beat says so ---


def _with_single_source_briefs(setup: Any) -> Any:
    from dataclasses import replace as swap

    pack, engine, _ = setup
    beat = pack.beat.model_copy(update={"single_source_briefs": True})
    return swap(pack, beat=beat), engine, setup[2]


def test_by_default_one_medium_trust_outlet_is_a_lead(setup) -> None:  # type: ignore[no-untyped-def]
    assert not setup[0].beat.single_source_briefs
    result, _ = _single(setup, ("person/maria-alvarez",), "medium", kind="article")
    assert result.action == "skipped" and "lead" in result.reason


def test_with_the_setting_one_medium_trust_outlet_makes_a_thin_brief(setup) -> None:  # type: ignore[no-untyped-def]
    _, model = _single(_with_single_source_briefs(setup), ("person/maria-alvarez",), "medium",
                       kind="article")  # fmt: skip
    write = next(t for t in model.tasks if t.name == "writer.write")
    assert "Story type: brief" in write.request and "about 60 words" in write.request


def test_with_the_setting_low_trust_and_search_results_are_still_leads(setup) -> None:  # type: ignore[no-untyped-def]
    on = _with_single_source_briefs(setup)
    result, _ = _single(on, ("person/maria-alvarez",), "low")
    assert result.action == "skipped" and "lead" in result.reason
    result, _ = _single(on, ("person/maria-alvarez",), "medium", kind="search_result")
    assert result.action == "skipped" and "lead" in result.reason


def test_a_single_source_brief_is_thin_so_never_published_alone(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_agents.desk import DeskDecision

    pack, engine, _ = _with_single_source_briefs(setup)
    ev = _store(engine, "https://news.example/one", "article", "medium", "One Outlet",
                "The mayor may present a new plan.")  # fmt: skip
    pipeline = Pipeline.open(pack, engine, ScriptedModel({}), ScriptedModel({}))
    from newsroom_agents.scout import Candidate

    candidate = Candidate(("person/maria-alvarez",), (ev,), NOW, NOW, "medium")
    decision = DeskDecision("pitch", "r", "breaking", "The mayor may present a plan.", None, (ev,))
    stored = [_hall(engine).get(ev)]
    decided, lead, thin = pipeline._sourcing(candidate, decision, stored)  # type: ignore[arg-type]
    assert (decided.story_type, lead, thin) == ("brief", "", True)


# --- corroboration: a one-outlet story looks for a second outlet first (ADR 0030) ---


class _FakeCorroborator:
    def __init__(self, engine: Any, urls: list[str]) -> None:
        self.engine, self.urls, self.asked = engine, urls, []  # type: ignore[var-annotated]
        self.options: list[tuple[tuple[str, ...], bool]] = []  # searches, may it search

    def find(self, angle: str, subjects: tuple[str, ...], have: list[Any], now: Any,
             exclude: frozenset[str] = frozenset(),
             searches: Callable[[], tuple[str, ...]] | None = None,
             search: bool = True) -> Any:  # fmt: skip
        from newsroom_agents.corroborate import Corroboration

        self.asked.append((angle, subjects, [e.id for e in have]))
        # As the real one: the perspective step is asked only when a search would run.
        self.options.append((searches() if searches and search else (), search))
        text = "The mayor may present a new plan."
        ids = tuple(_store(self.engine, u, "article", "medium", f"Outlet {n}", text)
                    for n, u in enumerate(self.urls))  # fmt: skip
        return Corroboration(ids, ())


def _one_outlet(setup: Any, corroborator: Any) -> Any:
    from newsroom_agents.scout import Candidate

    pack, engine, _ = setup
    ev = _store(engine, "https://news.example/one", "article", "medium", "One Outlet",
                "The mayor may present a new plan.")  # fmt: skip
    candidate = Candidate(("person/maria-alvarez",), (ev,), NOW, NOW, "medium")
    model = ScriptedModel({"desk.decide": [{**PITCH, "evidence_ids": [ev]}],
                           "writer.write": [STORY]})  # fmt: skip
    pipeline = Pipeline.open(pack, engine, model, model)
    pipeline.corroborator = corroborator
    try:
        return pipeline.process(candidate, NOW), model
    except Exception as exc:  # past the writer, the scripted story may not fit this material
        if not any(t.name == "writer.write" for t in model.tasks):
            raise
        return exc, model


def test_a_lead_that_finds_another_outlet_becomes_a_short_story_for_a_person(setup) -> None:  # type: ignore[no-untyped-def]
    """The added outlet is material for the writer and a source the verifier may find states
    the claims, but it never makes the story better sourced by the code's rule: the story stays
    thin (a brief, never published alone), so the one check that needs no model still holds."""
    corroborator = _FakeCorroborator(setup[1], ["https://other.example/two"])
    result, model = _one_outlet(setup, corroborator)
    [(angle, subjects, have)] = corroborator.asked
    assert angle == PITCH["angle"] and subjects == ("person/maria-alvarez",)
    write = next(t for t in model.tasks if t.name == "writer.write")
    assert "Story type: brief" in write.request
    assert any(b.id == have[0] for b in write.data)
    assert len([b for b in write.data if b.id.startswith("ev_")]) == 2
    if not isinstance(result, Exception):
        assert result.thin


def test_nothing_found_leaves_the_sourcing_rule_as_it_was(setup) -> None:  # type: ignore[no-untyped-def]
    result, _ = _one_outlet(setup, _FakeCorroborator(setup[1], []))
    assert result.action == "skipped" and "lead" in result.reason


def test_a_story_with_two_outlets_or_a_high_trust_one_isnt_corroborated(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_agents.desk import DeskDecision
    from newsroom_agents.scout import Candidate

    pack, engine, _ = setup
    corroborator = _FakeCorroborator(engine, ["https://other.example/two"])
    pipeline = Pipeline.open(pack, engine, ScriptedModel({}), ScriptedModel({}))
    pipeline.corroborator = corroborator
    one = _store(engine, "https://a.example/1", "article", "medium", "A", "A plan.")
    two = _store(engine, "https://b.example/1", "article", "medium", "B", "A plan.")
    official = _store(engine, "https://x.com/official/1", "x_post", "high", "@Official", "Plan.")
    for ids in [(one, two), (official,)]:
        candidate = Candidate(("person/maria-alvarez",), ids, NOW, NOW, "medium")
        decision = DeskDecision("pitch", "r", "breaking", "A plan.", None, ids)
        stored = [e for e in map(_hall(engine).get, ids) if e is not None]
        *_, added, tried = pipeline._corroborated(candidate, decision, stored, set(), NOW)
        assert added == frozenset() and not tried
    assert corroborator.asked == []
    # One medium outlet: it looks, and says so even when it finds nothing (for the notes).
    pipeline.corroborator = _FakeCorroborator(engine, [])
    candidate = Candidate(("person/maria-alvarez",), (one,), NOW, NOW, "medium")
    decision = DeskDecision("pitch", "r", "breaking", "A plan.", None, (one,))
    stored = [e for e in [_hall(engine).get(one)] if e is not None]
    *_, added, tried = pipeline._corroborated(candidate, decision, stored, set(), NOW)
    assert added == frozenset() and tried


def test_one_outlet_under_two_names_is_still_one_source(setup) -> None:  # type: ignore[no-untyped-def]
    """An outlet's feed calls it "The Herald"; a page found by search is stored under its
    site. Either way it's one owner, by website (ADR 0030)."""
    from newsroom_agents.verifier import owner

    _, engine, _ = setup
    feed = _store(engine, "https://www.herald.example/a", "article", "medium", "The Herald", "x")
    found = _store(engine, "https://news.herald.example/b", "article", "medium", "herald.example",
                   "x")  # fmt: skip
    a, b = (_hall(engine).get(e) for e in (feed, found))
    assert a and b and owner(a) == owner(b) == "herald.example"


def test_one_feed_linking_to_two_domains_is_one_source(setup) -> None:  # type: ignore[no-untyped-def]
    """A feed's items on bbc.co.uk and bbc.com share the feed's name: one outlet, not two."""
    from newsroom_agents.verifier import count_owners

    _, engine, _ = setup
    rows = [
        ("https://www.bbc.co.uk/news/1", "BBC News"),
        ("https://www.bbc.com/news/2", "BBC News"),
        ("https://www.herald.example/3", "Herald"),
    ]
    ids = [_store(engine, url, "article", "medium", name, "x") for url, name in rows]
    stored = [e for e in map(_hall(engine).get, ids) if e is not None]
    assert count_owners(stored[:2]) == 1
    assert count_owners(stored) == 2


def test_the_beats_editorial_line_and_news_judgment_reach_the_desk(setup) -> None:  # type: ignore[no-untyped-def]
    base, _, _ = setup
    line = "- Riders first: what city decisions mean for bus and train riders."
    styled = replace(base, style=f"{base.style}\n\n## Editorial line\n{line}\n", news="Votes.")
    _, _, model = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]}, pack=styled)
    desk = next(t for t in model.tasks if t.name == "desk.decide")
    assert desk.system.rstrip().endswith(line) and "Votes." in desk.system


NOTES = {
    "sources": [
        {"id": COUNCIL, "takeaways": [{"fact": "The council says the vote moves to March 12.",
                                       "quotes": []}]},
        {"id": MAYOR, "takeaways": [{"fact": "The mayor posted that she isn't done.",
                                     "quotes": ["We're not done yet.", "We will win."]}]},
    ],
    "summary": "The vote moves to March 12; the mayor says she isn't done.",
}  # fmt: skip


def _researched(setup, notes: list[dict[str, Any]], outline: list[dict[str, Any]] | None = None):  # type: ignore[no-untyped-def]
    pack, engine, _ = setup
    store = _hall(engine)
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = (
        Scout(pack.sources, pack.index, store, x=x)
        .sweep(datetime(2026, 11, 24, tzinfo=UTC), NOW)
        .candidates
    )
    answers = {"desk.decide": [PITCH], "writer.write": [STORY], "research.notes": notes}
    model = ScriptedModel({**answers, "outline": outline or []})
    planner = model if outline is not None else None
    pipeline = Pipeline.open(pack, engine, model, model, notes=model, outline=planner)
    return pipeline.process(candidate, NOW), engine, model


def test_every_story_keeps_its_research_notes_beside_its_row(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_memory.research import ResearchStore

    result, engine, _ = _researched(setup, [NOTES])
    assert result.action == "queued"
    research = ResearchStore(engine).get(result.story_id)
    assert research is not None and research.outline is None
    kept = research.notes
    assert kept is not None
    assert [s["id"] for s in kept["sources"]] == [COUNCIL, MAYOR]
    # A quote its source doesn't hold is dropped, and said so.
    assert kept["sources"][1]["takeaways"][0]["quotes"] == ["We're not done yet."]
    assert kept["dropped_quotes"] == ["We will win."]
    assert kept["corroborated"] == [] and kept["corroboration_tried"] is False
    story = stored(engine, result.story_id)
    assert "research" not in story.frontmatter.model_dump()  # never part of the story file
    statuses = [e.status for e in EventLog(engine).history(result.story_id)]
    assert statuses == ["planned", "researched", "noted", "drafted", "verified", "queued"]


def test_unusable_notes_never_cost_the_story(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_memory.research import ResearchStore

    result, engine, _ = _researched(setup, [])  # no answer: a model error
    assert result.action == "queued"
    assert ResearchStore(engine).get(result.story_id) is None
    history = EventLog(engine).history(result.story_id)
    assert [e.status for e in history][:3] == ["planned", "researched", "notes_skipped"]


def test_notes_that_cant_be_saved_never_cost_the_story(setup, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from newsroom_memory.research import ResearchStore

    def broken(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr(ResearchStore, "save", broken)
    result, engine, _ = _researched(setup, [NOTES])
    assert result.action == "queued"
    assert stored(engine, result.story_id).frontmatter.status == "queued"
    history = EventLog(engine).history(result.story_id)
    assert [e.status for e in history][-2:] == ["research_not_saved", "queued"]
    assert "disk full" in history[-2].note["reason"]


OUTLINE = {
    "lede": "The full council vote on the transit budget moves to March 12.",
    "points": [
        {"text": "The new date, from the council.", "via": [COUNCIL]},
        {"text": "The committee vote, 7-2.", "via": ["data:votes/5521"]},
    ],
}


def test_the_outline_is_its_own_step_kept_with_the_story_and_written_from(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_memory.research import ResearchStore

    result, engine, model = _researched(setup, [NOTES], [OUTLINE])
    assert result.action == "queued"
    research = ResearchStore(engine).get(result.story_id)
    assert research is not None and research.notes is not None
    assert research.outline == OUTLINE
    plan = next(t for t in model.tasks if t.name == "outline")
    assert "notes" in [u.id for u in plan.data]  # the notes guide the outline
    write = next(t for t in model.tasks if t.name == "writer.write")
    assert [u.id for u in write.data][:3] == ["angle", "notes", "outline"]
    assert "outline" not in write.schema["properties"]  # no second outline in the draft
    statuses = [e.status for e in EventLog(engine).history(result.story_id)]
    assert statuses[:5] == ["planned", "researched", "noted", "outlined", "drafted"]


def test_an_unusable_outline_leaves_the_writer_to_outline_its_own(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_memory.research import ResearchStore

    result, engine, model = _researched(setup, [NOTES], [])  # no answer: a model error
    assert result.action == "queued"
    research = ResearchStore(engine).get(result.story_id)
    assert research is not None and research.outline is None
    write = next(t for t in model.tasks if t.name == "writer.write")
    assert "outline" in write.schema["properties"]  # drafts its own, as before (ADR 0024)
    statuses = [e.status for e in EventLog(engine).history(result.story_id)]
    assert "outline_skipped" in statuses


def test_an_outline_with_a_bent_quote_falls_back_to_the_writers_own(setup) -> None:  # type: ignore[no-untyped-def]
    bent = {**OUTLINE, "lede": '"We will win this vote," the mayor said.'}
    result, engine, model = _researched(setup, [NOTES], [bent])
    assert result.action == "queued"
    write = next(t for t in model.tasks if t.name == "writer.write")
    assert "outline" in write.schema["properties"]
    skipped = [
        e for e in EventLog(engine).history(result.story_id) if e.status == "outline_skipped"
    ]
    assert "quote not in its sources" in skipped[0].note["reason"]


# --- auto-write off: the story waits after its research, as ready_to_write (ADR 0044) ---


def _waiting(setup, answers: dict[str, Any]):  # type: ignore[no-untyped-def]
    from newsroom_schema.beat import Writing

    base, engine, _ = setup
    pack = replace(base, beat=base.beat.model_copy(update={"writing": Writing(auto_write=False)}))
    store = _hall(engine)
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = (
        Scout(pack.sources, pack.index, store, x=x)
        .sweep(datetime(2026, 11, 24, tzinfo=UTC), NOW)
        .candidates
    )
    model = ScriptedModel(answers)
    pipeline = Pipeline.open(pack, engine, model, model, notes=model, outline=model)
    return pipeline, pipeline.process(candidate, NOW), model


WAIT = {"desk.decide": [PITCH], "research.notes": [NOTES], "outline": [OUTLINE],
        "writer.write": [STORY]}  # fmt: skip


def test_with_auto_write_off_a_story_waits_after_its_research(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_memory.research import ResearchStore

    _, result, model = _waiting(setup, WAIT)
    assert result.action == "ready" and result.verification is None
    assert not any(t.name == "writer.write" for t in model.tasks)  # nothing written yet
    engine = setup[1]
    story = stored(engine, result.story_id).frontmatter
    assert story.status == "ready_to_write" and story.headline == PITCH["angle"]
    assert story.claims == [] and {s.id for s in story.sources} == {COUNCIL, MAYOR}
    research = ResearchStore(engine).get(result.story_id)
    assert research is not None and research.outline == OUTLINE and research.notes
    assert research.plan is not None and research.plan["angle"] == PITCH["angle"]
    statuses = [e.status for e in EventLog(engine).history(result.story_id)]
    assert statuses == ["planned", "researched", "noted", "outlined", "ready_to_write"]


def test_write_article_picks_up_from_the_stored_outline(setup) -> None:  # type: ignore[no-untyped-def]
    pipeline, waiting, model = _waiting(setup, WAIT)
    later = NOW.replace(hour=20)
    result = pipeline.write_ready(waiting.story_id, later)
    assert result.action == "queued" and result.story_id == waiting.story_id
    story = stored(setup[1], result.story_id).frontmatter
    assert story.status == "queued" and story.headline == STORY["headline"]
    assert story.created == NOW  # made when it was researched: it counts on that day
    write = next(t for t in model.tasks if t.name == "writer.write")
    outline = next(b for b in write.data if b.id == "outline")
    assert OUTLINE["lede"] in outline.text and "notes" in [b.id for b in write.data]
    assert all(b.id != waiting.story_id for b in write.data)  # never its own coverage
    statuses = [e.status for e in EventLog(setup[1]).history(result.story_id)]
    assert statuses[-4:] == ["writing", "drafted", "verified", "queued"]


def test_a_person_can_edit_the_outline_but_not_cite_what_the_story_cant(setup) -> None:  # type: ignore[no-untyped-def]
    pipeline, waiting, model = _waiting(setup, WAIT)
    stray = {"lede": "x", "points": [{"text": "y", "via": ["ev_nowhere"]}]}
    with pytest.raises(ValueError, match="ev_nowhere"):
        pipeline.write_ready(waiting.story_id, NOW, outline=stray)
    edited = {"lede": "The mayor says she isn't done.", "points": [
        {"text": "Her post.", "via": [MAYOR]}]}  # fmt: skip
    pipeline.write_ready(waiting.story_id, NOW, outline=edited)
    write = next(t for t in model.tasks if t.name == "writer.write")
    assert "The mayor says she isn't done." in next(b for b in write.data if b.id == "outline").text


def test_only_a_waiting_story_can_be_written_and_a_failed_write_keeps_it_waiting(setup) -> None:  # type: ignore[no-untyped-def]
    pipeline, waiting, _ = _waiting(setup, {**WAIT, "writer.write": []})  # no answer: an error
    with pytest.raises(Exception, match=r"writer\.write"):
        pipeline.write_ready(waiting.story_id, NOW)
    engine = setup[1]
    assert stored(engine, waiting.story_id).frontmatter.status == "ready_to_write"
    assert EventLog(engine).history(waiting.story_id)[-1].status == "write_failed"
    with pytest.raises(ValueError, match="no story"):
        pipeline.write_ready("st_01JE0000000000000000000000", NOW)


def test_a_written_story_cant_be_written_again(setup) -> None:  # type: ignore[no-untyped-def]
    pipeline, waiting, _ = _waiting(setup, WAIT)
    pipeline.write_ready(waiting.story_id, NOW)
    with pytest.raises(ValueError, match="is queued, not ready to write"):
        pipeline.write_ready(waiting.story_id, NOW)


def test_a_waiting_story_counts_as_coverage_but_is_never_followed(setup) -> None:  # type: ignore[no-untyped-def]
    pipeline, waiting, _ = _waiting(setup, WAIT)
    story = stored(setup[1], waiting.story_id).frontmatter
    coverage, cited, threads = pipeline._coverage(tuple(story.entities))
    assert waiting.story_id in {c.story_id for c in coverage}  # the desk sees we're on it
    assert {COUNCIL, MAYOR} <= cited  # its evidence can't start a second story
    assert waiting.story_id not in threads  # nothing to follow until it's written


def test_a_write_that_fails_after_saving_brings_the_waiting_story_back(setup, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from newsroom_memory.research import ResearchStore

    pipeline, waiting, _ = _waiting(setup, WAIT)
    record = pipeline.events.record

    def failing(story_id: str, status: str, at: Any, **note: Any) -> None:
        if status == "queued":
            raise RuntimeError("log unavailable")
        record(story_id, status, at, **note)

    monkeypatch.setattr(pipeline.events, "record", failing)
    with pytest.raises(RuntimeError, match="log unavailable"):
        pipeline.write_ready(waiting.story_id, NOW)
    engine = setup[1]
    assert stored(engine, waiting.story_id).frontmatter.status == "ready_to_write"
    research = ResearchStore(engine).get(waiting.story_id)
    assert research is not None and research.plan is not None  # it can still be written


def test_an_edited_outline_is_held_to_the_quote_rule(setup) -> None:  # type: ignore[no-untyped-def]
    pipeline, waiting, model = _waiting(setup, WAIT)
    bent = {"lede": 'The mayor said "We will win this vote."', "points": [
        {"text": "Her post.", "via": [MAYOR]}]}  # fmt: skip
    with pytest.raises(ValueError, match="quote not in its sources"):
        pipeline.write_ready(waiting.story_id, NOW, outline=bent)
    assert not any(t.name == "writer.write" for t in model.tasks)


def test_an_unreadable_plan_is_refused_plainly(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_memory.research import ResearchStore

    pipeline, waiting, _ = _waiting(setup, WAIT)
    ResearchStore(setup[1]).save(waiting.story_id, NOW, plan={"angle": "x"})
    with pytest.raises(ValueError, match="unreadable"):
        pipeline.write_ready(waiting.story_id, NOW)


def test_a_waiting_story_can_be_let_go(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_core.queue import Queue

    pipeline, waiting, _ = _waiting(setup, WAIT)
    engine, folder = setup[1], setup[2]
    Queue(engine, folder, folder / "site").reject(waiting.story_id, NOW, by="ed", reason="no")
    assert stored(engine, waiting.story_id).frontmatter.status == "rejected"
    _, cited, _ = pipeline._coverage(("event/transit-budget-vote",))
    assert COUNCIL not in cited  # its evidence is free again


# --- I'll write it: a person's own story (ADR 0046) ---

HAND_BODY = (
    "The council's vote on the transit budget is now March 12, the council said.\n\n"
    '"We\'re not done yet," the mayor wrote. "We will win this," she added.'
)
LISTED = {"statements": [
    {"statement": "The council vote on the transit budget is March 12",
     "sentence": "The council's vote on the transit budget is now March 12, the council said."},
], "no_facts": []}  # fmt: skip


def _by_hand(setup, extract: list[dict[str, Any]]):  # type: ignore[no-untyped-def]
    pipeline, waiting, _ = _waiting(setup, WAIT)
    model = ScriptedModel({"extract.claims": extract})
    hand = Pipeline.open(pipeline.pack, setup[1], model, model, judge=model)
    return hand, waiting.story_id


def test_a_persons_story_is_saved_as_written_with_its_quotes_as_warnings(setup) -> None:  # type: ignore[no-untyped-def]
    hand, story_id = _by_hand(setup, [LISTED])
    done = hand.write_by_hand(story_id, NOW, "  Transit vote moves  ", "", HAND_BODY, by="ed")
    engine = setup[1]
    story = stored(engine, story_id)
    front = story.frontmatter
    assert front.status == "queued" and front.author == "human" and front.review is None
    assert front.headline == "Transit vote moves" and front.dek is None
    assert story.body.strip() == HAND_BODY  # the person's words, untouched
    assert [c.verdict for c in front.claims] == ["needs_review"] and front.claims[0].via == []
    assert done.claims == 1 and done.claims_listed
    assert any("We will win this" in w for w in done.warnings)  # not in the evidence
    assert not any("not done yet" in w for w in done.warnings)  # this one is
    last = EventLog(engine).history(story_id)[-1]
    assert last.status == "drafted_by_hand" and last.note["by"] == "ed"


def test_a_persons_story_is_saved_even_if_its_claims_cant_be_listed(setup) -> None:  # type: ignore[no-untyped-def]
    hand, story_id = _by_hand(setup, [])  # no answer: the extractor fails
    done = hand.write_by_hand(story_id, NOW, "Transit vote moves", None, HAND_BODY, by="ed")
    assert not done.claims_listed and done.claims == 0
    assert stored(setup[1], story_id).frontmatter.claims == []


def test_only_a_waiting_story_can_be_written_by_hand_and_it_needs_copy(setup) -> None:  # type: ignore[no-untyped-def]
    hand, story_id = _by_hand(setup, [LISTED])
    with pytest.raises(ValueError, match="headline and a body"):
        hand.write_by_hand(story_id, NOW, "Headline", None, "  ", by="ed")
    hand.write_by_hand(story_id, NOW, "Headline", None, "Body.", by="ed")
    with pytest.raises(ValueError, match="is queued, not ready to write"):
        hand.write_by_hand(story_id, NOW, "Headline", None, "Body.", by="ed")


def test_a_persons_story_publishes_on_their_approval_unchecked(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_core.queue import Queue

    hand, story_id = _by_hand(setup, [LISTED])
    hand.write_by_hand(story_id, NOW, "Transit vote moves", None, HAND_BODY, by="ed")
    engine, folder = setup[1], setup[2]
    approval = Queue(engine, folder, folder / "site").approve(story_id, hand.pack, NOW, by="ed")
    assert approval.published  # no re-check, no override needed, despite the unmatched quote
    front = stored(engine, story_id).frontmatter
    assert front.status == "published" and front.claims[0].verdict == "needs_review"
    approved = [e for e in EventLog(engine).history(story_id) if e.status == "approved"]
    assert approved[0].note["outcome"] == "unchecked" and not approved[0].note["despite_problems"]
    # Its claims never count as checked facts for a later story (ADR 0018, 0046).
    assert hand._published_claims(tuple(front.entities)) == []


def test_a_persons_story_never_goes_through_the_publish_gate(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_core.queue import AUTO_APPROVER, Queue, QueueError

    hand, story_id = _by_hand(setup, [LISTED])
    hand.write_by_hand(story_id, NOW, "Transit vote moves", None, HAND_BODY, by="ed")
    engine, folder = setup[1], setup[2]
    with pytest.raises(QueueError, match="only on a person's approval"):
        Queue(engine, folder, folder / "site").approve(story_id, hand.pack, NOW, by=AUTO_APPROVER)
    assert stored(engine, story_id).frontmatter.status == "queued"


def test_a_persons_story_is_on_their_name(setup) -> None:  # type: ignore[no-untyped-def]
    hand, story_id = _by_hand(setup, [LISTED])
    with pytest.raises(ValueError, match="who wrote it"):
        hand.write_by_hand(story_id, NOW, "Headline", None, "Body.", by="  ")


def test_an_outage_while_listing_claims_never_loses_a_persons_story(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_agents.models import ModelUnavailable

    def down(task: ModelTask) -> dict[str, Any]:
        raise ModelUnavailable("claude: not signed in")

    hand, story_id = _by_hand(setup, down)  # type: ignore[arg-type]
    done = hand.write_by_hand(story_id, NOW, "Transit vote moves", None, HAND_BODY, by="ed")
    assert not done.claims_listed
    assert stored(setup[1], story_id).frontmatter.status == "queued"


# --- humanize: a line edit for drafts with AI tells (ADR 0049) ---

SLOP = " It was a pivotal moment that underscores a vibrant, intricate democracy."
SLOPPY_STORY = {**STORY, "body": STORY["body"].replace("Nov. 17.", "Nov. 17." + SLOP)}
HUMANIZED = {k: v for k, v in STORY.items()}  # the plain story: quotes and claims as drafted


def _humanize_run(setup, humanize: list[dict[str, Any]], story: dict[str, Any], pack=None):  # type: ignore[no-untyped-def]
    base, engine, _ = setup
    pack = pack or base
    store = _hall(engine)
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = (
        Scout(pack.sources, pack.index, store, x=x)
        .sweep(datetime(2026, 11, 24, tzinfo=UTC), NOW)
        .candidates
    )
    model = ScriptedModel({"desk.decide": [PITCH], "writer.write": [story], "humanize": humanize})
    pipeline = Pipeline.open(pack, engine, model, model, humanize=model)
    return pipeline.process(candidate, NOW), engine, model


def test_a_draft_with_tells_is_humanized_before_the_verifier(setup) -> None:  # type: ignore[no-untyped-def]
    result, engine, _ = _humanize_run(setup, [HUMANIZED], SLOPPY_STORY)
    assert result.action == "queued"
    body = stored(engine, result.story_id).body
    assert "pivotal" not in body and "We're not done yet" in body
    note = next(
        e.note for e in EventLog(engine).history(result.story_id) if e.status == "humanized"
    )
    assert note["before"] > 0 and note["after"] == 0
    statuses = [e.status for e in EventLog(engine).history(result.story_id)]
    assert statuses.index("humanized") < statuses.index("verified")


def test_a_beat_with_a_custom_voice_anchors_humanize_to_its_fingerprint(setup) -> None:  # type: ignore[no-untyped-def]
    """ADR 0058: the beat's fingerprint goes to humanize as data, and the log keeps the voice
    score before and after."""
    from newsroom_agents.fingerprint import build_fingerprint

    base, _, _ = setup
    voice = build_fingerprint([
        "The council met. It voted on the bus plan. The vote was close, but it passed. So the "
        "buses run later now. Riders asked for this for years.",
        "Nobody likes a cut. But this one was coming. The mayor said so in March. So nobody "
        "should be surprised. Still, the parks crowd is angry. They packed the room. They will "
        "be back next month, and they will be louder.",
    ])  # fmt: skip
    result, engine, model = _humanize_run(setup, [HUMANIZED], SLOPPY_STORY,
                                          pack=replace(base, voice=voice))  # fmt: skip
    [task] = [t for t in model.tasks if t.name == "humanize"]
    assert [d.id for d in task.data][-1] == "fingerprint"
    note = next(
        e.note for e in EventLog(engine).history(result.story_id) if e.status == "humanized"
    )
    assert {"voice_before", "voice_after"} <= set(note)


def test_a_clean_draft_is_never_sent_to_humanize(setup) -> None:  # type: ignore[no-untyped-def]
    result, _, model = _humanize_run(setup, [HUMANIZED], STORY)
    assert result.action == "queued" and not any(t.name == "humanize" for t in model.tasks)


def test_a_beat_can_turn_humanize_off(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_schema.beat import Writing

    base = setup[0]
    off = replace(base, beat=base.beat.model_copy(update={"writing": Writing(humanize=False)}))
    _, _, model = _humanize_run(setup, [HUMANIZED], SLOPPY_STORY, pack=off)
    assert not any(t.name == "humanize" for t in model.tasks)


def test_a_rewrite_that_invents_a_quote_never_reaches_the_verifier(setup) -> None:  # type: ignore[no-untyped-def]
    invented = {**STORY, "body": STORY["body"] + '\n\n"We will win this vote," she added.'}
    result, engine, _ = _humanize_run(setup, [invented], SLOPPY_STORY)
    body = stored(engine, result.story_id).body
    assert "We will win this vote" not in body and "pivotal" in body  # the draft, as it was
    kept = next(e.note for e in EventLog(engine).history(result.story_id)
                if e.status == "humanize_kept_draft")  # fmt: skip
    assert "added a quote" in kept["reason"]


def test_a_persons_story_is_never_humanized(setup) -> None:  # type: ignore[no-untyped-def]
    """ADR 0046, 0049: tells and all, a person's words go as they wrote them."""
    pipeline, waiting, _ = _waiting(setup, WAIT)
    model = ScriptedModel({"extract.claims": [LISTED], "humanize": [HUMANIZED]})
    hand = Pipeline.open(pipeline.pack, setup[1], model, model, judge=model, humanize=model)
    body = HAND_BODY + SLOP
    hand.write_by_hand(waiting.story_id, NOW, "A pivotal vote", None, body, by="ed")
    assert not any(t.name == "humanize" for t in model.tasks)
    assert stored(setup[1], waiting.story_id).body.strip() == body.strip()


def test_an_outage_while_humanizing_stops_the_run(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_agents.models import ModelUnavailable

    def down(task: ModelTask) -> dict[str, Any]:
        raise ModelUnavailable("claude: not signed in")

    with pytest.raises(ModelUnavailable):
        _humanize_run(setup, down, SLOPPY_STORY)  # type: ignore[arg-type]


def test_a_voice_set_to_opinion_labels_its_stories(setup) -> None:  # type: ignore[no-untyped-def]
    base = setup[0]
    style = base.style.replace(
        "## Voice\n", "## Voice\nPoint of view: first person\nOpinion: opinion\n"
    )
    opinion = replace(base, style=style)
    result, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]}, pack=opinion)
    assert stored(engine, result.story_id).frontmatter.label == "Opinion"


def test_a_persons_story_carries_the_beats_label_too(setup) -> None:  # type: ignore[no-untyped-def]
    pipeline, waiting, _ = _waiting(setup, WAIT)
    style = pipeline.pack.style.replace("## Voice\n", "## Voice\nOpinion: analysis\n")
    model = ScriptedModel({"extract.claims": [LISTED]})
    hand = Pipeline.open(replace(pipeline.pack, style=style), setup[1], model, model, judge=model)
    hand.write_by_hand(waiting.story_id, NOW, "Transit vote moves", None, HAND_BODY, by="ed")
    assert stored(setup[1], waiting.story_id).frontmatter.label == "Analysis"


# --- research depth (ADR 0060) ---

PERSPECTIVES = {"perspectives": [
    {"who": "Riders", "focus": "What changes for them", "question": "Will fares rise?",
     "search": "transit fares Alvarez plan"},
]}  # fmt: skip
MAYORS = {"perspectives": [
    {"who": "City hall", "focus": "The mayor's plan", "question": "What did the mayor promise?",
     "search": "Alvarez transit promise"},
]}  # fmt: skip


def _depth(setup, depth: str | None, answers: dict[str, Any] | None = None):  # type: ignore[no-untyped-def]
    from newsroom_agents.desk import DeskDecision
    from newsroom_agents.scout import Candidate
    from newsroom_schema.beat import Research

    pack, engine, _ = setup
    research = None if depth is None else Research(depth=depth)  # type: ignore[arg-type]
    pack = replace(pack, beat=pack.beat.model_copy(update={"research": research}))
    model = ScriptedModel(answers or {"research.perspectives": [PERSPECTIVES]})
    pipeline = Pipeline.open(pack, engine, model, model, perspectives=model)
    pipeline.corroborator = _FakeCorroborator(engine, [])
    one = _store(engine, "https://a.example/1", "article", "medium", "A", "A plan.")
    candidate = Candidate(("person/maria-alvarez",), (one,), NOW, NOW, "medium")
    decision = DeskDecision("pitch", "r", "breaking", "A plan.", None, (one,))
    stored = [e for e in [_hall(engine).get(one)] if e is not None]
    found = pipeline._perspectives(candidate, decision, stored, NOW)
    pipeline._corroborated(candidate, decision, stored, set(), NOW,
                           tuple(p.search for p in found if p.search))  # fmt: skip
    from newsroom_core.pipeline import _candidate_key

    return pipeline, model, EventLog(engine).history(_candidate_key(candidate))


def test_deep_asks_the_perspectives_and_searches_their_questions(setup) -> None:  # type: ignore[no-untyped-def]
    pipeline, model, events = _depth(setup, "deep")
    [task] = [t for t in model.tasks if t.name == "research.perspectives"]
    assert "every side with a stake" in task.request
    assert pipeline.corroborator.options == [(("transit fares Alvarez plan",), True)]
    logged = [e for e in events if e.status == "perspectives"]
    assert [p["who"] for p in logged[0].note["perspectives"]] == ["Basic facts", "Riders"]


@pytest.mark.parametrize(("depth", "search"), [(None, True), ("standard", True), ("quick", False)])
def test_standard_and_quick_ask_no_perspectives(setup, depth: str | None, search: bool) -> None:  # type: ignore[no-untyped-def]
    pipeline, model, _ = _depth(setup, depth)
    assert not any(t.name == "research.perspectives" for t in model.tasks)
    assert pipeline.corroborator.options == [((), search)]


def test_a_failed_perspective_step_only_loses_its_searches(setup) -> None:  # type: ignore[no-untyped-def]
    pipeline, _, events = _depth(setup, "deep", {"research.perspectives": []})
    assert pipeline.corroborator.options == [((), True)]
    assert any(e.status == "perspectives_failed" for e in events)


def test_deep_asks_every_story_its_questions_but_searches_only_where_it_looks(setup) -> None:  # type: ignore[no-untyped-def]
    """ADR 0061: at Deep every story gets the perspective step, for its outline; a story with
    two outlets, or a high-trust one, spends no search on them."""
    from newsroom_agents.desk import DeskDecision
    from newsroom_agents.scout import Candidate
    from newsroom_schema.beat import Research

    pack, engine, _ = setup
    pack = replace(pack, beat=pack.beat.model_copy(update={"research": Research(depth="deep")}))
    model = ScriptedModel({"research.perspectives": lambda t: PERSPECTIVES})
    pipeline = Pipeline.open(pack, engine, model, model, perspectives=model)
    pipeline.corroborator = _FakeCorroborator(engine, [])
    one = _store(engine, "https://c.example/1", "article", "medium", "C", "A plan.")
    two = _store(engine, "https://d.example/1", "article", "medium", "D", "A plan.")
    official = _store(engine, "https://x.com/official/2", "x_post", "high", "@Official", "Plan.")
    for ids in [(one, two), (official,)]:
        candidate = Candidate(("person/maria-alvarez",), ids, NOW, NOW, "medium")
        decision = DeskDecision("pitch", "r", "breaking", "A plan.", None, ids)
        stored = [e for e in map(_hall(engine).get, ids) if e is not None]
        found = pipeline._perspectives(candidate, decision, stored, NOW)
        assert [p.who for p in found] == ["Basic facts", "Riders"]
        pipeline._corroborated(candidate, decision, stored, set(), NOW,
                               tuple(p.search for p in found if p.search))  # fmt: skip
    assert pipeline.corroborator.asked == []  # well sourced: no search spent


def test_a_deep_storys_questions_reach_its_notes_and_outline(setup) -> None:  # type: ignore[no-untyped-def]
    """ADR 0061: the questions go to the research notes, which say which the sources answer,
    and to the outline, as data; the notes keep them with the story."""
    from newsroom_memory.research import ResearchStore
    from newsroom_schema.beat import Research

    base, engine, _ = setup
    pack = replace(base, beat=base.beat.model_copy(update={"research": Research(depth="deep")}))
    store = _hall(engine)
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = (Scout(pack.sources, pack.index, store, x=x)
                   .sweep(datetime(2026, 11, 24, tzinfo=UTC), NOW).candidates)  # fmt: skip
    notes = {"sources": [{"id": COUNCIL, "takeaways": [{"fact": "The vote moves.",
                                                         "quotes": []}]}],
             "summary": "The vote moves to March 12.", "answered": [1]}  # fmt: skip
    outline = {"lede": "The council vote moves to March 12.",
               "points": [{"text": "The vote moves to March 12.", "via": [COUNCIL]}]}  # fmt: skip
    model = ScriptedModel({"desk.decide": [PITCH], "research.perspectives": [PERSPECTIVES],
                           "research.notes": [notes], "outline": [outline],
                           "writer.write": [STORY]})  # fmt: skip
    pipeline = Pipeline.open(pack, engine, model, model, notes=model, outline=model,
                             perspectives=model)  # fmt: skip
    result = pipeline.process(candidate, NOW)
    notes_task = next(t for t in model.tasks if t.name == "research.notes")
    [asked] = [d for d in notes_task.data if d.id == "questions"]
    assert "1. What exactly happened" in asked.text and "2. Will fares rise?" in asked.text
    outline_task = next(t for t in model.tasks if t.name == "outline")
    [planned] = [d for d in outline_task.data if d.id == "questions"]
    assert "2. Will fares rise? (open)" in planned.text  # with what the notes found
    assert "(the sources answer it)" in planned.text
    # The writer never sees the questions: it can't guess at an open one.
    write = next(t for t in model.tasks if t.name == "writer.write")
    assert not any("Will fares rise" in d.text for d in write.data)
    assert "Will fares rise" not in write.system + write.request
    kept = ResearchStore(engine).get(result.story_id or "")
    assert kept is not None and kept.notes is not None
    assert [(q["question"], q["answered"]) for q in kept.notes["questions"]] == [
        ("What exactly happened, when, and who confirms it?", True),
        ("Will fares rise?", False),
    ]
    # ADR 0079: what the sources leave open stays on the story's entities (the question names
    # nobody), for new evidence to answer; what they answer doesn't
    from newsroom_memory.questions import OpenQuestions

    kept_open = OpenQuestions(engine).open_on("city-hall")
    assert {(q.question, q.entity, q.source) for q in kept_open} == {
        ("Will fares rise?", entity, "perspective") for entity in candidate.entities
    }


def test_without_notes_every_question_reaches_the_outline_as_open(setup) -> None:  # type: ignore[no-untyped-def]
    """ADR 0061: if the research notes fail, nothing says which questions the sources answer,
    so the outline gets them all marked open and plans no guess."""
    from newsroom_schema.beat import Research

    base, engine, _ = setup
    pack = replace(base, beat=base.beat.model_copy(update={"research": Research(depth="deep")}))
    store = _hall(engine)
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = (Scout(pack.sources, pack.index, store, x=x)
                   .sweep(datetime(2026, 11, 24, tzinfo=UTC), NOW).candidates)  # fmt: skip
    outline = {"lede": "The council vote moves to March 12.",
               "points": [{"text": "The vote moves to March 12.", "via": [COUNCIL]}]}  # fmt: skip
    model = ScriptedModel({"desk.decide": [PITCH], "research.perspectives": [PERSPECTIVES],
                           "research.notes": [], "outline": [outline],
                           "writer.write": [STORY]})  # fmt: skip
    pipeline = Pipeline.open(pack, engine, model, model, notes=model, outline=model,
                             perspectives=model)  # fmt: skip
    pipeline.process(candidate, NOW)
    task = next(t for t in model.tasks if t.name == "outline")
    [planned] = [d for d in task.data if d.id == "questions"]
    assert "1. What exactly happened, when, and who confirms it? (open)" in planned.text
    assert "2. Will fares rise? (open)" in planned.text
    # ADR 0079: with no notes nothing says which are open, so none is kept (no false leads)
    from newsroom_memory.questions import OpenQuestions

    assert OpenQuestions(engine).open_on("city-hall") == []


# The research step between the outline and the writing (docs/memory.md Part 2; ADR 0071)
Q = "q_5e1a0c3b9d2f4e61"
POINTS: list[dict[str, Any]] = OUTLINE["points"]  # type: ignore[assignment]
NEED = "How did each member vote on the transit budget?"
NEEDY = {**OUTLINE, "points": [{**POINTS[0], "needs": [NEED]}, POINTS[1]]}
REDONE = {**OUTLINE, "points": [*POINTS, {"text": "How each member voted.", "via": [Q]}]}
SHOWN = "[database answer]\nmembers.name: Lena Brooks; member_votes.choice: yes"


def _found(need: str) -> Any:
    from newsroom_agents.db_check import Found
    from newsroom_schema.story import QueryAnswer

    answer = QueryAnswer(id=Q, connection="hall", sql="SELECT 1", params=[], rows_hash="h1",
                         structure="f", ran=NOW, reads=[])  # fmt: skip
    return Found(need, "SELECT 1", answer, SHOWN)


def _gapped(setup, answers: dict[str, Any], find: Any, auto: bool = True):  # type: ignore[no-untyped-def]
    from newsroom_schema.beat import Writing

    base, engine, _ = setup
    pack = base if auto else replace(base, beat=base.beat.model_copy(
        update={"writing": Writing(auto_write=False)}))  # fmt: skip
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = (Scout(pack.sources, pack.index, _hall(engine), x=x)
                   .sweep(datetime(2026, 11, 24, tzinfo=UTC), NOW).candidates)  # fmt: skip
    model = ScriptedModel(answers)
    pipeline = Pipeline.open(pack, engine, model, model, notes=model, outline=model)
    pipeline.find = find
    return pipeline, pipeline.process(candidate, NOW), model


def test_what_the_outline_needs_is_asked_of_the_database_and_the_outline_redone(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_memory.research import ResearchStore

    asked: list[str] = []

    def find(need: str, now: datetime) -> Any:
        asked.append(need)
        return _found(need)

    answers = {"desk.decide": [PITCH], "research.notes": [NOTES], "outline": [NEEDY, REDONE],
               "writer.write": [STORY]}  # fmt: skip
    _, result, model = _gapped(setup, answers, find)
    assert asked == ["How did each member vote on the transit budget?"]
    first, again = [t for t in model.tasks if t.name == "outline"]
    assert all(b.id != Q for b in first.data)
    assert next(b.text for b in again.data if b.id == Q) == SHOWN  # the answer, as data
    via = again.schema["properties"]["points"]["items"]["properties"]["via"]["items"]["enum"]
    assert Q in via
    write = next(t for t in model.tasks if t.name == "writer.write")
    assert next(b.text for b in write.data if b.id == Q) == SHOWN  # written from it
    assert "How each member voted." in next(b.text for b in write.data if b.id == "outline")
    research = ResearchStore(setup[1]).get(result.story_id)
    assert research is not None and research.outline == REDONE
    gaps = next(e for e in EventLog(setup[1]).history(result.story_id)
                if e.status == "research_gaps")  # fmt: skip
    assert gaps.note["found"][0]["answer"] == Q and gaps.note["open"] == []


def test_a_need_nothing_answers_leaves_the_outline_as_it_was(setup) -> None:  # type: ignore[no-untyped-def]
    answers = {"desk.decide": [PITCH], "research.notes": [NOTES], "outline": [NEEDY],
               "writer.write": [STORY]}  # fmt: skip
    _, result, model = _gapped(setup, answers, lambda need, now: None)
    assert len([t for t in model.tasks if t.name == "outline"]) == 1  # not redone
    write = next(t for t in model.tasks if t.name == "writer.write")
    assert all(not b.id.startswith("q_") for b in write.data)
    gaps = next(e for e in EventLog(setup[1]).history(result.story_id)
                if e.status == "research_gaps")  # fmt: skip
    assert gaps.note["open"] == ["How did each member vote on the transit budget?"]
    # ADR 0079: kept open on the entity it names, through the beat's aliases
    from newsroom_memory.questions import OpenQuestions

    [kept] = OpenQuestions(setup[1]).open_on("city-hall")
    assert (kept.entity, kept.source, kept.story_id) == ("event/transit-budget-vote", "gap",
                                                         result.story_id)  # fmt: skip


def _kept(
    engine: Any,
    url: str,
    kind: str,
    trust: str,
    text: str,
    then: datetime | None = None,
    beat: str = "city-hall",
) -> str:
    """Evidence a beat kept a year before the story: in memory, never the candidate's."""
    from newsroom_memory.evidence import EvidenceItem

    then = then or NOW.replace(year=2025)
    item = EvidenceItem(url, kind, trust, text, "outlet.example", "Earlier", then)  # type: ignore[arg-type]
    return EvidenceStore(engine, beat=beat).add(item, then)


def _memory(engine: Any) -> dict[str, str]:
    return {
        "vote": _kept(engine, "https://outlet.example/2025/vote", "article", "medium",
                      "Each member's vote on the transit budget: Lena Brooks yes, Omar Hale "
                      "no."),
        "loose": _kept(engine, "https://outlet.example/2025/parks", "article", "medium",
                       "The parks budget grew by a tenth."),  # one common word only
        "low": _kept(engine, "https://x.com/anon/status/1", "x_post", "low",
                     "Every member vote on the transit budget was rigged, says anon."),
        "hit": _kept(engine, "https://search.example/r", "search_result", "medium",
                     "How each member voted on the transit budget, a search snippet."),
        "other": _kept(engine, "https://transit.example/vote", "article", "high",
                       "Each member vote on the transit budget, as the transit desk saw it.",
                       beat="transit"),  # another beat's: city-hall never rated it
        "today": _kept(engine, "https://outlet.example/today", "article", "high",
                       "Each member vote on the transit budget, out this sweep.",
                       then=NOW),  # fetched with the story: not memory
    }  # fmt: skip


def test_what_the_database_cant_answer_is_found_in_memory_and_labelled_so(setup) -> None:  # type: ignore[no-untyped-def]
    """ADR 0077 (#153): a need no database answers is asked of memory. Evidence this beat
    kept that's really about it becomes material, labelled "from our memory", for the
    outline redone and the writer, and the verifier checks claims against it like any other
    evidence. Never a lead (low trust, a search result), never one common word."""
    kept = _memory(setup[1])
    redone = {**OUTLINE, "points": [*POINTS, {"text": "Brooks voted yes.", "via": [kept["vote"]]}]}
    answers = {"desk.decide": [PITCH], "research.notes": [NOTES], "outline": [NEEDY, redone],
               "writer.write": [STORY]}  # fmt: skip
    _, result, model = _gapped(setup, answers, lambda need, now: None)
    first, again = [t for t in model.tasks if t.name == "outline"]
    assert all(b.id != kept["vote"] for b in first.data)
    block = next(b.text for b in again.data if b.id == kept["vote"])
    assert "from our memory" in block and "2025-11-24" in block and "Lena Brooks yes" in block
    for other in ("loose", "low", "hit", "other", "today"):
        assert all(b.id != kept[other] for b in again.data)
    write = next(t for t in model.tasks if t.name == "writer.write")
    assert any(b.id == kept["vote"] for b in write.data)
    gaps = next(e for e in EventLog(setup[1]).history(result.story_id)
                if e.status == "research_gaps")  # fmt: skip
    assert gaps.note["remembered"] == [{"need": NEED, "evidence": [kept["vote"]]}]
    assert gaps.note["open"] == []


def test_without_a_database_memory_still_answers_the_outlines_needs(setup) -> None:  # type: ignore[no-untyped-def]
    kept = _memory(setup[1])
    answers = {"desk.decide": [PITCH], "research.notes": [NOTES], "outline": [NEEDY, OUTLINE],
               "writer.write": [STORY]}  # fmt: skip
    _, _, model = _gapped(setup, answers, None)
    assert len([t for t in model.tasks if t.name == "outline"]) == 2  # redone with memory
    write = next(t for t in model.tasks if t.name == "writer.write")
    assert any(b.id == kept["vote"] for b in write.data)


def test_an_assignments_memory_is_background_never_a_source_for_the_sourcing_rule(setup) -> None:  # type: ignore[no-untyped-def]
    """ADR 0077 (#288): what an assignment's pitch had from memory goes in as background. One
    medium-trust outlet plus a high-trust item from memory is still a lead: memory never makes
    the material better sourced."""
    from newsroom_agents.desk import DeskDecision
    from newsroom_agents.scout import Candidate

    base, engine, _ = setup
    official = _kept(
        engine,
        "https://clerk.example/2025/vote",
        "document",
        "high",
        "The council voted on the transit budget.",
    )  # high trust, but from memory
    outlet = _store(
        engine,
        "https://news.example/vote",
        "article",
        "medium",
        "news.example",
        "The full council vote on the transit budget moves to March 12.",
    )
    # Not an event: no data row on the subject either, so only the sources decide
    candidate = Candidate(("org/city-council",), (outlet,), NOW, NOW, "medium")
    decision = DeskDecision(
        "pitch", "assigned", "breaking", "The vote moves to March 12.", None, (outlet,)
    )
    model = ScriptedModel({})
    pipeline = Pipeline.open(base, engine, model, model)
    result = pipeline.process(candidate, NOW, decision=decision, remembered=(official,))
    assert result.action == "skipped" and "a lead" in result.reason


def test_a_waiting_story_keeps_what_memory_gave_it(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_memory.research import ResearchStore

    kept = _memory(setup[1])
    answers = {"desk.decide": [PITCH], "research.notes": [NOTES], "outline": [NEEDY, OUTLINE],
               "writer.write": [STORY]}  # fmt: skip
    pipeline, waiting, model = _gapped(setup, answers, lambda need, now: None, auto=False)
    research = ResearchStore(setup[1]).get(waiting.story_id)
    assert research is not None and research.plan is not None
    assert research.plan["remembered"] == [kept["vote"]]
    # A plan naming an item kept after the story was (never one research chose) can't bring it
    later = _kept(
        setup[1],
        "https://outlet.example/later",
        "article",
        "high",
        "Each member vote on the transit budget, kept later.",
        then=NOW.replace(hour=19),
    )
    plan = {**research.plan, "remembered": [kept["vote"], later]}
    ResearchStore(setup[1]).save(waiting.story_id or "", NOW, notes=research.notes,
                                 outline=research.outline, plan=plan)  # fmt: skip
    pipeline.write_ready(waiting.story_id, NOW.replace(hour=20))
    write = next(t for t in model.tasks if t.name == "writer.write")
    block = next(b.text for b in write.data if b.id == kept["vote"])
    assert "from our memory" in block
    assert all(b.id != later for b in write.data)


def test_a_perspective_question_is_kept_on_the_entity_it_names(setup) -> None:  # type: ignore[no-untyped-def]
    """Review (#307): a question naming someone through the beat's aliases ("the mayor") is
    kept on them, not on every entity the story is about."""
    from newsroom_memory.questions import OpenQuestions
    from newsroom_schema.beat import Research

    base, engine, _ = setup
    pack = replace(base, beat=base.beat.model_copy(update={"research": Research(depth="deep")}))
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = (Scout(pack.sources, pack.index, _hall(engine), x=x)
                   .sweep(datetime(2026, 11, 24, tzinfo=UTC), NOW).candidates)  # fmt: skip
    notes = {"sources": [{"id": COUNCIL, "takeaways": [{"fact": "The vote moves.",
                                                         "quotes": []}]}],
             "summary": "The vote moves to March 12.", "answered": [1]}  # fmt: skip
    outline = {"lede": "The council vote moves to March 12.",
               "points": [{"text": "The vote moves to March 12.", "via": [COUNCIL]}]}  # fmt: skip
    model = ScriptedModel({"desk.decide": [PITCH], "research.perspectives": [MAYORS],
                           "research.notes": [notes], "outline": [outline],
                           "writer.write": [STORY]})  # fmt: skip
    pipeline = Pipeline.open(pack, engine, model, model, notes=model, outline=model,
                             perspectives=model)  # fmt: skip
    pipeline.process(candidate, NOW)
    kept = OpenQuestions(engine).open_on("city-hall")
    assert [(q.question, q.entity) for q in kept] == [
        ("What did the mayor promise?", "person/maria-alvarez")
    ]


def test_a_failure_keeping_open_questions_never_stops_the_story(setup, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """ADR 0079: open questions are memory, never worth the story."""
    from newsroom_memory.questions import OpenQuestions

    def broken(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("database went away")

    monkeypatch.setattr(OpenQuestions, "keep", broken)
    answers = {"desk.decide": [PITCH], "research.notes": [NOTES], "outline": [NEEDY],
               "writer.write": [STORY]}  # fmt: skip
    _, result, _ = _gapped(setup, answers, lambda need, now: None)
    assert result.action == "queued"
    statuses = [e.status for e in EventLog(setup[1]).history(result.story_id or "")]
    assert "questions_not_kept" in statuses


def test_a_waiting_story_keeps_what_research_found_and_reads_it_again_to_write(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_agents.verifier import Answer
    from newsroom_memory.research import ResearchStore

    answers = {"desk.decide": [PITCH], "research.notes": [NOTES], "outline": [NEEDY, REDONE],
               "writer.write": [STORY]}  # fmt: skip
    pipeline, waiting, model = _gapped(setup, answers, lambda need, now: _found(need), auto=False)
    research = ResearchStore(setup[1]).get(waiting.story_id)
    assert research is not None and research.plan is not None
    [kept] = research.plan["answers"]
    assert kept["id"] == Q and "Lena Brooks" not in json.dumps(research.plan)  # never its rows

    def again(given: list[Any], now: datetime) -> dict[str, Answer]:
        return {a.id: Answer(a.id, ("members.name", "member_votes.choice"),
                             (("Lena Brooks", "no"),), rows_hash="h2") for a in given}  # fmt: skip

    pipeline.answers = again
    pipeline.write_ready(waiting.story_id, NOW.replace(hour=20))
    write = next(t for t in model.tasks if t.name == "writer.write")
    block = next(b.text for b in write.data if b.id == Q)
    assert "member_votes.choice: no" in block  # today's rows, not research's


def test_an_answer_research_found_that_cant_be_read_again_is_left_out(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_agents.verifier import Answer

    answers = {"desk.decide": [PITCH], "research.notes": [NOTES], "outline": [NEEDY, REDONE],
               "writer.write": [STORY]}  # fmt: skip
    pipeline, waiting, _ = _gapped(setup, answers, lambda need, now: _found(need), auto=False)
    pipeline.answers = lambda given, now: {a.id: Answer(a.id, (), (), gone="dropped")
                                           for a in given}  # fmt: skip
    with pytest.raises(ValueError, match=Q):  # the stored outline cites it: a person edits it
        pipeline.write_ready(waiting.story_id, NOW.replace(hour=20))
    # With no way to read databases now, it says so rather than refuse the outline blind
    pipeline.answers = None
    with pytest.raises(ValueError, match="can't read its databases"):
        pipeline.write_ready(waiting.story_id, NOW.replace(hour=20))
    # Empty now answers nothing either, as when research first asked it
    pipeline.answers = lambda given, now: {a.id: Answer(a.id, ("t",), (), rows_hash="h0")
                                           for a in given}  # fmt: skip
    with pytest.raises(ValueError, match=Q):
        pipeline.write_ready(waiting.story_id, NOW.replace(hour=20))


def _labelled(setup, labels: Any):  # type: ignore[no-untyped-def]
    """A clean story through a pipeline with a labeller (ADR 0074)."""
    pack, engine, _ = setup
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = (Scout(pack.sources, pack.index, _hall(engine), x=x)
                   .sweep(datetime(2026, 11, 24, tzinfo=UTC), NOW).candidates)  # fmt: skip
    model = ScriptedModel({"desk.decide": [PITCH], "writer.write": [STORY],
                           "label.claims": labels})  # fmt: skip
    from newsroom_agents.labels import ClaimLabeller
    from newsroom_agents.prompts import load_prompt

    pipeline = Pipeline.open(pack, engine, model, model)
    pipeline.labeller = ClaimLabeller(model, load_prompt("label-claims"))
    return pipeline.process(candidate, NOW), engine, candidate


def test_a_verified_storys_claims_are_labelled_as_facts(setup) -> None:  # type: ignore[no-untyped-def]
    """Each claim keeps its kind, entity, attribute and value (ADR 0074), held by code: an
    entity the story doesn't name and a value its claim doesn't say are dropped."""

    offered: set[str] = set()

    def answer(task: ModelTask) -> dict[str, Any]:
        entities = {e["id"] for e in json.loads(task.data[1].text)}
        offered.update(entities)
        return {"labels": [
            {"n": 1, "kind": "fact", "entity": sorted(entities)[0], "attribute": "date",
             "value": "March 12"},
            {"n": 2, "kind": "fact", "entity": "person/not-in-this-story", "attribute": "result",
             "value": "8-1"},
            {"n": 3, "kind": "attributed", "entity": None, "attribute": None,
             "value": None}]}  # fmt: skip

    result, engine, candidate = _labelled(setup, answer)
    assert result.action == "queued"
    claims = stored(engine, result.story_id).frontmatter.claims
    first, second, third = (c.fact for c in claims)
    assert first is not None and first.kind == "fact" and first.value == "March 12"
    assert first.entity in candidate.entities and first.attribute == "date"
    assert second is not None and second.entity is None and second.value is None
    assert third is not None and third.kind == "attributed"
    # Everyone the story names is offered, not only who it's about (review: a title of someone
    # named in passing is a fact about them)
    assert offered == set(candidate.entities) | set(candidate.named) and candidate.named


def test_an_unusable_labelling_leaves_the_story_queued_unlabelled(setup) -> None:  # type: ignore[no-untyped-def]
    result, engine, _ = _labelled(setup, [{"labels": [
        {"n": 1, "kind": "fact", "entity": None, "attribute": None, "value": None}]}])  # fmt: skip
    assert result.action == "queued"
    assert all(c.fact is None for c in stored(engine, result.story_id).frontmatter.claims)
    statuses = [e.status for e in EventLog(engine).history(result.story_id or "")]
    assert "labels_skipped" in statuses


def test_a_blocked_storys_passing_claims_are_keyed_when_approved_over_the_block(setup) -> None:  # type: ignore[no-untyped-def]
    """#261 (ADR 0074): a blocked story is labelled too, so a person who approves it over the
    block publishes facts change detection can see. Only what the verifier passed keeps its
    key: a failing claim stays unkeyed, so it never closes a fact the verifier did check."""
    from newsroom_agents.labels import ClaimLabeller
    from newsroom_agents.prompts import load_prompt
    from newsroom_core.queue import Queue
    from newsroom_memory.claims import FactLedger

    pack, engine, root = setup
    labels = {"labels": [
        {"n": 1, "kind": "fact", "entity": "event/transit-budget-vote",
         "attribute": "date", "value": "March 12"},
        {"n": 2, "kind": "fact", "entity": "event/transit-budget-vote",
         "attribute": "result", "value": "7-2"},
        {"n": 3, "kind": "attributed", "entity": None, "attribute": None, "value": None},
        {"n": 4, "kind": "fact", "entity": "event/transit-budget-vote",
         "attribute": "date", "value": "March 19"}]}  # fmt: skip
    # A fourth claim its source doesn't state: it fails on its own, with a label that has a key
    wrong = {**FABRICATED, "claims": [*FABRICATED["claims"],
                                      {"text": "The full council vote moves to March 19",
                                       "via": [COUNCIL]}]}  # fmt: skip
    model = ScriptedModel({"desk.decide": [PITCH], "writer.write": [wrong],
                           "writer.revise": [wrong, wrong], "label.claims": [labels]})  # fmt: skip
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = (Scout(pack.sources, pack.index, _hall(engine), x=x)
                   .sweep(datetime(2026, 11, 24, tzinfo=UTC), NOW).candidates)  # fmt: skip
    pipeline = Pipeline.open(pack, engine, model, model)
    pipeline.labeller = ClaimLabeller(model, load_prompt("label-claims"))
    # What we said before, verified: the same vote, an older date
    from newsroom_memory.claims import Fact

    earlier = FactLedger(engine).record(Fact(
        story_id="st_older", position=0, beat="city-hall", text="The vote is set for March 5",
        kind="fact", entity="event/transit-budget-vote", attribute_key="date",
        value="March 5", valid_at=NOW - timedelta(days=30)), NOW - timedelta(days=30))  # fmt: skip
    result = pipeline.process(candidate, NOW)
    assert result.action == "blocked"
    claims = stored(engine, result.story_id).frontmatter.claims
    assert claims[0].fact is not None and claims[0].fact.value == "March 12"
    Queue(engine, root, root / "site").approve(result.story_id or "", pack, NOW, by="editor",
                                               despite_problems=True)  # fmt: skip
    facts = FactLedger(engine).of_stories([result.story_id or ""])
    sid = result.story_id or ""
    assert claims[0].verdict == "pass" and facts[(sid, 0)].attribute_key == "date"  # keyed
    assert claims[3].verdict != "pass" and claims[3].fact is not None  # labelled, but failed:
    assert facts[(sid, 3)].attribute_key is None  # never closes a fact the verifier checked
    # The older fact on the same key, which the verifier checked, is closed by the passing claim
    # and never by the failing one (review, #301)
    older = FactLedger(engine).get(earlier.id or 0)
    assert older is not None and older.superseded_by == facts[(sid, 0)].id


def test_a_spent_budget_at_labelling_never_loses_a_blocked_story(setup) -> None:  # type: ignore[no-untyped-def]
    """Review (#261): a blocked story's labels only matter if a person overrides the block, so
    a budget spent while labelling it keeps the story, unlabelled, rather than throwing away
    what was written and checked."""
    from newsroom_agents.budget import BudgetReached
    from newsroom_agents.labels import ClaimLabeller
    from newsroom_agents.prompts import load_prompt

    def spent(task: ModelTask) -> dict[str, Any]:
        raise BudgetReached("city-hall: today's model budget is spent")

    pack, engine, _ = setup
    model = ScriptedModel({"desk.decide": [PITCH], "writer.write": [FABRICATED],
                           "writer.revise": [FABRICATED, FABRICATED],
                           "label.claims": spent})  # fmt: skip
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = (Scout(pack.sources, pack.index, _hall(engine), x=x)
                   .sweep(datetime(2026, 11, 24, tzinfo=UTC), NOW).candidates)  # fmt: skip
    pipeline = Pipeline.open(pack, engine, model, model)
    pipeline.labeller = ClaimLabeller(model, load_prompt("label-claims"))
    result = pipeline.process(candidate, NOW)
    assert result.action == "blocked"
    assert all(c.fact is None for c in stored(engine, result.story_id).frontmatter.claims)
    skipped = [e for e in EventLog(engine).history(result.story_id or "")
               if e.status == "labels_skipped"]  # fmt: skip
    assert skipped and "BudgetReached" in skipped[0].note["reason"]


def _published(setup, labels: list[dict[str, Any]] | None = None):  # type: ignore[no-untyped-def]
    """A clean story approved and live, its claims recorded as facts (ADR 0074)."""
    from newsroom_core.queue import Queue

    pack, engine, root = setup
    result, _, _ = _labelled(setup, [{"labels": labels or [
        {"n": n, "kind": "fact", "entity": None, "attribute": None, "value": None}
        for n in (1, 2, 3)]}])  # fmt: skip
    Queue(engine, root, root / "site").approve(result.story_id, pack, NOW, by="editor")
    return result.story_id, engine


def test_new_evidence_that_moves_a_published_date_is_a_lead_for_the_desk(setup) -> None:  # type: ignore[no-untyped-def]
    """ADR 0079 (#306): change detection, in code, before the desk. A post saying the vote we
    reported for March 12 moves to March 19 is kept as a change lead, once."""
    from newsroom_agents.scout import Candidate
    from newsroom_memory.leads import Leads

    date = {"n": 1, "kind": "fact", "entity": "event/transit-budget-vote", "attribute": "date",
            "value": "March 12"}  # fmt: skip
    others = [{"n": n, "kind": "fact", "entity": None, "attribute": None, "value": None}
              for n in (2, 3)]  # fmt: skip
    story_id, engine = _published(setup, [date, *others])
    later = NOW + timedelta(days=3)
    moved = _store(engine, "https://x.com/CityCouncil/status/1870000000000000000", "x_post",
                   "high", "@CityCouncil",
                   "The full council vote on the transit budget moves to March 19.")  # fmt: skip
    with engine.begin() as conn:  # posted after we said March 12
        from newsroom_memory.tables import evidence as evidence_table

        conn.execute(evidence_table.update().where(evidence_table.c.id == moved)
                     .values(published_at=later, fetched_at=later))  # fmt: skip
    candidate = Candidate(("event/transit-budget-vote",), (moved,), later, later, "high")
    skip = {"action": "skip", "reason": "covered", "story_type": None, "angle": None,
            "follows": None, "evidence_ids": [moved]}  # fmt: skip
    for _ in range(2):  # a second sweep finds the same change: still one lead
        desk = ScriptedModel({"desk.decide": [skip]})
        pipeline = Pipeline.open(setup[0], engine, desk, ScriptedModel({}))
        pipeline.process(candidate, later)
    # ADR 0079 (#312): the desk reads the lead its candidate raised, as data, never citable
    [task] = desk.tasks
    [block] = [d for d in task.data if d.id == "lead_1"]
    assert "We said: The full council vote moves to March 12" in block.text
    assert (
        "It now says: The full council vote on the transit budget moves to March 19." in block.text
    )
    assert f"our story {story_id}" in block.text
    enum = task.schema["properties"]["evidence_ids"]["items"]["enum"]
    assert "lead_1" not in enum
    [lead] = Leads(engine).open("city-hall")
    assert (lead.kind, lead.entity, lead.story_id) == ("change", "event/transit-budget-vote",
                                                       story_id)  # fmt: skip
    assert lead.evidence_id == moved and "March 19" in lead.now_says
    assert "March 12" in lead.said
    # A failure finding changes is logged and never stops the candidate (review, #306)
    import pytest

    from newsroom_core.pipeline import _candidate_key

    def broken(*args: Any, **kwargs: Any) -> bool:
        raise RuntimeError("database went away")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Leads, "keep", broken)
        pipeline = Pipeline.open(setup[0], engine, ScriptedModel({"desk.decide": [skip]}),
                                 ScriptedModel({}))  # fmt: skip
        result = pipeline.process(candidate, later)
    assert result.action == "skipped"
    failed = [e for e in EventLog(engine).history(_candidate_key(candidate))
              if e.status == "changes_not_checked"]  # fmt: skip
    assert failed and failed[-1].note["reason"] == "RuntimeError"


def _asked(engine: Any, when: datetime) -> None:
    from newsroom_memory.questions import OpenQuestions

    for entity in ("event/transit-budget-vote", "org/city-council"):  # one wording, two rows
        OpenQuestions(engine).keep("city-hall", [entity], "Why was the full council vote moved?",
                                   "st_earlier", "perspective", when)  # fmt: skip


def _answering(setup, trust: str, fetched: datetime, answer: Any):  # type: ignore[no-untyped-def]
    from newsroom_agents.scout import Candidate

    _, engine, _ = setup
    post = _store(engine, f"https://x.com/CityClerk/status/{trust}{fetched:%d}", "x_post", trust,
                  "@CityClerk", "The full council vote moved to March 12 because two members "
                  "were out of town, the clerk said.")  # fmt: skip
    with engine.begin() as conn:
        from newsroom_memory.tables import evidence as evidence_table

        conn.execute(evidence_table.update().where(evidence_table.c.id == post)
                     .values(published_at=fetched, fetched_at=fetched))  # fmt: skip
    entities = ("event/transit-budget-vote", "org/city-council")
    candidate = Candidate(entities, (post,), fetched, fetched, trust)  # type: ignore[arg-type]
    skip = {"action": "skip", "reason": "covered", "story_type": None, "angle": None,
            "follows": None, "evidence_ids": [post]}  # fmt: skip
    model = ScriptedModel({"desk.decide": [skip], "answer.questions": answer})
    pipeline = Pipeline.open(setup[0], engine, model, model, judge=model)
    pipeline.process(candidate, fetched)
    return post, model


def test_new_evidence_that_answers_an_open_question_is_a_lead(setup) -> None:  # type: ignore[no-untyped-def]
    """ADR 0079 (#237): a newer, trusted post that answers what earlier research left open is an
    answer lead, with the span that answers it, and the question is answered on every entity
    it was kept on."""
    from newsroom_memory.leads import Leads
    from newsroom_memory.questions import OpenQuestions

    _asked(setup[1], NOW)
    later = NOW + timedelta(days=2)
    post, model = _answering(setup, "high", later, [{"answers": [
        {"n": 1, "span": "because two members were out of town"}]}])  # fmt: skip
    [_asked_once] = [t for t in model.tasks if t.name == "answer.questions"]  # one wording
    [lead] = Leads(setup[1]).open("city-hall")
    assert (lead.kind, lead.evidence_id, lead.story_id) == ("answer", post, "st_earlier")
    assert lead.said == "Why was the full council vote moved?"
    assert lead.now_says == "because two members were out of town"
    assert OpenQuestions(setup[1]).open_on("city-hall") == []  # answered on both entities
    # ADR 0079 (#312): the desk reads the answer as data; the story that asked it isn't in its
    # coverage, so it isn't named (the desk can only follow what it can see)
    desk = next(t for t in model.tasks if t.name == "desk.decide")
    [block] = [d for d in desk.data if d.id == "lead_1"]
    assert "The question: Why was the full council vote moved?" in block.text
    assert "It answers: because two members were out of town" in block.text
    assert "our story" not in block.text


def test_a_lead_or_older_evidence_never_answers_a_question(setup) -> None:  # type: ignore[no-untyped-def]
    from newsroom_memory.questions import OpenQuestions

    _asked(setup[1], NOW)
    _, model = _answering(setup, "low", NOW + timedelta(days=2), [])  # a low-trust post
    assert not [t for t in model.tasks if t.name == "answer.questions"]
    _, model = _answering(setup, "high", NOW - timedelta(days=1), [])  # before it was asked
    assert not [t for t in model.tasks if t.name == "answer.questions"]
    assert len(OpenQuestions(setup[1]).open_on("city-hall")) == 2


def test_an_answer_closes_every_copy_of_its_question_in_the_beat(setup) -> None:  # type: ignore[no-untyped-def]
    """Review (#237): one kept on an entity the candidate isn't about is closed too, so the
    same question never makes a second lead."""
    from newsroom_memory.questions import OpenQuestions

    _asked(setup[1], NOW)
    OpenQuestions(setup[1]).keep("city-hall", ["person/maria-alvarez"],
                                 "why was the full council vote moved", "st_other",
                                 "gap", NOW)  # fmt: skip
    _answering(setup, "high", NOW + timedelta(days=2), [{"answers": [
        {"n": 1, "span": "because two members were out of town"}]}])  # fmt: skip
    assert OpenQuestions(setup[1]).open_on("city-hall") == []


def test_a_dismissed_answer_never_closes_its_question_again(setup) -> None:  # type: ignore[no-untyped-def]
    """Review (#311): a person said this evidence doesn't answer it. Seen again on a later
    sweep, the same evidence never closes the reopened question silently."""
    from newsroom_memory.leads import Leads
    from newsroom_memory.questions import OpenQuestions

    _asked(setup[1], NOW)
    later = NOW + timedelta(days=2)
    answer = [{"answers": [{"n": 1, "span": "because two members were out of town"}]}]
    _answering(setup, "high", later, answer)
    [lead] = Leads(setup[1]).open("city-hall")
    assert Leads(setup[1]).settle(lead.id, "dismissed")
    OpenQuestions(setup[1]).reopen(int(lead.subject.split(":")[1]), lead.evidence_id)
    _answering(setup, "high", later, answer)  # the same evidence again
    assert len(OpenQuestions(setup[1]).open_on("city-hall")) == 2
    assert Leads(setup[1]).open("city-hall") == []


def test_the_desk_reads_only_its_own_candidates_leads(setup) -> None:  # type: ignore[no-untyped-def]
    """Review (#312): a lead other evidence raised never reaches this candidate's desk, and a
    failure reading leads leaves the desk deciding without them."""
    import pytest

    from newsroom_agents.scout import Candidate
    from newsroom_memory.leads import Leads

    _, engine, _ = setup
    Leads(engine).keep("city-hall", "change", "event/transit-budget-vote", "fact:1",
                       "We said March 5", "ev_someone_else", "It moves to March 9.",
                       NOW)  # fmt: skip
    later = NOW + timedelta(days=2)
    post = _store(engine, "https://x.com/CityClerk/status/88", "x_post", "high", "@CityClerk",
                  "The clerk posts the agenda.")  # fmt: skip
    candidate = Candidate(("event/transit-budget-vote",), (post,), later, later, "high")
    skip = {"action": "skip", "reason": "routine", "story_type": None, "angle": None,
            "follows": None, "evidence_ids": [post]}  # fmt: skip
    desk = ScriptedModel({"desk.decide": [skip]})
    Pipeline.open(setup[0], engine, desk, ScriptedModel({})).process(candidate, later)
    assert not [d for d in desk.tasks[0].data if d.id.startswith("lead_")]

    def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("database went away")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Leads, "open", broken)
        desk = ScriptedModel({"desk.decide": [skip]})
        pipeline = Pipeline.open(setup[0], engine, desk, ScriptedModel({}))
        result = pipeline.process(candidate, later)
    assert result.action == "skipped" and len(desk.tasks) == 1
    from newsroom_core.pipeline import _candidate_key

    statuses = [e.status for e in EventLog(engine).history(_candidate_key(candidate))]
    assert "leads_not_read" in statuses


def test_what_never_asks_the_model_about_open_questions(setup) -> None:  # type: ignore[no-untyped-def]
    """Review (#237): evidence sharing only the beat's names with a question, or a search
    result, never costs a call."""
    from newsroom_agents.scout import Candidate

    _, engine, _ = setup
    _asked(engine, NOW)
    later = NOW + timedelta(days=2)
    names_only = _store(engine, "https://x.com/CityClerk/status/77", "x_post", "high",
                        "@CityClerk", "The full council met to vote on parks.")  # fmt: skip
    hit = _store(engine, "https://news.example/why", "search_result", "medium", "news.example",
                 "Why the full council vote moved: two members were out of town.")  # fmt: skip
    with engine.begin() as conn:
        from newsroom_memory.tables import evidence as evidence_table

        conn.execute(evidence_table.update().where(evidence_table.c.id.in_([names_only, hit]))
                     .values(published_at=later, fetched_at=later))  # fmt: skip
    entities = ("event/transit-budget-vote", "org/city-council")
    candidate = Candidate(entities, (names_only, hit), later, later, "high")
    skip = {"action": "skip", "reason": "covered", "story_type": None, "angle": None,
            "follows": None, "evidence_ids": [names_only]}  # fmt: skip
    model = ScriptedModel({"desk.decide": [skip], "answer.questions": []})
    Pipeline.open(setup[0], engine, model, model, judge=model).process(candidate, later)
    assert not [t for t in model.tasks if t.name == "answer.questions"]


def test_an_unusable_answer_is_logged_and_an_outage_stops_the_run(setup) -> None:  # type: ignore[no-untyped-def]
    import pytest

    from newsroom_agents.models import ModelUnavailable
    from newsroom_core.pipeline import _candidate_key

    _asked(setup[1], NOW)
    later = NOW + timedelta(days=2)
    post, _ = _answering(setup, "high", later, [{"answers": [{"n": 9, "span": "x"}]}])
    from newsroom_agents.scout import Candidate

    entities = ("event/transit-budget-vote", "org/city-council")
    key = _candidate_key(Candidate(entities, (post,), later, later, "high"))
    assert "answers_skipped" in [e.status for e in EventLog(setup[1]).history(key)]

    def down(task: Any) -> Any:
        raise ModelUnavailable("the judge's model is down")

    with pytest.raises(ModelUnavailable):
        _answering(setup, "medium", later + timedelta(days=1), down)


def test_a_retracted_claim_never_reaches_the_consistency_judge(setup) -> None:  # type: ignore[no-untyped-def]
    """Adversarial (docs/memory.md Part 1, Corrections in memory): a claim we retracted is
    never offered as what a new story must agree with, so the mistake doesn't spread."""
    from newsroom_memory.claims import FactLedger

    story_id, engine = _published(setup)
    pipeline = Pipeline.open(setup[0], engine, ScriptedModel({}), ScriptedModel({}))
    entities = ("event/transit-budget-vote",)
    assert len(pipeline._published_claims(entities)) == 3
    wrong = FactLedger(engine).of_stories([story_id])[(story_id, 1)]
    assert wrong.id is not None and FactLedger(engine).retract(wrong.id, NOW)
    past = pipeline._published_claims(entities)
    assert [p.id for p in past] == [f"{story_id}#0", f"{story_id}#2"]
    assert all(p.text != STORY["claims"][1]["text"] for p in past)


def test_a_superseded_claim_never_reaches_the_consistency_judge(setup) -> None:  # type: ignore[no-untyped-def]
    """A newer fact on the same key replaced it: the old date is history, so a story saying the
    new date isn't flagged for contradicting it."""
    from dataclasses import replace as changed

    from newsroom_memory.claims import FactLedger

    date = {"n": 1, "kind": "fact", "entity": "event/transit-budget-vote", "attribute": "date",
            "value": "March 12"}  # fmt: skip
    rest = [{"n": n, "kind": "opinion", "entity": None, "attribute": None, "value": None}
            for n in (2, 3)]  # fmt: skip
    story_id, engine = _published(setup, [date, *rest])
    ledger = FactLedger(engine)
    old = ledger.of_stories([story_id])[(story_id, 0)]
    ledger.record(changed(old, id=None, story_id="st_newer", text="The vote moves to March 19",
                          value="March 19", valid_at=datetime(2026, 11, 30, tzinfo=UTC),
                          created_at=None), NOW)  # fmt: skip
    pipeline = Pipeline.open(setup[0], engine, ScriptedModel({}), ScriptedModel({}))
    past = pipeline._published_claims(("event/transit-budget-vote",))
    assert f"{story_id}#0" not in [p.id for p in past] and len(past) == 2


def test_a_story_from_before_the_facts_ledger_keeps_all_its_claims(setup) -> None:  # type: ignore[no-untyped-def]
    """No facts recorded (it went out before ADR 0074): every claim still counts."""
    first, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    row = StoryLedger(engine).get(first.story_id or "")
    assert row is not None
    StoryLedger(engine).save(row.frontmatter.model_copy(update={"status": "published"}), row.body)
    pipeline = Pipeline.open(setup[0], engine, ScriptedModel({}), ScriptedModel({}))
    assert len(pipeline._published_claims(("event/transit-budget-vote",))) == 3


def test_a_retracted_claim_never_reaches_the_writer(setup) -> None:  # type: ignore[no-untyped-def]
    """Adversarial: the writer sees our past coverage (the story a follow-up follows first),
    never a claim we retracted: today it gets our headlines and dates, never claims. The safety
    case for #234, which gives the writer current claims: keep it passing."""
    from newsroom_agents.writer import Brief, brief_material
    from newsroom_memory.claims import FactLedger

    story_id, engine = _published(setup)
    ledger = FactLedger(engine)
    wrong = ledger.of_stories([story_id])[(story_id, 0)]
    assert wrong.id is not None
    ledger.retract(wrong.id, NOW)
    pipeline = Pipeline.open(setup[0], engine, ScriptedModel({}), ScriptedModel({}))
    coverage = pipeline._with_followed(pipeline._coverage(("event/transit-budget-vote",))[0],
                                       story_id)  # fmt: skip
    assert [c.story_id for c in coverage] == [story_id]
    brief = Brief("city-hall", "breaking", "angle", [], [], coverage, "")
    ours = [d.text for d in brief_material(brief) if d.id == story_id]
    assert ours and all(wrong.text not in text for text in ours)


def test_the_desk_sees_related_stories_from_memory_never_as_threads(setup) -> None:  # type: ignore[no-untyped-def]
    """ADR 0077: this beat's stories Recall finds for the candidate's words, naming other
    entities, join the coverage as related; their evidence counts as reported; threads stay in
    code, from stories on the same entities only."""
    first, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    pack, _, _ = setup
    pipeline = Pipeline.open(pack, engine, ScriptedModel({}), ScriptedModel({}))
    about = "the transit budget vote moves to March 12"
    coverage, cited, threads = pipeline._coverage(("event/some-other-vote",), about)
    assert [(c.story_id, c.nearby) for c in coverage] == [(first.story_id, True)]
    assert threads == {}  # a related story never anchors a thread
    assert {COUNCIL, MAYOR} <= cited  # what it cited counts as reported
    # Same entities: plain coverage, as before, and never twice
    same, _, _ = pipeline._coverage(("event/transit-budget-vote",), "transit budget vote")
    assert [(c.story_id, c.nearby) for c in same] == [(first.story_id, False)]
    # No words to search with: same entities only
    assert pipeline._coverage(("event/some-other-vote",), "")[0] == []


def test_through_the_pipeline_the_desk_sees_it_and_the_writer_never(setup) -> None:  # type: ignore[no-untyped-def]
    """Review: end to end. A candidate on other entities, worded like a story we ran: the
    desk's task shows that story as related; the writer's never does."""
    from newsroom_agents.models import ModelError
    from newsroom_agents.scout import Candidate
    from newsroom_memory.evidence import EvidenceItem

    first, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    pack, _, _ = setup
    item = EvidenceItem("https://x.com/RidersUnion/status/1", "x_post", "high",
                        "The riders union says the full council vote on the transit budget "
                        "moves to March 12 and they will pack the hall.",
                        source="@RidersUnion", published_at=NOW)  # fmt: skip
    ev = _hall(engine).add(item, NOW)
    candidate = Candidate(("org/riders-union",), (ev,), NOW, NOW, "high")
    pitch = {**PITCH, "evidence_ids": [ev], "angle": "Riders plan to pack the March 12 vote."}
    model = ScriptedModel({"desk.decide": [pitch], "writer.write": [STORY]})
    with pytest.raises(ModelError):  # the scripted draft cites the first story's sources
        Pipeline.open(pack, engine, model, model).process(candidate, NOW)
    [desk_task] = [t for t in model.tasks if t.name == "desk.decide"]
    shown = {d.id: d.text for d in desk_task.data}
    assert shown[first.story_id or ""].startswith("[a related story of ours")
    [write_task] = [t for t in model.tasks if t.name == "writer.write"]
    assert first.story_id not in {d.id for d in write_task.data}


def _archive(engine: Any, title: str, text: str, beat: str = "city-hall") -> str:
    """One item of past coverage, as `newsroom memory import` stores it (ADR 0078)."""
    from newsroom_memory.items import MemoryIndex, MemoryItem

    ref = "imp_" + hashlib.sha256(f"{beat}\n{title}".encode()).hexdigest()[:16]
    MemoryIndex(engine).put(MemoryItem(kind="imported", ref=ref, beat=beat, title=title,
                                       text=text, as_of=datetime(2024, 11, 2, tzinfo=UTC),
                                       source="Metro Ledger"), NOW)  # fmt: skip
    return ref


def test_the_desk_sees_past_coverage_imported_from_the_archive(setup) -> None:  # type: ignore[no-untyped-def]
    """#293: this beat's imported past coverage about the same news reaches the desk as context,
    labelled as a story we ran before this newsroom, never one to follow, never a thread; one
    common word, or another beat's archive, never does."""
    from newsroom_agents.models import ModelError
    from newsroom_agents.scout import Candidate
    from newsroom_memory.evidence import EvidenceItem

    pack, engine, _ = setup
    said = "The full council vote on the transit budget moves to March 12, the clerk said."
    ours = _archive(engine, "Council moves transit budget vote to March 12", said)
    _archive(engine, "Council picnic set for June", "The council picnic is in June.")
    _archive(
        engine, "Transit budget vote moves to March 12", "Another beat's copy.", beat="transit"
    )
    pipeline = Pipeline.open(pack, engine, ScriptedModel({}), ScriptedModel({}))
    about = "the full council vote on the transit budget moves to March 12"
    coverage, cited, threads = pipeline._coverage(("event/transit-budget-vote",), about, NOW)
    assert [(c.story_id, c.nearby, c.imported, c.published) for c in coverage] == [
        (ours, True, True, "2024-11-02")
    ]
    assert "clerk said" in coverage[0].excerpt and not cited and threads == {}
    # Through the desk: shown with its own label, and never a story the desk may follow
    item = EvidenceItem("https://x.com/CityCouncil/status/9", "x_post", "high",
                        "The full council vote on the transit budget moves to March 12.",
                        source="@CityCouncil", published_at=NOW)  # fmt: skip
    ev = _hall(engine).add(item, NOW)
    candidate = Candidate(("event/transit-budget-vote",), (ev,), NOW, NOW, "high")
    model = ScriptedModel({"desk.decide": [{**PITCH, "evidence_ids": [ev]}],
                           "writer.write": [STORY]})  # fmt: skip
    with pytest.raises(ModelError):  # the scripted draft cites other sources: stop after the desk
        pipeline = Pipeline.open(pack, engine, model, model)
        pipeline.process(candidate, NOW)
    [desk_task] = [t for t in model.tasks if t.name == "desk.decide"]
    shown = {d.id: d.text for d in desk_task.data}
    assert shown[ours].startswith("[a story we ran before this newsroom, 2024-11-02")
    assert "clerk said" in shown[ours]  # the passage, as data
    assert ours not in str(desk_task.schema)  # never followed


def test_a_long_archive_story_shows_the_passage_that_made_it_count(setup) -> None:  # type: ignore[no-untyped-def]
    """Review: in a long imported story, the desk reads the passage about the candidate, and the
    same-thing test counts only that passage and the title."""
    pack, engine, _ = setup
    filler = " ".join(["The parks department planted trees along the river."] * 30)
    said = "The full council vote on the transit budget moves to March 12, the clerk said."
    ours = _archive(engine, "Notebook", f"{filler} {said} {filler}")
    pipeline = Pipeline.open(pack, engine, ScriptedModel({}), ScriptedModel({}))
    about = "the full council vote on the transit budget moves to March 12"
    coverage, _, _ = pipeline._coverage(("event/transit-budget-vote",), about, NOW)
    [found] = [c for c in coverage if c.story_id == ours]
    assert "clerk said" in found.excerpt and len(found.excerpt) <= 400


def test_one_common_word_is_never_a_related_story(setup) -> None:  # type: ignore[no-untyped-def]
    """Review: a mature beat shares words everywhere; one in common isn't the same thing."""
    first, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    pack, _, _ = setup
    pipeline = Pipeline.open(pack, engine, ScriptedModel({}), ScriptedModel({}))
    coverage, _, _ = pipeline._coverage(("event/some-other-vote",), "a council picnic", NOW)
    assert first.story_id not in [c.story_id for c in coverage]


def test_shared_words_count_the_whole_candidate(setup) -> None:  # type: ignore[no-untyped-def]
    """Code review: never only the first few dozen words of a long candidate."""
    first, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    pack, _, _ = setup
    pipeline = Pipeline.open(pack, engine, ScriptedModel({}), ScriptedModel({}))
    filler = " ".join(f"unrelated{n}" for n in range(50))  # past the old 32-word cap
    about = f"{filler} the transit budget vote moves to March"
    coverage, _, _ = pipeline._coverage(("event/some-other-vote",), about, NOW)
    assert first.story_id in [c.story_id for c in coverage]


def test_an_assignment_cannot_follow_a_related_story(setup) -> None:  # type: ignore[no-untyped-def]
    """PR review: a person's decision obeys the same rule as the desk's schema (ADR 0077)."""
    from newsroom_agents.desk import DeskDecision
    from newsroom_agents.scout import Candidate
    from newsroom_memory.evidence import EvidenceItem

    first, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    pack, _, _ = setup
    item = EvidenceItem("https://x.com/RidersUnion/status/2", "x_post", "high",
                        "The riders union says the full council vote on the transit budget "
                        "moves to March 12.", source="@RidersUnion", published_at=NOW)  # fmt: skip
    ev = _hall(engine).add(item, NOW)
    candidate = Candidate(("org/riders-union",), (ev,), NOW, NOW, "high")
    follow = DeskDecision("follow_up", "more on it", "follow_up", "Riders react.",
                          first.story_id, (ev,))  # fmt: skip
    pipeline = Pipeline.open(pack, engine, ScriptedModel({}), ScriptedModel({}))
    with pytest.raises(ValueError, match="related story"):
        pipeline.process(candidate, NOW, decision=follow)


def test_the_followed_story_comes_with_its_current_dated_claims(setup) -> None:  # type: ignore[no-untyped-def]
    """ADR 0077 (#234): what the followed story reported that's still current, each dated; a
    retracted claim never; from its frontmatter's checked claims if it went out before facts."""
    from newsroom_core.queue import Queue
    from newsroom_memory.claims import FactLedger

    first, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    pack, _, stories = setup
    pipeline = Pipeline.open(pack, engine, ScriptedModel({}), ScriptedModel({}))
    story_id = first.story_id or ""
    # Before it went out: no facts yet, its checked claims as of when it was written
    [before] = pipeline._with_followed([], story_id)
    assert len(before.claims) == 3 and all("(as of 2026-11-24)" in c for c in before.claims)
    Queue(engine, stories, stories.parent / "site").approve(story_id, pack, NOW, by="editor")
    ledger = FactLedger(engine)
    wrong = ledger.of_stories([story_id])[(story_id, 1)]
    assert wrong.id is not None and ledger.retract(wrong.id, NOW)
    [after] = pipeline._with_followed([], story_id)
    assert len(after.claims) == 2 and not any(wrong.text in c for c in after.claims)
    # Already in the coverage: the same claims added to it, never listed twice
    listed = pipeline._coverage(("event/transit-budget-vote",))[0]
    [kept] = pipeline._with_followed(listed, story_id)
    assert kept.claims == after.claims


def test_the_followed_claims_merge_claim_by_claim(setup, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Review: a story out before the ledger, one claim retracted since: its other checked claims
    stay; an opinion fact never comes; another beat's story is followed by its headline only."""
    from dataclasses import replace as changed

    from newsroom_core.queue import Queue
    from newsroom_memory.claims import FactLedger

    first, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    pack, _, stories = setup
    story_id = first.story_id or ""
    with monkeypatch.context() as patched:  # out before the ledger: no facts recorded
        patched.setattr(Queue, "_remember", lambda *a, **k: None)
        queue = Queue(engine, stories, stories.parent / "site")
        queue.approve(story_id, pack, NOW, by="editor")
    queue.retract(story_id, 1, NOW, by="editor", reason="wrong")  # records and retracts one
    pipeline = Pipeline.open(pack, engine, ScriptedModel({}), ScriptedModel({}))
    [followed] = pipeline._with_followed([], story_id)
    assert len(followed.claims) == 2  # the other two, from the frontmatter
    ledger = FactLedger(engine)
    first_fact = ledger.record(changed(ledger.of_stories([story_id])[(story_id, 1)], id=None,
                                       position=0, retracted=False, expired_at=None,
                                       created_at=None, kind="opinion"), NOW)  # fmt: skip
    assert first_fact.kind == "opinion"
    [now_followed] = pipeline._with_followed([], story_id)
    assert len(now_followed.claims) == 1  # the opinion is left out
    other = pipeline.pack.beat.model_copy(update={"beat": "elsewhere"})
    pipeline.pack = changed(pipeline.pack, beat=other)
    [theirs] = pipeline._with_followed([], story_id)  # another beat's: its headline, no claims
    assert theirs.story_id == story_id and theirs.claims == ()


def test_the_consistency_judge_sees_related_claims_never_history(setup) -> None:  # type: ignore[no-untyped-def]
    """ADR 0077 (#235): claims we published on other entities, found through Recall, reach the
    consistency judge; a retracted or superseded one never does (docs/memory.md, Corrections in
    memory)."""
    from newsroom_core.queue import Queue
    from newsroom_memory.claims import FactLedger

    first, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    pack, _, stories = setup
    story_id = first.story_id or ""
    Queue(engine, stories, stories.parent / "site").approve(story_id, pack, NOW, by="editor")
    pipeline = Pipeline.open(pack, engine, ScriptedModel({}), ScriptedModel({}))
    about = "the full council vote on the transit budget moves to March 12"
    past = pipeline._published_claims(("event/some-other-vote",), about, NOW)
    assert f"{story_id}#0" in {p.id for p in past}  # the claim its words match
    assert all(p.header.startswith(f"our story {story_id}") for p in past)
    # Retracted: never again (superseded facts are left out by Recall itself: test_recall)
    ledger = FactLedger(engine)
    wrong = ledger.of_stories([story_id])[(story_id, 0)]
    assert wrong.id is not None and ledger.retract(wrong.id, NOW)
    left = {p.id for p in pipeline._published_claims(("event/some-other-vote",), about, NOW)}
    assert f"{story_id}#0" not in left
    # Same entities, as before: retracted never; the related list never repeats one
    same = [p.id for p in pipeline._published_claims(("event/transit-budget-vote",), about, NOW)]
    assert len(same) == len(set(same)) and f"{story_id}#0" not in same


def test_a_persons_story_never_reaches_the_judge_through_memory(setup) -> None:  # type: ignore[no-untyped-def]
    """ADR 0046: a person's claims never count as checked, found by Recall or not."""
    from newsroom_memory.claims import Fact, FactLedger

    first, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    pack, _, _ = setup
    story_id = first.story_id or ""
    row = StoryLedger(engine).get(story_id)
    assert row is not None
    live = row.frontmatter.model_copy(update={"status": "published", "author": "human"})
    StoryLedger(engine).save(live, row.body)
    FactLedger(engine).record(Fact(story_id, 0, "city-hall", "The vote moves to March 12",
                                   "fact", None, None, None, NOW), NOW)  # fmt: skip
    pipeline = Pipeline.open(pack, engine, ScriptedModel({}), ScriptedModel({}))
    about = "the vote moves to March 12"
    assert pipeline.recall is not None
    found = pipeline.recall.search(about, NOW, beat="city-hall", kinds=["fact"])
    assert found  # memory finds it: only the author rule keeps it from the judge
    assert pipeline._published_claims(("event/some-other-vote",), about, NOW) == []


def test_related_claims_need_real_overlap_and_only_fill_spare_room(setup, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Review blocker: one common word never brings a claim to the judge; related claims only
    take room the claims on the same entities leave."""
    import newsroom_core.pipeline as pipeline_module
    from newsroom_core.queue import Queue

    first, engine, _ = run(setup, {"desk.decide": [PITCH], "writer.write": [STORY]})
    pack, _, stories = setup
    story_id = first.story_id or ""
    Queue(engine, stories, stories.parent / "site").approve(story_id, pack, NOW, by="editor")
    pipeline = Pipeline.open(pack, engine, ScriptedModel({}), ScriptedModel({}))
    assert pipeline._published_claims(("event/some-other-vote",), "a council picnic", NOW) == []
    about = "the full council vote on the transit budget moves to March 12"
    monkeypatch.setattr(pipeline_module, "MAX_PAST_CLAIMS", 0)  # no room left at all
    assert pipeline._published_claims(("event/some-other-vote",), about, NOW) == []
    monkeypatch.setattr(pipeline_module, "MAX_PAST_CLAIMS", 1)  # room for one
    assert [p.id for p in pipeline._published_claims(("event/some-other-vote",), about, NOW)] == [
        f"{story_id}#0"]  # fmt: skip
