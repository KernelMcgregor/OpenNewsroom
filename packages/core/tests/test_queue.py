"""The approval queue: a person approves (re-verified against today's data, then published) or
rejects (which frees the story's evidence). Blocked stories need an explicit override."""

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from newsroom_agents.models import ScriptedModel
from newsroom_agents.scout import FixtureXSource, Scout
from newsroom_core.beatpack import load_beat
from newsroom_core.pipeline import Pipeline
from newsroom_core.queue import Queue, QueueError
from newsroom_core.storyfile import StoryFile
from newsroom_memory.db import create_engine, migrate
from newsroom_memory.events import EventLog
from newsroom_memory.evidence import EvidenceStore
from newsroom_memory.ledger import StoryLedger


def _cases() -> Any:
    """The pipeline tests' scripted answers (importlib mode can't import a sibling test)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "pipeline_cases", Path(__file__).with_name("test_pipeline.py")
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_c = _cases()
FABRICATED, PITCH, STORY = _c.FABRICATED, _c.PITCH, _c.STORY

CITY_HALL = Path(__file__).parents[3] / "beats" / "examples" / "city-hall"
NOW = datetime(2026, 11, 24, 18, 0, tzinfo=UTC)
LATER = datetime(2026, 11, 24, 19, 0, tzinfo=UTC)


@pytest.fixture
def home(tmp_path: Path) -> Iterator[tuple[Any, Path]]:
    engine = create_engine(f"sqlite:///{tmp_path / 'newsroom.db'}")
    migrate(engine)
    yield engine, tmp_path
    engine.dispose()


def queued(home: tuple[Any, Path], answers: dict[str, Any], pack: Any = None) -> tuple[str, Queue]:
    engine, root = home
    pack = pack or load_beat(CITY_HALL)
    store = EvidenceStore(engine, beat="city-hall")
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = (
        Scout(pack.sources, pack.index, store, x=x)
        .sweep(datetime(2026, 11, 24, tzinfo=UTC), NOW)
        .candidates
    )
    model = ScriptedModel(answers)
    result = Pipeline.open(pack, engine, model, model).process(candidate, NOW)
    assert result.story_id is not None
    return result.story_id, Queue(engine, root / "stories", root / "site")


def test_pending_lists_queued_stories_with_their_state(home) -> None:  # type: ignore[no-untyped-def]
    story_id, queue = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})
    [item] = queue.pending()
    assert (item.story_id, item.blocked, item.headline) == (story_id, False, STORY["headline"])


def test_approve_re_verifies_then_publishes(home) -> None:  # type: ignore[no-untyped-def]
    story_id, queue = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})
    result = queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    story = queue.story(story_id)
    assert story.frontmatter.status == "published"
    channels = story.frontmatter.channels or {}
    assert channels["site_markdown"].status == "published"
    assert channels["site_markdown"].remote_id == (
        "2026/11/24/council-vote-on-transit-budget-moves-to-march-12.md"
    )
    assert (
        home[1] / "site" / "2026/11/24/council-vote-on-transit-budget-moves-to-march-12.md"
    ).exists()
    assert result.skipped == ["x_thread"]  # in beat.yaml, not built yet
    statuses = [e.status for e in EventLog(home[0]).history(story_id)]
    assert statuses[-2:] == ["approved", "published"]
    assert queue.pending() == []


def test_approval_keeps_each_claims_fact_label(home) -> None:  # type: ignore[no-untyped-def]
    """Approval re-checks with code and rewrites the claims; their labels (ADR 0074) stay."""
    from newsroom_agents.labels import ClaimLabeller
    from newsroom_agents.prompts import load_prompt

    engine, root = home
    pack = load_beat(CITY_HALL)
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = (Scout(pack.sources, pack.index, EvidenceStore(engine, beat="city-hall"), x=x)
                   .sweep(datetime(2026, 11, 24, tzinfo=UTC), NOW).candidates)  # fmt: skip
    label = {"kind": "fact", "entity": None, "attribute": "date", "value": "March 12"}
    model = ScriptedModel({"desk.decide": [PITCH], "writer.write": [STORY], "label.claims": [
        {"labels": [{"n": n, **label} for n in (1, 2, 3)]}]})  # fmt: skip
    pipeline = Pipeline.open(pack, engine, model, model)
    pipeline.labeller = ClaimLabeller(model, load_prompt("label-claims"))
    story_id = pipeline.process(candidate, NOW).story_id or ""
    queue = Queue(engine, root / "stories", root / "site")
    queue.approve(story_id, pack, LATER, by="editor")
    first = queue.story(story_id).frontmatter.claims[0]
    assert first.fact is not None and first.fact.value == "March 12"


def _labelled_story(home: tuple[Any, Path], labels: list[dict[str, Any]]) -> tuple[str, Queue]:
    """A clean story with its claims labelled (ADR 0074), queued."""
    from newsroom_agents.labels import ClaimLabeller
    from newsroom_agents.prompts import load_prompt

    engine, root = home
    pack = load_beat(CITY_HALL)
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = (Scout(pack.sources, pack.index, EvidenceStore(engine, beat="city-hall"), x=x)
                   .sweep(datetime(2026, 11, 24, tzinfo=UTC), NOW).candidates)  # fmt: skip
    model = ScriptedModel({"desk.decide": [PITCH], "writer.write": [STORY],
                           "label.claims": [{"labels": labels}]})  # fmt: skip
    pipeline = Pipeline.open(pack, engine, model, model)
    pipeline.labeller = ClaimLabeller(model, load_prompt("label-claims"))
    story_id = pipeline.process(candidate, NOW).story_id or ""
    return story_id, Queue(engine, root / "stories", root / "site")


VOTE = "event/transit-budget-vote"
DATE = {"n": 1, "kind": "fact", "entity": VOTE, "attribute": "date", "value": "March 12"}
RESULT = {"n": 2, "kind": "fact", "entity": None, "attribute": "result", "value": "7-2"}
SAID = {"n": 3, "kind": "attributed", "entity": "person/maria-alvarez", "attribute": None,
        "value": None}  # fmt: skip


def test_a_story_that_goes_live_records_its_claims_as_dated_facts(home) -> None:  # type: ignore[no-untyped-def]
    """ADR 0074: each claim kept with its label; when it was true is the earliest evidence it
    cites, worked out in code; nothing recorded until a channel went live, and never twice."""
    from newsroom_memory.claims import FactLedger

    engine, _ = home
    story_id, queue = _labelled_story(home, [DATE, RESULT, SAID])
    ledger = FactLedger(engine)
    assert ledger.of_stories([story_id]) == {}  # queued: nothing said yet
    queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    found = ledger.of_stories([story_id])
    assert sorted(found) == [(story_id, 0), (story_id, 1), (story_id, 2)]
    date = found[(story_id, 0)]
    assert (date.kind, date.entity, date.attribute_key, date.value) == (
        "fact", VOTE, "date", "March 12")  # fmt: skip
    council = EvidenceStore(engine).get(date.evidence[0])
    assert council is not None and date.valid_at == council.item.published_at
    data_only = found[(story_id, 1)]  # cites only the beat's data: true when it was written
    assert data_only.valid_at == queue.story(story_id).frontmatter.created
    assert found[(story_id, 2)].kind == "attributed"
    assert [f.id for f in ledger.current(entity=VOTE)] == [date.id]
    # Recording again (a retry of a channel that failed, say) adds nothing
    queue._remember(story_id, queue.story(story_id), LATER)
    assert len(ledger.of_stories([story_id])) == 3


def test_a_newer_story_citing_old_background_still_supersedes(home) -> None:  # type: ignore[no-untyped-def]
    """Review blocker: two stories through the queue. The newer says the vote moved again and
    cites an old agenda beside today's news: it's today's news (its newest evidence), so it
    closes the older date, never stored as a late report that leaves the stale date current."""
    from newsroom_core.ids import new_story_id
    from newsroom_memory.claims import FactLedger
    from newsroom_memory.evidence import EvidenceItem

    engine, _ = home
    first, queue = _labelled_story(home, [DATE, RESULT, SAID])
    pack = load_beat(CITY_HALL)
    queue.approve(first, pack, LATER, by="editor")
    store = EvidenceStore(engine, beat="city-hall")
    nov1, nov30 = datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 11, 30, tzinfo=UTC)
    old = store.add(
        EvidenceItem(
            "https://city.example/agenda-nov-1",
            "document",
            "high",
            "Agenda: the transit budget vote.",
            published_at=nov1,
        ),
        LATER,
    )
    news = store.add(EvidenceItem("https://city.example/vote-moves", "article", "high",
                                  "The full council vote moves to March 19.", published_at=nov30),
                     LATER)  # fmt: skip
    row = StoryLedger(engine).get(first)
    assert row is not None
    front = row.frontmatter.model_dump(mode="json", exclude_none=True)
    moved = {
        "text": "The full council vote moves to March 19",
        "verdict": "pass",
        "via": [old, news],
        "fact": {**{k: v for k, v in DATE.items() if k != "n"}, "value": "March 19"},
    }
    second = new_story_id(datetime(2026, 12, 1, tzinfo=UTC))
    sources = [{"id": e, "url": u, "kind": k, "trust": "high"} for e, u, k in (
        (old, "https://city.example/agenda-nov-1", "document"),
        (news, "https://city.example/vote-moves", "article"))]  # fmt: skip
    front |= {"id": second, "status": "queued", "claims": [moved], "sources": sources,
              "created": "2026-12-01T09:00:00Z"}  # fmt: skip
    front.pop("channels", None)
    StoryLedger(engine).save(row.frontmatter.model_validate(front),
                             row.body.replace("March 12", "March 19"))  # fmt: skip
    queue.approve(second, pack, datetime(2026, 12, 1, 10, tzinfo=UTC), by="editor",
                  despite_problems=True)  # fmt: skip
    ledger = FactLedger(engine)
    newer = ledger.of_stories([second])[(second, 0)]
    assert newer.valid_at == datetime(2026, 11, 30, tzinfo=UTC) and newer.expired_at is None
    assert ledger.of_stories([first])[(first, 0)].superseded_by == newer.id
    assert [f.value for f in ledger.current(entity=VOTE)] == ["March 19"]


def test_a_claim_that_failed_its_check_never_closes_a_fact(home) -> None:  # type: ignore[no-untyped-def]
    """Review: a claim a person published over a failing check is kept without its key, so it
    can be retracted but never closes what the verifier did check."""
    from newsroom_memory.claims import FactLedger

    engine, _ = home
    story_id, queue = _labelled_story(home, [DATE, RESULT, SAID])
    story = queue.story(story_id)
    claims = [c.model_copy(update={"verdict": "fail"}) if i == 0 else c
              for i, c in enumerate(story.frontmatter.claims)]  # fmt: skip
    failed = StoryFile(story.frontmatter.model_copy(update={"claims": claims}), story.body)
    queue._remember(story_id, failed, LATER)
    kept = FactLedger(engine).of_stories([story_id])[(story_id, 0)]
    assert (kept.kind, kept.entity, kept.attribute_key, kept.value) == ("fact", None, None, None)


def test_a_persons_own_story_records_no_facts(home) -> None:  # type: ignore[no-untyped-def]
    """ADR 0046: a person's claims never count as checked facts."""
    from newsroom_memory.claims import FactLedger

    engine, _ = home
    story_id, queue = _labelled_story(home, [DATE, RESULT, SAID])
    row = StoryLedger(engine).get(story_id)
    assert row is not None
    StoryLedger(engine).save(row.frontmatter.model_copy(update={"author": "human"}), row.body)
    queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    assert FactLedger(engine).of_stories([story_id]) == {}


