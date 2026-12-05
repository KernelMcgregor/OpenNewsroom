"""`newsroom queue`: list, show, approve, reject, against a newsroom home folder."""

import importlib.util
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from newsroom_agents.models import Models, ScriptedModel
from newsroom_agents.scout import FixtureXSource, Scout
from newsroom_core.beatpack import load_beat
from newsroom_core.beats import BeatLibrary
from newsroom_core.home import open_home
from newsroom_core.pipeline import Pipeline
from newsroom_memory.evidence import EvidenceStore
from newsroom_memory.ledger import StoryLedger
from newsroom_worker.cli import main

REPO = Path(__file__).parents[3]
CITY_HALL = REPO / "beats" / "examples" / "city-hall"
NOW = datetime(2026, 11, 24, 18, 0, tzinfo=UTC)


def _cases() -> Any:
    path = REPO / "packages" / "core" / "tests" / "test_pipeline.py"
    spec = importlib.util.spec_from_file_location("pipeline_cases", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


C = _cases()


def with_city_hall(root: Path) -> Path:
    """A home with the city-hall example added as a beat (beats are added, never found)."""
    home = open_home(root)
    BeatLibrary(home).import_folder(CITY_HALL, NOW)
    home.engine.dispose()
    return root


def queue_one(tmp_path: Path, answers: dict[str, Any]) -> tuple[Path, str]:
    home = open_home(with_city_hall(tmp_path / "home"))
    pack = load_beat(CITY_HALL)
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = (
        Scout(pack.sources, pack.index, EvidenceStore(home.engine, beat="city-hall"), x=x)
        .sweep(datetime(2026, 11, 24, tzinfo=UTC), NOW)
        .candidates
    )
    model = ScriptedModel(answers)
    notes = model if "research.notes" in answers else None
    outline = model if "outline" in answers else None
    result = Pipeline.open(pack, home.engine, model, model, notes=notes,
                           outline=outline).process(candidate, NOW)  # fmt: skip
    home.engine.dispose()
    assert result.story_id
    return home.root, result.story_id


def cli(args: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = main(args)
    out = capsys.readouterr()
    return code, out.out + out.err


def test_list_show_approve(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, story_id = queue_one(tmp_path, {"desk.decide": [C.PITCH], "writer.write": [C.STORY]})
    common = ["--home", str(root), "--beats-dir", str(REPO / "beats")]
    code, out = cli(["queue", "list", *common], capsys)
    assert code == 0 and story_id in out and C.STORY["headline"] in out
    code, out = cli(["queue", "show", story_id, *common], capsys)
    assert code == 0 and "We're not done yet" in out and "planned" in out
    code, out = cli(["queue", "approve", story_id, "--by", "editor", *common], capsys)
    assert code == 0 and "published to site_markdown" in out and "x_thread" in out
    assert (
        root / "site" / "2026/11/24/council-vote-on-transit-budget-moves-to-march-12.md"
    ).exists()
    code, out = cli(["queue", "list", *common], capsys)
    assert "nothing waiting" in out


def test_blocked_story_needs_the_override_flag(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    answers = {"desk.decide": [C.PITCH], "writer.write": [C.FABRICATED],
               "writer.revise": [C.FABRICATED, C.FABRICATED]}  # fmt: skip
    root, story_id = queue_one(tmp_path, answers)
    common = ["--home", str(root), "--beats-dir", str(REPO / "beats")]
    code, out = cli(["queue", "list", *common], capsys)
    assert "BLOCKED" in out
    code, out = cli(["queue", "approve", story_id, *common], capsys)
    assert code == 1 and "We will win this vote" in out and "--despite-problems" in out
    code, _ = cli(["queue", "approve", story_id, "--despite-problems", *common], capsys)
    assert code == 0


def test_reject(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, story_id = queue_one(tmp_path, {"desk.decide": [C.PITCH], "writer.write": [C.STORY]})
    common = ["--home", str(root), "--beats-dir", str(REPO / "beats")]
    code, out = cli(["queue", "reject", story_id, "--reason", "duplicate", *common], capsys)
    assert code == 0 and "rejected" in out
    row = StoryLedger(open_home(root).engine).get(story_id)
    assert row is not None and row.frontmatter.status == "rejected"
    code, out = cli(["queue", "approve", story_id, *common], capsys)
    assert code == 1 and "rejected" in out


def test_unknown_story(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = cli(["queue", "show", "st_nope", "--home", str(tmp_path / "h")], capsys)
    assert code == 1 and "st_nope" in out


def test_a_failed_publish_exits_non_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from newsroom_publishers.site_markdown import PublishError, SiteMarkdown

    root, story_id = queue_one(tmp_path, {"desk.decide": [C.PITCH], "writer.write": [C.STORY]})

    def down(self: SiteMarkdown, page: Any) -> Any:
        raise PublishError("site folder unavailable")

    monkeypatch.setattr(SiteMarkdown, "publish", down)
    code, out = cli(
        ["queue", "approve", story_id, "--home", str(root), "--beats-dir", str(REPO / "beats")],
        capsys,
    )
    assert code == 1 and "FAILED" in out


def test_list_shows_why_a_person_must_decide(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, _ = queue_one(tmp_path, {"desk.decide": [C.PITCH], "writer.write": [C.STORY]})
    code, out = cli(["queue", "list", "--home", str(root)], capsys)
    assert code == 0 and "verifier v1" in out


def test_run_refuses_non_positive_hours(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = cli(
        ["run", "city-hall", "--once", "--hours", "0", "--beats-dir", str(REPO / "beats")], capsys
    )
    assert code == 2 and "--hours" in out


def test_run_without_once_starts_the_scheduler(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from newsroom_core.scheduler import Scheduler

    started: list[str] = []

    def fake_run(self: Scheduler, until: datetime | None = None) -> None:
        started.append(self.pack.beat.beat)
        raise KeyboardInterrupt

    monkeypatch.setattr(Scheduler, "run", fake_run)
    monkeypatch.setattr("newsroom_worker.cli.open_models", lambda: _scripted())
    code, out = cli(
        [
            "run",
            "city-hall",
            "--home",
            str(with_city_hall(tmp_path / "h")),
            "--beats-dir",
            str(REPO / "beats"),
        ],
        capsys,
    )
    assert code == 0 and started == ["city-hall"] and "stopped" in out


def test_run_once_refuses_while_the_beat_is_being_swept(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from newsroom_core.scheduler import beat_lock

    monkeypatch.setattr("newsroom_worker.cli.open_models", lambda: _scripted())
    home = open_home(with_city_hall(tmp_path / "h"))
    with beat_lock(home, "city-hall"):
        code, out = cli(["run", "city-hall", "--once", "--offline", "--home", str(tmp_path / "h"),
                         "--beats-dir", str(REPO / "beats")], capsys)  # fmt: skip
    assert code == 1 and "already being swept" in out


def _scripted() -> Any:
    from newsroom_agents.models import Models

    model = ScriptedModel({})
    return Models(model, model)


def test_hours_needs_once(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = cli(
        ["run", "city-hall", "--hours", "3", "--beats-dir", str(REPO / "beats")], capsys
    )
    assert code == 2 and "--once" in out


def test_x_thread_needs_all_four_keys(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from newsroom_core.home import open_home
    from newsroom_core.queue import open_queue

    home = open_home(tmp_path / "home")
    names = ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_SECRET")
    for name in names:
        monkeypatch.setenv(name, "v")
    assert "x_thread" in open_queue(home)._publishers
    monkeypatch.setenv("X_ACCESS_SECRET", " ")
    assert "x_thread" not in open_queue(home)._publishers


def test_assign_research_show_and_pick(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from newsroom_agents.models import Models, ModelTask

    def pitch(task: ModelTask) -> dict[str, Any]:
        ids = [d.id for d in task.data]
        return {"findings": [{"text": "The council moved the vote.", "evidence_ids": ids[:1]}],
                "angles": [{"angle": "The council vote moves to March 12.",
                            "story_type": "breaking", "evidence_ids": ids[:2]}],
                "sourcing": "strong", "sourcing_reason": "Official accounts."}  # fmt: skip

    model = ScriptedModel({"pitch.assignment": pitch, "writer.write": [C.STORY]})
    monkeypatch.setattr("newsroom_worker.cli.open_models", lambda: Models(model, model))
    home = str(with_city_hall(tmp_path / "h"))
    common = ["--home", home, "--beats-dir", str(REPO / "beats")]
    code, out = cli(["assign", "new", "city-hall", "transit budget vote", "--offline", *common],
                    capsys)  # fmt: skip
    assert code == 0 and "1. The council vote moves to March 12." in out and "strong" in out
    assignment_id = out.split()[0].rstrip(":")
    assert assignment_id.startswith("as_")
    code, out = cli(["assign", "list", "--home", home], capsys)
    assert assignment_id in out and "pitched" in out
    code, out = cli(["assign", "pick", assignment_id, "1", *common], capsys)
    assert code == 0 and "queued" in out


def test_assign_show_lists_what_we_already_have(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """ADR 0077 (#288): what the pitch had from memory, and which angles use it as background."""
    from newsroom_core.home import open_home
    from newsroom_memory.assignments import AssignmentStore

    home = tmp_path / "h"
    pitch = {"findings": [{"text": "Last year's vote passed 5-4.", "evidence_ids": ["ev_old"]}],
             "angles": [{"angle": "The vote moves to March 12.", "story_type": "breaking",
                         "evidence_ids": ["ev_new", "ev_old"]}],
             "sourcing": "strong", "sourcing_reason": "An official account.",
             "evidence_ids": ["ev_new"], "remembered": ["ev_old"], "problems": [],
             "answers": [{"id": "q_1", "connection": "hall", "sql": "SELECT 7"}]}  # fmt: skip
    when = datetime(2026, 11, 24, tzinfo=UTC)
    AssignmentStore(open_home(home).engine).add("as_1", "city-hall", "the vote", when, pitch)
    code, out = cli(["assign", "show", "as_1", "--home", str(home)], capsys)
    assert code == 0 and "what we already have, from memory: ev_old" in out
    assert "from the beat's data: q_1 (hall): SELECT 7" in out
    assert "1. The vote moves to March 12. [breaking] (with 1 from memory, as background)" in out


def test_assign_errors_exit_cleanly(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("newsroom_worker.cli.open_models", lambda: _scripted())
    common = ["--home", str(tmp_path / "h"), "--beats-dir", str(REPO / "beats")]
    code, out = cli(["assign", "pick", "as_nope", "1", *common], capsys)
    assert code == 1 and "no assignment" in out


def test_show_prints_the_research_a_story_was_written_from(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    answers = {"desk.decide": [C.PITCH], "writer.write": [C.STORY], "research.notes": [C.NOTES],
               "outline": [C.OUTLINE]}  # fmt: skip
    root, story_id = queue_one(tmp_path, answers)
    common = ["--home", str(root), "--beats-dir", str(REPO / "beats")]
    code, out = cli(["queue", "show", story_id, *common], capsys)
    assert code == 0
    assert "research:" in out and C.NOTES["summary"] in out
    assert 'quote (checked): "We\'re not done yet."' in out
    assert "dropped, not in its source: We will win." in out
    assert "outline:" in out and f"lede: {C.OUTLINE['lede']}" in out
    assert out.index("outline:") < out.index("history:")


def test_show_prints_what_the_story_asked_of_its_databases(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Showing the work (ADR 0071): each check and need, its tries, its SQL and its rows."""
    from newsroom_memory.events import EventLog
    from newsroom_memory.queries import QueryLog, QueryRun

    root, story_id = queue_one(tmp_path, {"desk.decide": [C.PITCH], "writer.write": [C.STORY]})
    engine, at = open_home(root).engine, datetime(2026, 12, 3, tzinfo=UTC)
    ref, sql = "q_5e1a0c3b9d2f4e61", "SELECT v.result FROM votes v"
    QueryLog(engine).add(QueryRun(ref, "city-hall", "hall", sql, (), at, "h", "f", ("result",),
                                  (("passed",),), False, ("votes.result",)))  # fmt: skip
    events = EventLog(engine)
    events.record(story_id, "checked_against_data", at, claim="The budget passed",
                  label="supported", sql="SELECT v.result FROM votes v",
                  tries=["no such column: outcome"], answer=ref, span="result: passed",
                  rests_on=[1], rows_hash="h")  # fmt: skip
    events.record(story_id, "research_gaps", at, asked=["Pay?"], found=[], open=["Pay?"])
    events.record(story_id, "judged_against_data", at, claims=[
        {"claim": "The budget passed", "answer": ref, "label": "supports",
         "span": "result: passed", "rests_on": [1], "rows_hash": "h"}])  # fmt: skip
    common = ["--home", str(root), "--beats-dir", str(REPO / "beats")]
    code, out = cli(["queue", "show", story_id, *common], capsys)
    assert code == 0 and out.index("database:") < out.index("history:")
    assert "checked: The budget passed\n    supported" in out
    assert "failed try: no such column: outcome" in out
    assert f"{ref} on hall: SELECT v.result FROM votes v" in out and "result: passed" in out
    assert "asked: Pay?\n    open: nothing answered it" in out
    # What each verdict rests on: the judge's span, and the row it covers marked
    assert 'rests on: "result: passed"' in out and "    > result: passed" in out
    assert "verified: The budget passed\n    supported" in out
    assert "rows it read" in out
    # A connection that's gone has no meanings to show
    assert "column meanings" not in out


def test_show_survives_an_odd_research_row_and_strips_control_characters(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from newsroom_memory.research import ResearchStore

    root, story_id = queue_one(tmp_path, {"desk.decide": [C.PITCH], "writer.write": [C.STORY]})
    common = ["--home", str(root), "--beats-dir", str(REPO / "beats")]
    home = open_home(root)
    store = ResearchStore(home.engine)
    store.save(story_id, NOW, notes={"sources": [], "summary": "Moved.\x1b[2J now"})
    code, out = cli(["queue", "show", story_id, *common], capsys)
    assert code == 0 and "summary: Moved. [2J now" in out and "\x1b" not in out
    store.save(story_id, NOW, notes={"sources": [{"takeaways": []}], "summary": "x"})
    code, out = cli(["queue", "show", story_id, *common], capsys)
    assert code == 0 and "research: unreadable" in out and "history:" in out
    home.engine.dispose()


def _waiting(tmp_path: Path) -> tuple[Path, str]:
    """A home with the city-hall beat and one story waiting as ready to write (ADR 0044)."""
    from dataclasses import replace

    from newsroom_schema.beat import Writing

    home = open_home(with_city_hall(tmp_path / "home"))
    base = load_beat(CITY_HALL)
    pack = replace(base, beat=base.beat.model_copy(update={"writing": Writing(auto_write=False)}))
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = (
        Scout(pack.sources, pack.index, EvidenceStore(home.engine, beat="city-hall"), x=x)
        .sweep(datetime(2026, 11, 24, tzinfo=UTC), NOW)
        .candidates
    )
    research = ScriptedModel({"desk.decide": [C.PITCH], "research.notes": [C.NOTES],
                              "outline": [C.OUTLINE]})  # fmt: skip
    result = Pipeline.open(pack, home.engine, research, research, notes=research,
                           outline=research).process(candidate, NOW)  # fmt: skip
    home.engine.dispose()
    assert result.action == "ready" and result.story_id
    return home.root, result.story_id


def test_a_waiting_story_is_listed_and_written_from_the_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Auto-write off (ADR 0044): `queue list` shows it, `queue write` writes it, with an
    edited outline if one is given."""
    import json

    from newsroom_agents.models import Models

    root, story_id = _waiting(tmp_path)
    common = ["--home", str(root), "--beats-dir", str(REPO / "beats")]
    code, out = cli(["queue", "list", *common], capsys)
    assert code == 0 and "READY TO WRITE" in out and f"queue write {story_id}" in out
    assert "research over a day old" in out  # NOW is long past
    edited = tmp_path / "outline.json"
    edited.write_text(json.dumps({"lede": "Moved to March 12.",
                                  "points": [{"text": "Date.", "via": [C.COUNCIL]}]}))  # fmt: skip
    writer = ScriptedModel({"writer.write": [C.STORY]})
    monkeypatch.setattr("newsroom_worker.cli.open_models", lambda: Models(writer, writer))
    code, out = cli(["queue", "write", story_id, "--outline", str(edited), *common], capsys)
    assert code == 0 and f"queued {story_id}" in out
    write = next(t for t in writer.tasks if t.name == "writer.write")
    assert "Moved to March 12." in next(b for b in write.data if b.id == "outline").text
    code, out = cli(["queue", "write", story_id, *common], capsys)
    assert code == 1 and "not ready to write" in out


def test_your_own_story_is_saved_with_quote_warnings_and_published_on_approval(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """I'll write it (ADR 0046) from the CLI: `queue draft`, then `queue approve`."""
    from newsroom_agents.models import Models

    root, story_id = _waiting(tmp_path)
    body = tmp_path / "story.md"
    body.write_text('The vote moves to March 12.\n\n"We will win this," the mayor said.\n')
    model = ScriptedModel({"extract.claims": [C.LISTED]})
    monkeypatch.setattr("newsroom_worker.cli.open_models", lambda: Models(model, model))
    common = ["--home", str(root), "--beats-dir", str(REPO / "beats")]
    code, out = cli(["queue", "draft", story_id, "--headline", "Vote moves to March 12",
                     "--body-file", str(body), "--by", "ed", *common], capsys)  # fmt: skip
    assert code == 0 and "not fact-checked" in out and "quote warning" in out
    assert "We will win this" in out
    code, out = cli(["queue", "approve", story_id, "--by", "ed", *common], capsys)
    assert code == 0 and "published to site_markdown" in out


def test_voices_list(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = cli(["voices", "list"], capsys)
    assert code == 0 and "columnist: Columnist (first person, labelled Opinion)" in out
    assert "wire: Wire (third person, no label)" in out


def test_show_prints_the_perspective_questions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from datetime import UTC, datetime

    from newsroom_core.home import open_home
    from newsroom_memory.research import ResearchStore

    answers = {"desk.decide": [C.PITCH], "writer.write": [C.STORY], "research.notes": [C.NOTES],
               "outline": [C.OUTLINE]}  # fmt: skip
    root, story_id = queue_one(tmp_path, answers)
    store = ResearchStore(open_home(root).engine)
    kept = store.get(story_id)
    assert kept is not None and kept.notes is not None
    asked = [{"question": "When is the vote?", "answered": True},
             {"question": "Why was it moved?", "answered": False}]  # fmt: skip
    store.save(story_id, datetime.now(UTC), notes={**kept.notes, "questions": asked},
               outline=kept.outline)  # fmt: skip
    code, out = cli(["queue", "show", story_id, "--home", str(root), "--beats-dir",
                     str(REPO / "beats")], capsys)  # fmt: skip
    assert code == 0
    assert "question (answered by the sources): When is the vote?" in out
    assert "question (open): Why was it moved?" in out


def test_show_prints_the_meanings_of_what_an_answer_read() -> None:
    """The column meanings a verdict relied on, as the dictionary holds them now."""
    from newsroom_core.work import Meaning, Shown, Step
    from newsroom_worker.cli import _render_data

    at = datetime(2026, 12, 3, tzinfo=UTC)
    shown = Shown("q_5e1a0c3b9d2f4e61", "hall", "SELECT v.result FROM votes v", at, at, 1,
                  ("votes.result",), (("passed",),), 0, False, "", meanings=(
                      Meaning("votes.result", "how the vote came out", "confirmed"),
                      Meaning("votes.held_on", "", "none")))  # fmt: skip
    out = _render_data([Step("checked", "It passed", "supported", at, answer=shown)])
    assert "column meanings, as they stand now:" in out
    assert "votes.result: how the vote came out (confirmed)" in out
    assert "votes.held_on: no meaning yet" in out


def test_retract_a_claim_and_see_it_as_history(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`queue retract <story> <claim>` (ADR 0074): counted from 1, as `queue show` lists them."""
    root, story_id = queue_one(tmp_path, {"desk.decide": [C.PITCH], "writer.write": [C.STORY]})
    common = ["--home", str(root), "--beats-dir", str(REPO / "beats")]
    code, out = cli(["queue", "retract", story_id, "1", "--reason", "wrong", *common], capsys)
    assert code == 1 and "went out" in out  # queued: nothing said yet
    cli(["queue", "approve", story_id, "--by", "editor", *common], capsys)
    code, out = cli(["queue", "show", story_id, *common], capsys)
    assert code == 0 and "facts:" in out and "claim 2: current" in out
    code, out = cli(["queue", "retract", story_id, "2", "--reason", "miscounted", "--by", "ed",
                     *common], capsys)  # fmt: skip
    assert code == 0 and "claim 2 retracted" in out
    code, out = cli(["queue", "show", story_id, *common], capsys)
    assert "claim 2: retracted by ed (miscounted)" in out
    code, out = cli(["queue", "retract", story_id, "2", "--reason", "x", *common], capsys)
    assert code == 1 and "already retracted" in out
    code, out = cli(["queue", "retract", story_id, "0", "--reason", "x", *common], capsys)
    assert code == 1 and "no claim 0" in out


def test_a_claim_that_failed_to_record_shows_and_is_recorded_again(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """#263: `queue show` lists a claim the ledger couldn't keep, and `queue remember` records
    it again."""
    from newsroom_memory.claims import FactLedger

    root, story_id = queue_one(tmp_path, {"desk.decide": [C.PITCH], "writer.write": [C.STORY]})
    common = ["--home", str(root), "--beats-dir", str(REPO / "beats")]
    code, out = cli(["queue", "remember", story_id, *common], capsys)
    assert code == 1 and "went out" in out  # queued: nothing to record yet
    real = FactLedger.record

    def second_fails(self: Any, fact: Any, now: Any) -> Any:
        if fact.position == 1:
            raise RuntimeError("database went away")
        return real(self, fact, now)

    monkeypatch.setattr(FactLedger, "record", second_fails)
    cli(["queue", "approve", story_id, "--by", "editor", *common], capsys)
    code, out = cli(["queue", "show", story_id, *common], capsys)
    assert "claim 2: not recorded (RuntimeError)" in out
    assert f"newsroom queue remember {story_id}" in out
    code, out = cli(["queue", "remember", story_id, *common], capsys)
    assert code == 1 and "claim 2 still couldn't be recorded" in out  # still failing
    monkeypatch.setattr(FactLedger, "record", real)
    code, out = cli(["queue", "remember", story_id, *common], capsys)
    assert code == 0 and "every claim is in the facts ledger" in out
    code, out = cli(["queue", "show", story_id, *common], capsys)
    assert "not recorded" not in out and "claim 2: current" in out


def test_a_retraction_whose_log_was_lost_still_says_retracted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """PR review: a retracted fact with no log entry prints as retracted, saying so."""
    from newsroom_memory.claims import FactLedger

    root, story_id = queue_one(tmp_path, {"desk.decide": [C.PITCH], "writer.write": [C.STORY]})
    common = ["--home", str(root), "--beats-dir", str(REPO / "beats")]
    cli(["queue", "approve", story_id, "--by", "editor", *common], capsys)
    engine = open_home(root).engine
    fact = FactLedger(engine).of_stories([story_id])[(story_id, 0)]
    assert fact.id is not None and FactLedger(engine).retract(fact.id, NOW)  # no log entry
    engine.dispose()
    code, out = cli(["queue", "show", story_id, *common], capsys)
    assert code == 0 and "claim 1: retracted (who and why weren't recorded)" in out


def test_memory_reindex_builds_the_index_again(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`newsroom memory reindex` (ADR 0075): everything stored, indexed again."""
    from sqlalchemy import delete

    from newsroom_memory.items import MemoryIndex
    from newsroom_memory.tables import memory_item_entities, memory_items

    root, story_id = queue_one(tmp_path, {"desk.decide": [C.PITCH], "writer.write": [C.STORY]})
    engine = open_home(root).engine
    assert MemoryIndex(engine).find("story", story_id) is not None  # indexed as it was saved
    with engine.begin() as conn:
        conn.execute(delete(memory_item_entities))
        conn.execute(delete(memory_items))
    engine.dispose()
    code, out = cli(["memory", "reindex", "--home", str(root)], capsys)
    assert code == 0 and "1 story" in out and "evidence" in out
    engine = open_home(root).engine
    assert MemoryIndex(engine).find("story", story_id) is not None
    engine.dispose()


def test_memory_search_prints_each_passage_with_its_labels(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`newsroom memory search` (ADR 0075): the beat's aliases resolve names; its trust decides
    what only informs; no beat, everything only informs."""
    root, story_id = queue_one(tmp_path, {"desk.decide": [C.PITCH], "writer.write": [C.STORY]})
    common = ["--home", str(root), "--beats-dir", str(REPO / "beats")]
    os.environ.pop("NEWSROOM_EMBEDDING_MODEL", None)  # never a real model here
    code, out = cli(["memory", "search", "transit budget", "--beat", "city-hall", *common], capsys)
    assert code == 0 and story_id in out and "story" in out and "city-hall" in out
    assert C.STORY["headline"] in out
    code, out = cli(["memory", "search", "the mayor", "--beat", "city-hall", *common], capsys)
    assert code == 0 and "person/maria-alvarez" in out  # "the mayor" is her, by alias
    code, out = cli(["memory", "search", "transit budget", *common], capsys)
    assert code == 0 and "only informs" in out  # no asking beat: nothing counts
    code, out = cli(["memory", "search", "nothing like this anywhere", *common], capsys)
    assert code == 0 and "nothing in memory" in out
    code, out = cli(["memory", "search", "x", "--beat", "no-such-beat", *common], capsys)
    assert code == 3


def test_memory_search_limits_entities_and_plain_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from newsroom_memory.items import MemoryIndex, MemoryItem

    root, _ = queue_one(tmp_path, {"desk.decide": [C.PITCH], "writer.write": [C.STORY]})
    common = ["--home", str(root), "--beats-dir", str(REPO / "beats")]
    for limit in ("0", "101"):
        code, _out = cli(["memory", "search", "x", "--limit", limit, *common], capsys)
        assert code == 2
    code, out = cli(["memory", "search", "", *common], capsys)
    assert code == 0 and "nothing in memory" in out
    code, out = cli(["memory", "search", "", "--entity", "person/maria-alvarez", "--beat",
                     "city-hall", *common], capsys)  # fmt: skip
    assert code == 0 and "person/maria-alvarez" in out
    folder = str(REPO / "beats" / "examples" / "city-hall")
    code, _out = cli(["memory", "search", "x", "--beat", folder, *common], capsys)
    assert code == 3  # the newsroom's beat by name, never a folder
    engine = open_home(root).engine
    MemoryIndex(engine).put(MemoryItem(kind="evidence", ref="ev_esc", beat="city-hall",
                                       title="\x1b[31mred", text="sneaky \x1b[2J text"),
                            NOW)  # fmt: skip
    engine.dispose()
    code, out = cli(["memory", "search", "sneaky", "--beat", "city-hall", *common], capsys)
    assert code == 0 and "\x1b" not in out and "sneaky" in out


def test_memory_leads_lists_what_changed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`newsroom memory leads` (ADR 0079)."""
    from newsroom_memory.leads import Leads

    root = with_city_hall(tmp_path / "h")
    code, out = cli(["memory", "leads", "--home", str(root)], capsys)
    assert code == 0 and "no open leads" in out
    home = open_home(root)
    Leads(home.engine).keep("city-hall", "change", "event/transit-budget-vote", "fact:1",
                            "The vote is set for March 12", "ev_1",
                            "The vote moves to March 19.\x1b[31m",
                            datetime(2026, 12, 5, tzinfo=UTC), story_id="st_1")  # fmt: skip
    home.engine.dispose()
    code, out = cli(["memory", "leads", "--beat", "city-hall", "--home", str(root)], capsys)
    assert (
        code == 0 and "1. city-hall · change · event/transit-budget-vote · 2026-12-05 · st_1" in out
    )
    assert (
        "we said: The vote is set for March 12" in out and "now: The vote moves to March 19." in out
    )
    assert "\x1b" not in out
    code, _ = cli(["memory", "leads", "--beat", "nosuch", "--home", str(root)], capsys)
    assert code == 3
    code, _ = cli(["memory", "leads", "--dismiss", "1", "--beat", "city-hall", "--home",
                   str(root)], capsys)  # fmt: skip
    assert code == 2  # a lead's number alone
    code, out = cli(["memory", "leads", "--dismiss", "1", "--home", str(root)], capsys)
    assert code == 0 and "lead 1: dismissed" in out
    code, out = cli(["memory", "leads", "--done", "1", "--home", str(root)], capsys)
    assert code == 1 and "no lead 1 waits" in out


def test_memory_questions_lists_what_research_left_open(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`newsroom memory questions` (ADR 0079)."""
    from newsroom_memory.questions import OpenQuestions

    root = with_city_hall(tmp_path / "h")
    code, out = cli(["memory", "questions", "--home", str(root)], capsys)
    assert code == 0 and "no open questions" in out
    home = open_home(root)
    OpenQuestions(home.engine).keep("city-hall", ["event/transit-budget-vote"],
                                    "Why was the vote\nmoved?\x1b[31m", "st_1", "gap",
                                    datetime(2026, 12, 5, tzinfo=UTC))  # fmt: skip
    home.engine.dispose()
    code, out = cli(["memory", "questions", "--beat", "city-hall", "--home", str(root)], capsys)
    assert code == 0 and "event/transit-budget-vote · 2026-12-05 · gap · st_1" in out
    assert "  Why was the vote moved?" in out and "\x1b" not in out  # one plain line
    code, _ = cli(["memory", "questions", "--beat", "nosuch", "--home", str(root)], capsys)
    assert code == 3
    code, out = cli(["memory", "questions", "--entity", "org/city-council", "--home",
                     str(root)], capsys)  # fmt: skip
    assert "no open questions" in out


def test_memory_trim_says_what_it_trims_and_is_off_by_default(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`newsroom memory trim` (ADR 0078): off unless the retention is set; --dry-run trims
    nothing."""
    from newsroom_memory.evidence import EvidenceItem, EvidenceStore

    root = tmp_path / "h"
    home = open_home(root)
    old = datetime(2025, 1, 1, tzinfo=UTC)
    post = EvidenceItem("https://x.com/a/status/1", "x_post", "medium", "an old post")
    EvidenceStore(home.engine, beat="city-hall").add(post, old)
    home.engine.dispose()
    monkeypatch.delenv("NEWSROOM_UNCITED_X_MONTHS", raising=False)
    code, _ = cli(["memory", "trim", "--home", str(root)], capsys)
    assert code == 1  # off: says how to turn it on
    monkeypatch.setenv("NEWSROOM_UNCITED_X_MONTHS", "6")
    code, out = cli(["memory", "trim", "--dry-run", "--home", str(root)], capsys)
    assert code == 0 and "would trim at most 1 uncited X post older than 6 months" in out
    code, out = cli(["memory", "trim", "--home", str(root)], capsys)
    assert code == 0 and "trimmed 1 uncited X post" in out
    code, out = cli(["memory", "trim", "--home", str(root)], capsys)
    assert "trimmed 0 uncited X posts" in out


def test_memory_import_brings_past_coverage_in(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`newsroom memory import` (ADR 0078): a folder in, labelled imported, found by search."""
    home = str(with_city_hall(tmp_path / "h"))
    common = ["--home", home, "--beats-dir", str(REPO / "beats")]
    folder = tmp_path / "archive"
    folder.mkdir()
    (folder / "vote.md").write_text("---\ntitle: The transit budget vote\ndate: 2024-03-05\n"
                                    "---\nThe full council voted 5-4.\n", "utf-8")  # fmt: skip
    code, out = cli(["memory", "import", "city-hall", "--from", str(folder), *common], capsys)
    assert code == 0 and "imported 1 item of past coverage into city-hall" in out
    os.environ.pop("NEWSROOM_EMBEDDING_MODEL", None)
    code, out = cli(["memory", "search", "transit budget vote", "--beat", "city-hall", *common],
                    capsys)  # fmt: skip
    assert code == 0 and "imported" in out and "The transit budget vote" in out
    code, _ = cli(["memory", "import", "city-hall", "--from", str(tmp_path / "nope"), *common],
                  capsys)  # fmt: skip
    assert code == 1
    code, _ = cli(["memory", "import", "no-such-beat", "--from", str(folder), *common], capsys)
    assert code == 3


def test_memory_embed_runs_now_or_says_it_is_off(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`newsroom memory embed` (ADR 0076)."""
    root, _ = queue_one(tmp_path, {"desk.decide": [C.PITCH], "writer.write": [C.STORY]})
    monkeypatch.delenv("NEWSROOM_EMBEDDING_MODEL", raising=False)
    code, out = cli(["memory", "embed", "--home", str(root)], capsys)
    assert code == 1 and "meaning search is off" in out
    code, _out = cli(["memory", "embed", "--limit", "0", "--home", str(root)], capsys)
    assert code == 2
    # Saved with `newsroom settings set`, never in the environment: the setting is what counts
    code, _out = cli(["settings", "set", "NEWSROOM_EMBEDDING_MODEL", "fake/16", "--home",
                      str(root)], capsys)  # fmt: skip
    assert code == 0
    monkeypatch.delenv("NEWSROOM_EMBEDDING_MODEL", raising=False)
    code, out = cli(["memory", "embed", "--home", str(root)], capsys)
    assert code == 0 and "embedded" in out and "fake/16" in out
    code, out = cli(["memory", "embed", "--home", str(root)], capsys)
    assert code == 0 and "nothing waits" in out


def test_an_offline_run_never_embeds(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """PR review: --offline is the demo and test path: nothing goes to an embedding provider."""
    from newsroom_memory.vectors import VectorStore

    monkeypatch.setenv("NEWSROOM_EMBEDDING_MODEL", "fake/16")
    root = with_city_hall(tmp_path / "home")
    import newsroom_worker.cli as cli_module

    model = ScriptedModel({"desk.decide": [C.PITCH], "writer.write": [C.STORY]})
    monkeypatch.setattr(cli_module, "open_models", lambda: Models(model, model))
    code, _out = cli(["run", "city-hall", "--once", "--offline", "--home", str(root),
                      "--beats-dir", str(REPO / "beats")], capsys)  # fmt: skip
    assert code == 0
    engine = open_home(root).engine
    assert VectorStore(engine).models() == {}
    engine.dispose()


def test_memory_search_with_an_embedding_model_finds_by_meaning_too(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR 0076: the CLI embeds with the model set, and its search finds by meaning too."""
    from newsroom_agents.embeddings import FakeEmbedder
    from newsroom_memory.recall import Recall

    root, story_id = queue_one(tmp_path, {"desk.decide": [C.PITCH], "writer.write": [C.STORY]})
    monkeypatch.setenv("NEWSROOM_EMBEDDING_MODEL", "fake/16")
    assert cli(["memory", "embed", "--home", str(root)], capsys)[0] == 0
    near = C.STORY["body"]  # the story's own words: as near in meaning as it gets
    engine = open_home(root).engine
    found = Recall(engine, embedder=FakeEmbedder(16)).search(near, NOW, beat=None)
    engine.dispose()
    assert any(p.ref == story_id and "meaning" in p.found_by for p in found)
    code, out = cli(["memory", "search", near[:400], "--home", str(root)], capsys)
    assert code == 0 and story_id in out