def test_a_failure_recording_facts_never_undoes_the_publish(home, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from newsroom_memory.claims import FactLedger

    engine, _ = home
    story_id, queue = _labelled_story(home, [DATE, RESULT, SAID])

    def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("database went away")

    monkeypatch.setattr(FactLedger, "record", broken)
    queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    assert queue.story(story_id).frontmatter.status == "published"
    statuses = [e.status for e in EventLog(engine).history(story_id)]
    assert "facts_failed" in statuses


def test_a_claim_that_failed_to_record_is_shown_and_recorded_again(home, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """#263: a claim the ledger couldn't keep is listed with why, until a retry records it.
    Recording is idempotent, so a retry never adds a claim twice."""
    from newsroom_core.fact_history import unrecorded
    from newsroom_memory.claims import FactLedger

    engine, _ = home
    story_id, queue = _labelled_story(home, [DATE, RESULT, SAID])
    real = FactLedger.record

    def second_fails(self: Any, fact: Any, now: Any) -> Any:
        if fact.position == 1:  # an error whose text holds a secret: never shown (review)
            raise RuntimeError("could not connect to postgresql://newsroom:hunter2@db/home")
        return real(self, fact, now)

    monkeypatch.setattr(FactLedger, "record", second_fails)
    queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    [missing] = unrecorded(engine, story_id)
    assert missing.position == 1 and missing.error == "RuntimeError"
    assert "hunter2" not in str(EventLog(engine).history(story_id))  # never even logged
    assert set(FactLedger(engine).of_stories([story_id])) == {(story_id, 0), (story_id, 2)}
    monkeypatch.setattr(FactLedger, "record", real)
    assert queue.record_facts(story_id, LATER) == []  # nothing left unrecorded
    assert unrecorded(engine, story_id) == []
    assert len(FactLedger(engine).of_stories([story_id])) == 3  # each claim once
    assert queue.record_facts(story_id, LATER) == []  # again: nothing added


def test_an_older_failure_never_shows_its_text_and_a_retry_leaves_kept_claims(  # type: ignore[no-untyped-def]
    home, monkeypatch, caplog
) -> None:
    """Review (#304): an entry logged before #263 kept the exception's text, which can hold a
    database's password: never shown. A retry touches only claims with no fact, so an edited
    claim already kept logs nothing new. The detail goes to the server's log, secrets masked."""
    import logging

    from newsroom_core.fact_history import unrecorded
    from newsroom_memory.claims import FactLedger

    engine, _ = home
    story_id, queue = _labelled_story(home, [DATE, RESULT, SAID])
    real = FactLedger.record

    def second_fails(self: Any, fact: Any, now: Any) -> Any:
        if fact.position == 1:
            raise RuntimeError("could not connect to db as newsroom")
        return real(self, fact, now)

    monkeypatch.setattr(FactLedger, "record", second_fails)
    with caplog.at_level(logging.WARNING, logger="newsroom_core.queue"):
        queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    assert "claim 1 not recorded: RuntimeError: could not connect" in caplog.text
    EventLog(engine).record(story_id, "facts_failed", LATER, position=1,
                            error="postgresql://newsroom:hunter2@db/home refused")  # fmt: skip
    [missing] = unrecorded(engine, story_id)
    assert missing.error == "an error logged before #263" and "hunter2" not in missing.error
    before = len(EventLog(engine).history(story_id))
    assert queue.record_facts(story_id, LATER) == [1]  # still failing: one new entry, for 1
    after = EventLog(engine).history(story_id)[before:]
    assert [(e.status, e.note.get("position")) for e in after] == [("facts_failed", 1)]


def test_only_a_live_agent_story_has_facts_to_record(home) -> None:  # type: ignore[no-untyped-def]
    story_id, queue = _labelled_story(home, [DATE, RESULT, SAID])
    with pytest.raises(QueueError, match="went out"):
        queue.record_facts(story_id, LATER)  # queued: not out yet
    with pytest.raises(QueueError, match="no story"):
        queue.record_facts("st_nope", LATER)


def test_a_persons_story_has_no_facts_to_record(home) -> None:  # type: ignore[no-untyped-def]
    """ADR 0046: a person's claims never count as checked facts, so nothing is recorded."""
    story_id, queue = _labelled_story(home, [DATE, RESULT, SAID])
    queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    engine, _ = home
    ledger = StoryLedger(engine)
    row = ledger.get(story_id)
    assert row is not None
    ledger.save(row.frontmatter.model_copy(update={"author": "human"}), row.body)
    with pytest.raises(QueueError, match="written by a person"):
        queue.record_facts(story_id, LATER)


def test_a_published_story_is_exported_as_markdown_and_the_row_stays_the_story(home) -> None:  # type: ignore[no-untyped-def]
    from newsroom_core.storyfile import load_story

    story_id, queue = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})
    assert not (home[1] / "stories").exists()  # nothing on disk while it waits
    result = queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    assert result.export is not None and result.export.is_relative_to(home[1] / "stories")
    exported = load_story(result.export)
    assert exported.frontmatter == queue.story(story_id).frontmatter
    # Editing the export changes nothing: the row is the source of truth (ADR 0033).
    result.export.write_text(result.export.read_text().replace("published", "rejected", 1))
    assert queue.story(story_id).frontmatter.status == "published"


def test_a_failed_export_never_undoes_the_publish_and_can_be_redone(home, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import newsroom_core.queue as queue_module

    story_id, queue = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})

    def broken(story: Any, folder: Path) -> Path:
        raise OSError("disk full")

    monkeypatch.setattr(queue_module, "export_story", broken)
    result = queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    assert result.published == ["site_markdown"] and result.export is None
    assert queue.story(story_id).frontmatter.status == "published"
    failed = [e for e in EventLog(home[0]).history(story_id) if e.status == "export_failed"]
    assert failed and "disk full" in failed[0].note["error"]
    monkeypatch.undo()
    path = queue.export(story_id)
    assert path.is_file() and path.is_relative_to(home[1] / "stories")


def test_any_export_failure_leaves_the_publish_standing(home, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import newsroom_core.queue as queue_module
    from newsroom_core.storyfile import StoryFileError

    def invalid(story: Any, folder: Path) -> Path:
        raise StoryFileError("an export that doesn't validate")

    story_id, queue = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})
    monkeypatch.setattr(queue_module, "export_story", invalid)
    result = queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    assert result.published == ["site_markdown"] and result.export is None


def test_a_queued_story_has_no_channel_to_clear(home) -> None:  # type: ignore[no-untyped-def]
    story_id, queue = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})
    with pytest.raises(QueueError, match="only an approved story"):
        queue.clear_channel(story_id, "x_thread", LATER, by="editor")


def test_only_a_live_story_is_exported(home) -> None:  # type: ignore[no-untyped-def]
    story_id, queue = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})
    with pytest.raises(QueueError, match="hasn't gone live"):
        queue.export(story_id)


def test_a_rejected_story_is_never_exported(home) -> None:  # type: ignore[no-untyped-def]
    story_id, queue = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})
    queue.reject(story_id, LATER, by="editor", reason="not news")
    assert queue.story(story_id).frontmatter.status == "rejected"
    assert not (home[1] / "stories").exists()


def test_an_unknown_story_is_a_queue_error(home) -> None:  # type: ignore[no-untyped-def]
    _, queue = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})
    with pytest.raises(QueueError, match="no story"):
        queue.story("st_01JB0000000000000000000000")


def test_a_blocked_story_needs_an_explicit_override(home) -> None:  # type: ignore[no-untyped-def]
    answers = {"desk.decide": [PITCH], "writer.write": [FABRICATED],
               "writer.revise": [FABRICATED, FABRICATED]}  # fmt: skip
    story_id, queue = queued(home, answers)
    assert queue.pending()[0].blocked
    with pytest.raises(QueueError, match="We will win this vote"):
        queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    assert queue.story(story_id).frontmatter.status == "queued"
    queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor", despite_problems=True)
    assert queue.story(story_id).frontmatter.status == "published"
    approved = next(e for e in EventLog(home[0]).history(story_id) if e.status == "approved")
    assert approved.note["despite_problems"] is True and approved.note["by"] == "editor"


def test_approval_refuses_when_todays_data_contradicts_the_story(home, tmp_path) -> None:  # type: ignore[no-untyped-def]
    import shutil

    pack_copy = Path(shutil.copytree(CITY_HALL, tmp_path / "city-hall"))
    story_id, queue = queued(
        home, {"desk.decide": [PITCH], "writer.write": [STORY]}, load_beat(pack_copy)
    )
    votes = pack_copy / "data" / "votes.csv"
    votes.write_text(votes.read_text().replace(",7,2,passed", ",6,3,passed"))
    with pytest.raises(QueueError, match="7-2"):
        queue.approve(story_id, load_beat(pack_copy), LATER, by="editor")


def test_reject_frees_the_evidence(home) -> None:  # type: ignore[no-untyped-def]
    story_id, queue = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})
    engine, _ = home
    pipeline = Pipeline.open(load_beat(CITY_HALL), engine, ScriptedModel({}), ScriptedModel({}))
    entities = ("event/transit-budget-vote",)
    assert pipeline._coverage(entities)[1]  # cited while queued
    queue.reject(story_id, LATER, by="editor", reason="duplicate")
    assert queue.story(story_id).frontmatter.status == "rejected"
    assert pipeline._coverage(entities) == ([], set(), {})
    with pytest.raises(QueueError, match="rejected"):
        queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")


def test_a_failed_publish_is_recorded_and_can_be_retried(home, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from newsroom_publishers.site_markdown import PublishError, SiteMarkdown

    story_id, queue = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})
    original = SiteMarkdown.publish

    def down(self: SiteMarkdown, page: Any) -> Any:
        raise PublishError("site folder unavailable")

    monkeypatch.setattr(SiteMarkdown, "publish", down)
    result = queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    assert result.failed == ["site_markdown"]
    story = queue.story(story_id)
    assert story.frontmatter.status == "approved"
    assert (story.frontmatter.channels or {})["site_markdown"].status == "failed"
    assert "publish_failed" in [e.status for e in EventLog(home[0]).history(story_id)]
    monkeypatch.setattr(SiteMarkdown, "publish", original)
    retry = queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    assert retry.published == ["site_markdown"]
    assert queue.story(story_id).frontmatter.status == "published"


def test_a_publish_is_logged_before_the_final_save(home, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    story_id, queue = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})
    saves = []
    original = Queue._save

    def flaky(self: Queue, story: Any) -> None:
        saves.append(story.frontmatter.status)
        if story.frontmatter.status == "published":
            raise OSError("disk full")
        original(self, story)

    monkeypatch.setattr(Queue, "_save", flaky)
    with pytest.raises(OSError, match="disk full"):
        queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    statuses = [e.status for e in EventLog(home[0]).history(story_id)]
    assert "published" in statuses and statuses[-1] == "save_failed"


def test_override_is_recorded_only_when_it_was_needed(home) -> None:  # type: ignore[no-untyped-def]
    story_id, queue = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})
    queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor", despite_problems=True)
    approved = next(e for e in EventLog(home[0]).history(story_id) if e.status == "approved")
    assert approved.note["despite_problems"] is False


def test_an_approved_story_that_never_went_live_can_be_rejected(home, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from newsroom_publishers.site_markdown import PublishError, SiteMarkdown

    story_id, queue = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})

    def down(self: SiteMarkdown, page: Any) -> Any:
        raise PublishError("site folder unavailable")

    monkeypatch.setattr(SiteMarkdown, "publish", down)
    queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    queue.reject(story_id, LATER, by="editor", reason="changed my mind")
    assert queue.story(story_id).frontmatter.status == "rejected"


def test_a_story_the_claim_judge_failed_needs_the_override_and_keeps_its_record(home) -> None:  # type: ignore[no-untyped-def]
    # Approval re-verifies with code only, which passes; the judge's failure must not vanish.
    engine, root = home
    pack = load_beat(CITY_HALL)
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = (Scout(pack.sources, pack.index, EvidenceStore(engine, beat="city-hall"), x=x)
                   .sweep(datetime(2026, 11, 24, tzinfo=UTC), NOW).candidates)  # fmt: skip

    def contradicts(task: Any) -> dict[str, Any]:
        passages = [d for d in task.data if d.id.startswith("p") and "." not in d.id]
        return {"labels": [{"id": d.id, "label": "contradicts", "span": d.text}
                           for d in passages]}  # fmt: skip

    answers: dict[str, Any] = {"desk.decide": [PITCH], "writer.write": [STORY],
               "writer.revise": [STORY, STORY],
               "judge.claim": contradicts}  # fmt: skip
    model = ScriptedModel(answers)
    result = Pipeline.open(pack, engine, model, model, judge=model).process(
        candidate, NOW)  # fmt: skip
    assert result.action == "blocked" and result.story_id
    queue = Queue(engine, root / "stories", root / "site")
    with pytest.raises(QueueError, match="contradicts it"):
        queue.approve(result.story_id, pack, LATER, by="editor")
    queue.approve(result.story_id, pack, LATER, by="editor", despite_problems=True)
    front = queue.story(result.story_id).frontmatter
    assert front.review is not None and front.review.outcome == "block"
    assert any("contradicts it" in p for p in front.review.problems)
    assert any(c.verdict == "fail" for c in front.claims)
    event = next(e for e in EventLog(engine).history(result.story_id) if e.status == "approved")
    assert event.note["despite_problems"] is True
    # A retry (a channel failed) keeps the record and doesn't ask for the flag again.
    story = queue.story(result.story_id)
    front = story.frontmatter.model_copy(update={"status": "approved", "channels": None})
    StoryLedger(engine).save(front, story.body)
    queue.approve(result.story_id, pack, LATER, by="editor")
    again = queue.story(result.story_id).frontmatter
    assert again.review is not None and again.review.outcome == "block"
    assert any(c.verdict == "fail" for c in again.claims)


def test_a_retry_of_a_normal_approval_still_refuses_when_todays_data_fails(home, tmp_path) -> None:  # type: ignore[no-untyped-def]
    import shutil

    pack_copy = Path(shutil.copytree(CITY_HALL, tmp_path / "city-hall"))
    story_id, queue = queued(
        home, {"desk.decide": [PITCH], "writer.write": [STORY]}, load_beat(pack_copy)
    )
    story = queue.story(story_id)  # approved normally (a pass review), but nothing went live
    StoryLedger(home[0]).save(story.frontmatter.model_copy(update={"status": "approved"}),
                              story.body)  # fmt: skip
    votes = pack_copy / "data" / "votes.csv"
    votes.write_text(votes.read_text().replace(",7,2,passed", ",6,3,passed"))
    with pytest.raises(QueueError, match="7-2"):
        queue.approve(story_id, load_beat(pack_copy), LATER, by="editor")


def test_approval_keeps_the_stored_reasons_a_person_was_given(home) -> None:  # type: ignore[no-untyped-def]
    story_id, queue = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})
    story = queue.story(story_id)
    flag = 'claim "x" contradicts our story st_01JB0000000000000000000000: "Feb. 2"'
    review = story.frontmatter.review
    assert review is not None
    front = story.frontmatter.model_copy(
        update={"review": review.model_copy(update={"needs_human": [*review.needs_human, flag]})}
    )
    StoryLedger(home[0]).save(front, story.body)
    queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    after = queue.story(story_id).frontmatter.review
    assert after is not None and flag in after.needs_human


def test_an_approved_story_goes_out_as_an_x_thread_after_the_site(home) -> None:  # type: ignore[no-untyped-def]
    from newsroom_publishers.x_thread import XCredentials, XThread

    posted: list[dict[str, Any]] = []

    def fake_x(url: str, body: dict[str, Any], headers: dict[str, str]) -> Any:
        posted.append(body)
        return 201, {"data": {"id": str(2000 + len(posted))}}

    engine, root = home
    story_id, _ = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})
    x = XThread(XCredentials("k", "s", "t", "ts"), post=fake_x)
    queue = Queue(engine, root / "stories", root / "site", "https://news.example.com", x_thread=x)
    result = queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    assert result.published == ["site_markdown", "x_thread"]
    channels = queue.story(story_id).frontmatter.channels or {}
    assert channels["x_thread"].remote_id == "2001"
    assert "news.example.com/2026/11/24/" in posted[-1]["text"]  # the site's link, last


def test_without_the_sites_link_the_thread_fails_and_can_be_retried(home) -> None:  # type: ignore[no-untyped-def]
    from newsroom_publishers.x_thread import XCredentials, XThread

    engine, root = home
    story_id, _ = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})
    x = XThread(XCredentials("k", "s", "t", "ts"), post=lambda *a: (201, {"data": {"id": "1"}}))
    queue = Queue(engine, root / "stories", root / "site", None, x_thread=x)  # no base URL
    result = queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    assert result.published == ["site_markdown"] and result.failed == ["x_thread"]


def test_a_partly_posted_thread_is_never_posted_again(home) -> None:  # type: ignore[no-untyped-def]
    from newsroom_publishers.x_thread import XCredentials, XThread

    calls: list[dict[str, Any]] = []

    def flaky(url: str, body: dict[str, Any], headers: dict[str, str]) -> Any:
        calls.append(body)
        if len(calls) == 2:
            return 503, {"title": "Service Unavailable"}
        return 201, {"data": {"id": str(3000 + len(calls))}}

    engine, root = home
    story_id, _ = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})
    x = XThread(XCredentials("k", "s", "t", "ts"), post=flaky)
    queue = Queue(engine, root / "stories", root / "site", "https://news.example.com", x_thread=x)
    first = queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    assert first.failed == ["x_thread"] and "3001" in first.errors["x_thread"]
    channel = (queue.story(story_id).frontmatter.channels or {})["x_thread"]
    assert (channel.status, channel.remote_id) == ("failed", "3001")
    before = len(calls)
    retry = queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    assert len(calls) == before and retry.failed == ["x_thread"]
    assert "by hand" in retry.errors["x_thread"]
    assert f"queue clear-channel {story_id} x_thread" in retry.errors["x_thread"]
    # A person finished the thread by hand, then clears the channel: the next approval posts.
    queue.clear_channel(story_id, "x_thread", LATER, by="editor")
    assert "x_thread" not in (queue.story(story_id).frontmatter.channels or {})
    cleared = [e for e in EventLog(engine).history(story_id) if e.status == "channel_cleared"]
    assert cleared[0].note["was"]["remote_id"] == "3001" and cleared[0].note["by"] == "editor"
    with pytest.raises(QueueError, match="stays on the record"):
        queue.clear_channel(story_id, "site_markdown", LATER, by="editor")
    with pytest.raises(QueueError, match="no webhook channel"):
        queue.clear_channel(story_id, "webhook", LATER, by="editor")


def test_a_channel_the_log_shows_went_out_is_not_posted_twice(home, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from newsroom_publishers.x_thread import XCredentials, XThread

    calls: list[dict[str, Any]] = []

    def fake_x(url: str, body: dict[str, Any], headers: dict[str, str]) -> Any:
        calls.append(body)
        return 201, {"data": {"id": str(4000 + len(calls))}}

    engine, root = home
    story_id, _ = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})
    x = XThread(XCredentials("k", "s", "t", "ts"), post=fake_x)
    queue = Queue(engine, root / "stories", root / "site", "https://news.example.com", x_thread=x)
    original = Queue._save

    def flaky(self: Queue, story: Any) -> None:
        if story.frontmatter.status == "published":
            raise OSError("disk full")
        original(self, story)

    monkeypatch.setattr(Queue, "_save", flaky)
    with pytest.raises(OSError):
        queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    monkeypatch.setattr(Queue, "_save", original)
    posted = len(calls)
    queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    assert len(calls) == posted  # the log says both went out: nothing is posted again
    channels = queue.story(story_id).frontmatter.channels or {}
    assert channels["x_thread"].status == "published" and channels["x_thread"].remote_id == "4001"


def test_a_live_story_with_nothing_left_to_post_is_not_approved_again(home) -> None:  # type: ignore[no-untyped-def]
    story_id, queue = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})
    first = queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    assert first.skipped == ["x_thread"]  # no keys: nothing more can go out
    with pytest.raises(QueueError, match="published"):
        queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")


def test_an_approved_story_is_delivered_to_the_webhook(home) -> None:  # type: ignore[no-untyped-def]
    from dataclasses import replace

    from newsroom_publishers.webhook import Webhook

    sent: list[bytes] = []

    def receiver(url: str, data: bytes, headers: dict[str, str]) -> int:
        sent.append(data)
        return 200

    engine, root = home
    story_id, _ = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})
    pack = load_beat(CITY_HALL)
    pack = replace(
        pack, beat=pack.beat.model_copy(update={"publish": ["site_markdown", "webhook"]})
    )
    hook = Webhook("https://hooks.example.com/n", "s" * 20, post=receiver, sleep=lambda s: None)
    queue = Queue(engine, root / "stories", root / "site", webhook=hook)
    result = queue.approve(story_id, pack, LATER, by="editor")
    assert result.published == ["site_markdown", "webhook"] and len(sent) == 1


def _with_an_answer(queue: Queue, story_id: str, engine: Any) -> str:
    """The queued story, given a claim resting on a database answer (ADR 0071)."""
    from newsroom_schema.story import Story

    story = queue.story(story_id)
    data = story.frontmatter.model_dump(mode="json", exclude_none=True)
    ref = "q_0123456789abcdef"
    data["claims"].append({"text": "Maria Alvarez represents ward 3", "verdict": "pass",
                           "via": [ref]})  # fmt: skip
    data["queries"] = [{"id": ref, "connection": "hall", "params": [3], "rows_hash": "h",
                        "sql": "SELECT name FROM members WHERE ward = ?", "structure": "f",
                        "ran": "2026-11-24T18:00:00Z", "reads": ["members.name"]}]  # fmt: skip
    StoryLedger(engine).save(Story.model_validate(data), story.body)
    return ref


def test_approval_reads_a_storys_database_answers_again(home) -> None:  # type: ignore[no-untyped-def]
    from newsroom_agents.verifier import Answer

    engine, root = home
    story_id, plain = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})
    ref = _with_an_answer(plain, story_id, engine)
    seen: list[tuple[str, list[str]]] = []

    def read_again(changed: bool) -> Any:
        def answers(beat: str, given: list[Any], now: datetime) -> dict[str, Answer]:
            seen.append((beat, [a.id for a in given]))
            rows = (("Maria Alvarez", "4" if changed else "3"),)  # moved to ward 4, or not
            return {ref: Answer(ref, ("name", "ward"), rows, changed=changed)}

        return answers

    moved = Queue(engine, root / "stories", root / "site", answers=read_again(True))
    with pytest.raises(QueueError, match="3 is not in"):
        moved.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    assert seen == [("city-hall", [ref])]
    # Nowhere to read it again: it can't pass unread
    with pytest.raises(QueueError, match="can't be read"):
        plain.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    same = Queue(engine, root / "stories", root / "site", answers=read_again(False))
    same.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    assert same.story(story_id).frontmatter.status == "published"
    exported = next(t for f in (root / "stories").rglob("*.md") if story_id in (t := f.read_text()))
    assert ref in exported and "SELECT name FROM members" in exported  # what ran, not its rows


def test_the_pipeline_reads_a_briefs_answers_again_or_counts_them_gone(home) -> None:  # type: ignore[no-untyped-def]
    from newsroom_agents.verifier import Answer
    from newsroom_agents.writer import Brief
    from newsroom_schema.story import QueryAnswer

    engine, _ = home
    given = QueryAnswer(id="q_0123456789abcdef", connection="hall", sql="SELECT 1", params=[],
                        rows_hash="h", structure="f", ran=NOW, reads=[])  # fmt: skip
    brief = Brief("city-hall", "brief", "x", [], [], [], "", answers=(given,))
    model = ScriptedModel({})
    blind = Pipeline.open(load_beat(CITY_HALL), engine, model, model)
    assert blind._answers(brief, NOW)[given.id].gone  # nothing to read it with: it can't pass
    seeing = Pipeline.open(load_beat(CITY_HALL), engine, model, model)
    seeing.answers = lambda answers, now: {a.id: Answer(a.id, ("n",), (("1",),)) for a in answers}
    assert seeing._answers(brief, NOW)[given.id].rows == (("1",),)
    assert seeing._answers(Brief("city-hall", "brief", "x", [], [], [], ""), NOW) == {}


def test_the_gate_never_publishes_alone_what_a_re_read_says_needs_a_person(home) -> None:  # type: ignore[no-untyped-def]
    """The gate judged the pipeline's check; approval reads the answer again. If that re-read
    finds the answer now rests on what isn't confirmed, a person decides (ADR 0022, ADR 0071)."""
    from newsroom_agents.verifier import Answer
    from newsroom_core.queue import AUTO_APPROVER

    engine, root = home
    story_id, plain = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})
    ref = _with_an_answer(plain, story_id, engine)

    def unconfirmed(beat: str, given: list[Any], now: datetime) -> dict[str, Answer]:
        review = ("it reads members.name, whose meaning isn't confirmed",)
        return {ref: Answer(ref, ("name", "ward"), (("Maria Alvarez", "3"),), review=review)}

    queue = Queue(engine, root / "stories", root / "site", answers=unconfirmed)
    with pytest.raises(QueueError, match="can't publish alone"):
        queue.approve(story_id, load_beat(CITY_HALL), LATER, by=AUTO_APPROVER)
    assert queue.story(story_id).frontmatter.status == "queued"
    queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")  # a person may
    assert queue.story(story_id).frontmatter.status == "published"


def test_a_changed_answer_under_a_claim_code_cant_check_waits_for_a_person(home) -> None:  # type: ignore[no-untyped-def]
    from newsroom_agents.verifier import Answer
    from newsroom_core.queue import AUTO_APPROVER

    engine, root = home
    story_id, plain = queued(home, {"desk.decide": [PITCH], "writer.write": [STORY]})
    ref = _with_an_answer(plain, story_id, engine)

    def moved(beat: str, given: list[Any], now: datetime) -> dict[str, Answer]:
        return {ref: Answer(ref, ("name", "ward"), (("Bob Smith", "3"),), changed=True,
                            rows_hash="h2")}  # fmt: skip

    queue = Queue(engine, root / "stories", root / "site", answers=moved)
    with pytest.raises(QueueError, match="can't publish alone"):
        queue.approve(story_id, load_beat(CITY_HALL), LATER, by=AUTO_APPROVER)
    queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")  # a person decides
    claims = queue.story(story_id).frontmatter.claims
    assert [c.verdict for c in claims if ref in c.via] == ["needs_review"]


def test_a_claim_the_database_settles_cites_its_answer(home) -> None:  # type: ignore[no-untyped-def]
    """ADR 0071: a supporting or contradicting answer is cited, so the gate reads it again;
    not enough info cites nothing."""
    from newsroom_agents.db_check import DbCheck
    from newsroom_agents.writer import Brief, Draft, DraftClaim
    from newsroom_schema.story import QueryAnswer

    engine, _ = home
    model = ScriptedModel({})
    pipeline = Pipeline.open(load_beat(CITY_HALL), engine, model, model)
    answer = QueryAnswer(id="q_0123456789abcdef", connection="hall", sql="SELECT 1", params=[],
                         rows_hash="h", structure="f", ran=NOW, reads=[])  # fmt: skip
    asked: list[str] = []

    def database(claim: str, now: datetime) -> DbCheck | None:
        asked.append(claim)
        label = "supported" if "7-2" in claim else "not_enough_info"
        return DbCheck(label, "SELECT 1", answer if label == "supported" else None,  # type: ignore[arg-type]
                       shown="[database answer]\nvotes.result: passed")  # fmt: skip

    pipeline.database = database
    draft = Draft("h", "", "b", (DraftClaim("The committee voted 7-2", ("ev_1",)),
                                 DraftClaim("It is 12 days away", ("ev_1",)),
                                 DraftClaim("the plan is popular", ("ev_1",))))  # fmt: skip
    brief = Brief("city-hall", "brief", "x", [], [], [], "")
    checked: dict[str, Any] = {}
    out, kept = pipeline._against_data("st_x", NOW, brief, draft, checked)
    # Every claim is offered: the database side decides what it can say anything about
    assert asked == ["The committee voted 7-2", "It is 12 days away", "the plan is popular"]
    assert out.claims[0].via == ("ev_1", answer.id) and out.claims[1].via == ("ev_1",)
    assert kept.answers == (answer,)
    # The reviser reads the answer's rows, as data, and may cite it
    assert [(r.id, r.text) for r in kept.read] == [
        (answer.id, "[database answer]\nvotes.result: passed")
    ]
    again, _ = pipeline._against_data("st_x", NOW, kept, out, checked)
    assert len(asked) == 3 and again.claims[0].via == ("ev_1", answer.id)  # asked once
    # A revision that drops the claim keeps its answer as material, still citable; the story
    # keeps only answers a claim cites
    from newsroom_core.pipeline import _cited

    dropped = Draft("h", "", "b", (DraftClaim("It is 12 days away", ("ev_1",)),))
    _, still = pipeline._against_data("st_x", NOW, kept, dropped, checked)
    assert still.answers == (answer,) and [r.id for r in still.read] == [answer.id]
    assert _cited(still.answers, dropped) == () and _cited(still.answers, out) == (answer,)


def test_a_database_check_keeps_the_judges_span_and_rows_and_the_verify_its_own(home) -> None:  # type: ignore[no-untyped-def]
    """Showing the work (ADR 0071): what each verdict rests on is kept in the newsroom's own
    events for the desk, never in the story."""
    from newsroom_agents.db_check import DbCheck
    from newsroom_agents.verifier import AnswerSpan, ClaimCheck, Verification
    from newsroom_agents.writer import Brief, Draft, DraftClaim
    from newsroom_schema.story import QueryAnswer

    engine, _ = home
    model = ScriptedModel({})
    pipeline = Pipeline.open(load_beat(CITY_HALL), engine, model, model)
    answer = QueryAnswer(id="q_0123456789abcdef", connection="hall", sql="SELECT 1", params=[],
                         rows_hash="h1", structure="f", ran=NOW, reads=[])  # fmt: skip
    pipeline.database = lambda claim, now: DbCheck(
        "supported", "SELECT 1", answer, shown="[database answer]\nresult: passed",
        span="result: passed", rests_on=(1,))  # fmt: skip
    draft = Draft("h", "", "b", (DraftClaim("It passed 7-2", ("ev_1",)),))
    pipeline._against_data("st_x", NOW, Brief("city-hall", "b", "x", [], [], [], ""), draft, {})
    [event] = [e for e in pipeline.events.history("st_x") if e.status == "checked_against_data"]
    assert event.note["span"] == "result: passed" and event.note["rests_on"] == [1]
    assert event.note["rows_hash"] == "h1"
    span = AnswerSpan(answer.id, "contradicts", "result: failed", (2,), "h2")
    checks = (ClaimCheck("It passed 7-2", (answer.id,), "fail", ("q_ contradicts it",),
                         answer_spans=(span,)),
              ClaimCheck("Other", ("ev_1",), "pass", ()))  # fmt: skip
    pipeline._judged_against_data("st_x", NOW, Verification("fixable", checks, (), ()))
    [judged] = [e for e in pipeline.events.history("st_x") if e.status == "judged_against_data"]
    assert judged.note == {"claims": [{"claim": "It passed 7-2", "answer": answer.id,
                                       "label": "contradicts", "span": "result: failed",
                                       "rests_on": [2], "rows_hash": "h2"}]}  # fmt: skip
    pipeline._judged_against_data("st_y", NOW, Verification("pass", checks[1:], (), ()))
    assert pipeline.events.history("st_y") == []  # nothing judged against data: nothing said


def test_a_storys_database_checks_are_capped_counting_only_claims_it_asked(home) -> None:  # type: ignore[no-untyped-def]
    from newsroom_agents.db_check import DbCheck
    from newsroom_agents.writer import Brief, Draft, DraftClaim
    from newsroom_core.pipeline import MAX_DATA_CHECKS

    engine, _ = home
    model = ScriptedModel({})
    pipeline = Pipeline.open(load_beat(CITY_HALL), engine, model, model)
    asked: list[str] = []

    def database(claim: str, now: datetime) -> DbCheck | None:
        asked.append(claim)
        return DbCheck("not_enough_info", None) if claim[0].isdigit() else None

    pipeline.database = database
    opinions = [DraftClaim(f"opinion {i}", ("ev_1",)) for i in range(MAX_DATA_CHECKS)]
    figures = [DraftClaim(f"{i} votes", ("ev_1",)) for i in range(MAX_DATA_CHECKS + 2)]
    draft = Draft("h", "", "b", (*opinions, *figures))
    brief = Brief("city-hall", "brief", "x", [], [], [], "")
    pipeline._against_data("st_x", NOW, brief, draft, {})
    # Claims with nothing to ask don't use up the cap; the ones over it are said, not asked
    assert asked == [c.text for c in [*opinions, *figures[:MAX_DATA_CHECKS]]]
    skipped = [e for e in pipeline.events.history("st_x") if e.status == "not_checked_against_data"]
    assert len(skipped) == 2


def test_a_figure_the_database_contradicts_is_corrected_from_its_rows_then_read_again(  # type: ignore[no-untyped-def]
    home,
) -> None:
    """ADR 0071, end to end: the database contradicts 7-2; the reviser gets the answer's rows
    as data and writes 6-3 citing it; the verifier reads the answer again before it passes."""
    from newsroom_agents.db_check import DbCheck
    from newsroom_agents.verifier import Answer
    from newsroom_schema.story import QueryAnswer

    engine, _ = home
    pack = load_beat(CITY_HALL)
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = (Scout(pack.sources, pack.index, EvidenceStore(engine, beat="city-hall"), x=x)
                   .sweep(datetime(2026, 11, 24, tzinfo=UTC), NOW).candidates)  # fmt: skip
    ref = "q_5e1a0c3b9d2f4e61"
    answer = QueryAnswer(id=ref, connection="hall", sql="SELECT 1", params=[], rows_hash="h",
                         structure="f", ran=NOW, reads=[])  # fmt: skip
    shown = "[database answer]\nvotes.yes: 6; votes.no: 3"

    def database(claim: str, now: datetime) -> DbCheck | None:
        if "7-2" in claim:
            return DbCheck("contradicted", "SELECT 1", answer, shown=shown)
        return DbCheck("supported", "SELECT 1", answer, shown=shown) if "6-3" in claim else None

    reads: list[list[str]] = []

    def answers(given: list[QueryAnswer], now: datetime) -> dict[str, Answer]:
        reads.append([a.id for a in given])
        return {a.id: Answer(a.id, ("votes.yes", "votes.no"), (("6", "3"),), rows_hash="h")
                for a in given}  # fmt: skip

    def judged(task: Any) -> dict[str, Any]:
        claim = next(d.text for d in task.data if d.id == "claim")
        passages = [d for d in task.data if d.id.startswith("p") and "." not in d.id]
        label = "contradicts" if "7-2" in claim else "supports"
        return {"labels": [{"id": d.id, "label": label, "span": d.text} for d in passages]}

    six_three = {"text": "The plan cleared committee 6-3", "via": [ref]}
    fixed = {**STORY, "dek": "The plan cleared committee 6-3.",
             "body": STORY["body"].replace("7-2 on Nov. 17", "6-3"),
             "claims": [STORY["claims"][0], six_three, STORY["claims"][2]]}  # fmt: skip
    model = ScriptedModel({"desk.decide": [PITCH], "writer.write": [STORY],
                           "writer.revise": [fixed], "judge.claim": judged})  # fmt: skip
    pipeline = Pipeline.open(pack, engine, model, model, judge=model)
    pipeline.database, pipeline.answers = database, answers
    result = pipeline.process(candidate, NOW)
    revise = next(t for t in model.tasks if t.name == "writer.revise")
    assert next(d.text for d in revise.data if d.id == ref) == shown  # the rows, as data
    assert reads and ref in reads[-1]  # read again before the verifier passed it
    assert result.story_id is not None
    claims = Queue(engine, home[1] / "stories", home[1] / "site").story(
        result.story_id).frontmatter.claims  # fmt: skip
    corrected = next(c for c in claims if "6-3" in c.text)
    assert corrected.via == [ref] and corrected.verdict == "pass"
    assert not any("7-2" in c.text for c in claims)


def test_a_claim_the_database_contradicted_never_passes_on_other_sources() -> None:
    from newsroom_agents.db_check import DbCheck
    from newsroom_agents.verifier import ClaimCheck, Verification
    from newsroom_core.pipeline import CONTRADICTED, _bound

    claims = (ClaimCheck("The vote passed", ("ev_1", "q_x"), "pass", ()),
              ClaimCheck("Others", ("ev_1",), "pass", ()))  # fmt: skip
    passed = Verification("pass", claims, (), ("v",))
    checked = {"The vote passed": DbCheck("contradicted", "SELECT 1"), "Others": None}
    bound = _bound(passed, checked)
    assert [c.verdict for c in bound.claims] == ["needs_review", "pass"]
    assert CONTRADICTED in bound.human_reasons and not bound.auto_publishable


def test_each_beat_reads_its_own_trust_in_a_shared_source(home) -> None:  # type: ignore[no-untyped-def]
    """Issue #22 (ADR 0073): another beat rating a source differently never changes what this
    beat's pipeline and approval read; this beat's own rating does."""
    from dataclasses import replace

    from newsroom_memory.evidence import EvidenceItem, EvidenceStore

    engine, _ = home
    post = EvidenceItem(url="https://x.com/CityCouncil/status/1", kind="x_post", trust="high",
                        text="The vote moves to March 12.", source="@CityCouncil")  # fmt: skip
    ev = EvidenceStore(engine, beat="city-hall").add(post, fetched_at=NOW)
    EvidenceStore(engine, beat="transit").add(replace(post, trust="low"), fetched_at=NOW)
    model = ScriptedModel({})
    pipeline = Pipeline.open(load_beat(CITY_HALL), engine, model, model)
    assert pipeline.store.get(ev).item.trust == "high"  # type: ignore[union-attr]
    # The adversarial way round: a low-trust beat stored it first; city-hall still reads high
    other = EvidenceStore(engine, beat="transit").add(
        replace(post, url="https://x.com/CityCouncil/status/2", trust="low"), NOW
    )
    EvidenceStore(engine, beat="city-hall").add(
        replace(post, url="https://x.com/CityCouncil/status/2"), NOW)  # fmt: skip
    assert pipeline.store.get(other).item.trust == "high"  # type: ignore[union-attr]


def test_a_claim_that_went_out_can_be_retracted_once(home) -> None:  # type: ignore[no-untyped-def]
    """docs/memory.md, Corrections in memory: a retracted claim is never current again, and
    who retracted it and why stay on the story's record."""
    from newsroom_memory.claims import FactLedger

    engine, _ = home
    story_id, queue = _labelled_story(home, [DATE, RESULT, SAID])
    with pytest.raises(QueueError, match="went out"):  # queued: nothing said yet
        queue.retract(story_id, 0, LATER, by="editor", reason="wrong date")
    queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    fact = queue.retract(story_id, 0, LATER, by="editor", reason="wrong date")
    assert fact.retracted and FactLedger(engine).current(entity=VOTE) == []
    with pytest.raises(QueueError, match="already"):
        queue.retract(story_id, 0, LATER, by="editor", reason="again")
    with pytest.raises(QueueError, match="no claim at position 9"):
        queue.retract(story_id, 9, LATER, by="editor", reason="x")
    [event] = [e for e in EventLog(engine).history(story_id) if e.status == "claim_retracted"]
    assert event.note["position"] == 0 and event.note["by"] == "editor"
    assert event.note["reason"] == "wrong date"
    assert queue.story(story_id).frontmatter.status == "published"  # the copy is unchanged


def test_a_claim_from_before_the_facts_ledger_is_recorded_then_retracted(home) -> None:  # type: ignore[no-untyped-def]
    from newsroom_memory.claims import FactLedger

    engine, _ = home
    story_id, queue = _labelled_story(home, [DATE, RESULT, SAID])
    monkey = pytest.MonkeyPatch()
    monkey.setattr(Queue, "_remember", lambda *a, **k: None)  # went out before the ledger
    queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    monkey.undo()
    assert FactLedger(engine).of_stories([story_id]) == {}
    fact = queue.retract(story_id, 1, LATER, by="editor", reason="miscounted")
    assert fact.retracted and fact.position == 1
    assert set(FactLedger(engine).of_stories([story_id])) == {(story_id, 1)}


def test_a_persons_story_has_no_facts_to_retract(home) -> None:  # type: ignore[no-untyped-def]
    engine, _ = home
    story_id, queue = _labelled_story(home, [DATE, RESULT, SAID])
    row = StoryLedger(engine).get(story_id)
    assert row is not None
    StoryLedger(engine).save(row.frontmatter.model_copy(update={"author": "human"}), row.body)
    queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    with pytest.raises(QueueError, match="written by a person"):
        queue.retract(story_id, 0, LATER, by="editor", reason="x")


def test_each_claims_state_and_its_keys_history(home) -> None:  # type: ignore[no-untyped-def]
    """What the story page shows (ADR 0074): each claim current, superseded (by what) or
    retracted (by whom, why), with the other facts on its key."""
    from dataclasses import replace

    from newsroom_core.fact_history import claim_states
    from newsroom_memory.claims import FactLedger

    engine, _ = home
    story_id, queue = _labelled_story(home, [DATE, RESULT, SAID])
    queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    ledger = FactLedger(engine)
    date = ledger.of_stories([story_id])[(story_id, 0)]
    newer = ledger.record(replace(date, id=None, story_id="st_newer", text="Now March 19",
                                  value="March 19", valid_at=datetime(2026, 11, 30, tzinfo=UTC),
                                  created_at=None), LATER)  # fmt: skip
    queue.retract(story_id, 1, LATER, by="editor", reason="miscounted")
    states = {s.position: s for s in claim_states(engine, story_id)}
    assert states[0].state == "superseded" and states[0].superseded_by is not None
    assert states[0].superseded_by.story_id == "st_newer"
    assert [(h.story_id, h.value, h.state) for h in states[0].history] == [
        ("st_newer", "March 19", "current")]  # fmt: skip
    assert newer.id is not None
    assert states[1].state == "retracted" and states[1].retracted is not None
    assert (states[1].retracted.by, states[1].retracted.reason) == ("editor", "miscounted")
    assert states[2].state == "current" and states[2].history == []
    assert claim_states(engine, "st_unknown") == []


def _set_approved(engine: Any, story_id: str, live: bool) -> None:
    """Approved by hand: with a channel that went out, or none."""
    row = StoryLedger(engine).get(story_id)
    assert row is not None
    data = row.frontmatter.model_dump(mode="json", exclude_none=True) | {"status": "approved"}
    data.pop("channels", None)
    if live:
        data["channels"] = {"site_markdown": {"status": "published"}}
    StoryLedger(engine).save(row.frontmatter.model_validate(data), row.body)


def test_only_an_approved_story_with_a_live_channel_has_claims_to_retract(home) -> None:  # type: ignore[no-untyped-def]
    engine, _ = home
    story_id, queue = _labelled_story(home, [DATE, RESULT, SAID])
    _set_approved(engine, story_id, live=False)
    with pytest.raises(QueueError, match="went out"):
        queue.retract(story_id, 0, LATER, by="editor", reason="x")
    _set_approved(engine, story_id, live=True)
    assert queue.retract(story_id, 0, LATER, by="editor", reason="x").retracted
    [event] = [e for e in EventLog(engine).history(story_id) if e.status == "claim_retracted"]
    assert event.note["text"] == STORY["claims"][0]["text"]


def test_a_superseded_claim_retracted_stays_history(home) -> None:  # type: ignore[no-untyped-def]
    """Through the queue: retract a superseded claim and it stays history, its newer fact
    current; retract the newer one too and nothing on the key is current."""
    from dataclasses import replace

    from newsroom_core.fact_history import claim_states
    from newsroom_memory.claims import FactLedger

    engine, _ = home
    older_id, queue = _labelled_story(home, [DATE, RESULT, SAID])
    queue.approve(older_id, load_beat(CITY_HALL), LATER, by="editor")
    ledger = FactLedger(engine)
    older = ledger.of_stories([older_id])[(older_id, 0)]
    newer = ledger.record(replace(older, id=None, story_id="st_newer", text="Now March 19",
                                  value="March 19", valid_at=datetime(2026, 11, 30, tzinfo=UTC),
                                  created_at=None), LATER)  # fmt: skip
    queue.retract(older_id, 0, LATER, by="editor", reason="it was wrong all along")
    [state] = [s for s in claim_states(engine, older_id) if s.position == 0]
    assert state.state == "retracted" and state.superseded_by is None
    assert [f.id for f in ledger.current(entity=VOTE)] == [newer.id]
    assert newer.id is not None and ledger.retract(newer.id, LATER)  # the newer one, wrong too
    assert ledger.current(entity=VOTE) == []  # the older stays retracted: nothing's current


def test_a_claim_published_over_a_failing_check_is_retracted_without_settling(home) -> None:  # type: ignore[no-untyped-def]
    from newsroom_memory.claims import FactLedger

    engine, _ = home
    story_id, queue = _labelled_story(home, [DATE, RESULT, SAID])
    queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
    story = queue.story(story_id)
    claims = [c.model_copy(update={"verdict": "fail"}) if i == 0 else c
              for i, c in enumerate(story.frontmatter.claims)]  # fmt: skip
    StoryLedger(engine).save(story.frontmatter.model_copy(update={"claims": claims}), story.body)
    ledger = FactLedger(engine)
    keyed = ledger.of_stories([story_id])[(story_id, 0)]  # recorded keyed, when it passed
    assert keyed.entity == VOTE
    assert queue.retract(story_id, 0, LATER, by="editor", reason="x").retracted


@pytest.mark.postgres
def test_retracting_a_claim_on_postgres(tmp_path: Path) -> None:
    """CLAUDE.md: one schema, two backends. Record-then-retract and retract on Postgres."""
    import os

    from newsroom_memory.claims import FactLedger
    from newsroom_memory.db import downgrade

    url = os.environ.get("TEST_DATABASE_URL", "")
    assert url, "TEST_DATABASE_URL must point at a throwaway Postgres + pgvector database"
    engine = create_engine(url)
    downgrade(engine)
    migrate(engine)
    try:
        home = (engine, tmp_path)
        story_id, queue = _labelled_story(home, [DATE, RESULT, SAID])
        monkey = pytest.MonkeyPatch()
        monkey.setattr(Queue, "_remember", lambda *a, **k: None)  # went out before the ledger
        queue.approve(story_id, load_beat(CITY_HALL), LATER, by="editor")
        monkey.undo()
        assert queue.retract(story_id, 0, LATER, by="editor", reason="wrong").retracted
        assert FactLedger(engine).current(entity=VOTE) == []
        with pytest.raises(QueueError, match="already"):
            queue.retract(story_id, 0, LATER, by="editor", reason="again")
    finally:
        downgrade(engine)
        engine.dispose()
