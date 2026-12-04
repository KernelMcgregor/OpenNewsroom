"""run_once: one sweep of a beat, end to end, with the day's story cap."""

import importlib.util
import shutil
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from newsroom_agents.models import ModelError, Models, ModelTask, ScriptedModel
from newsroom_agents.scout import XPost
from newsroom_core.beatpack import load_beat
from newsroom_core.home import open_home
from newsroom_core.run import run_once
from newsroom_core.storyfile import load_story
from newsroom_memory.ledger import StoryLedger

CITY_HALL = Path(__file__).parents[3] / "beats" / "examples" / "city-hall"
NOW = datetime(2026, 11, 24, 18, 0, tzinfo=UTC)


def _cases() -> Any:
    spec = importlib.util.spec_from_file_location(
        "pipeline_cases", Path(__file__).with_name("test_pipeline.py")
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


C = _cases()


def models(answers: dict[str, Any]) -> Models:
    model = ScriptedModel(answers)
    return Models(model, model)


def test_one_sweep_queues_a_verified_story(tmp_path: Path) -> None:
    home = open_home(tmp_path / "home")
    report = run_once(
        load_beat(CITY_HALL),
        home,
        models({"desk.decide": [C.PITCH], "writer.write": [C.STORY]}),
        NOW,
        offline=True,
    )
    assert (report.candidates, report.queued, report.blocked, report.skipped) == (1, 1, 0, 0)
    [story] = StoryLedger(home.engine).recent()
    review = story.frontmatter.review
    assert review is not None and review.outcome == "pass"
    assert not home.stories.exists() or not any(home.stories.rglob("*.md"))  # no file until live


def test_a_second_sweep_can_only_build_on_what_is_not_covered(tmp_path: Path) -> None:
    home = open_home(tmp_path / "home")
    run_once(
        load_beat(CITY_HALL),
        home,
        models({"desk.decide": [C.PITCH], "writer.write": [C.STORY]}),
        NOW,
        offline=True,
    )
    seen: list[Any] = []

    def desk(task: Any) -> dict[str, Any]:
        seen.append(task.schema["properties"]["evidence_ids"]["items"]["enum"])
        return {"action": "skip", "reason": "Already covered.", "story_type": None, "angle": None,
                "follows": None, "evidence_ids": seen[-1][:1]}  # fmt: skip

    post = XPost("1861999999999999999", "@CityCouncil", "The transit budget vote is still on for "
                 "March 12, the council says.", NOW)  # fmt: skip
    later = NOW + timedelta(minutes=15)
    again = run_once(load_beat(CITY_HALL), home, models({"desk.decide": desk}), later,
                     offline=True, x=LiveX([post]))  # fmt: skip
    assert again.skipped == 1 and again.queued == 0
    # The new post, plus the earlier news item the first story didn't cite, back as context so
    # the desk can see the two together. The posts the story cites still aren't choosable.
    [choosable] = seen
    assert len(choosable) == 2 and C.NEWS in choosable


def test_the_daily_cap_stops_new_stories(tmp_path: Path) -> None:
    pack = load_beat(CITY_HALL)
    capped = replace(pack, beat=pack.beat.model_copy(update={"max_stories_per_day": 1}))
    home = open_home(tmp_path / "home")
    run_once(
        capped,
        home,
        models({"desk.decide": [C.PITCH], "writer.write": [C.STORY]}),
        NOW,
        offline=True,
    )
    report = run_once(capped, home, models({}), NOW, offline=True)
    assert report.capped and report.queued == 0


def test_a_failing_candidate_is_reported_and_the_run_finishes(tmp_path: Path) -> None:
    home = open_home(tmp_path / "home")
    report = run_once(
        load_beat(CITY_HALL), home, models({"desk.decide": [C.PITCH]}), NOW, offline=True
    )
    assert report.errors and "writer.write" in report.errors[0]


class TwoStories:
    """Two posts that name no entity in common: two separate candidates."""

    def posts(self, handles: list[str], since: datetime) -> list[XPost]:
        return [
            XPost(
                "1",
                "@CityHallNews",
                "The transit plan vote is set.",
                datetime(2026, 11, 24, 10, tzinfo=UTC),
            ),
            XPost(
                "2",
                "@CityHallNews",
                "Mayor Alvarez lit the holiday tree.",
                datetime(2026, 11, 24, 11, tzinfo=UTC),
            ),
        ]


def test_a_failing_candidate_does_not_stop_the_next_one(tmp_path: Path) -> None:
    calls = []

    def desk(task: ModelTask) -> dict[str, Any]:
        calls.append(task)
        if len(calls) == 1:
            raise ModelError("desk.decide: model unavailable")
        return {"action": "skip", "reason": "Not news.", "story_type": None, "angle": None,
                "follows": None, "evidence_ids": [task.data[0].id]}  # fmt: skip

    home = open_home(tmp_path / "home")
    report = run_once(
        load_beat(CITY_HALL), home, models({"desk.decide": desk}), NOW, offline=True, x=TwoStories()
    )
    assert report.candidates == 2 and len(report.errors) == 1 and report.skipped == 1


class BrokenX:
    def posts(self, handles: list[str], since: datetime) -> list[XPost]:
        raise ConnectionError("X is down")


def test_a_failing_source_is_reported(tmp_path: Path) -> None:
    home = open_home(tmp_path / "home")
    report = run_once(load_beat(CITY_HALL), home, models({}), NOW, offline=True, x=BrokenX())
    assert report.errors == ["source: x: X is down"]


def test_a_broken_pack_source_is_an_error_not_a_crash(tmp_path: Path) -> None:
    pack_copy = Path(shutil.copytree(CITY_HALL, tmp_path / "city-hall"))
    (pack_copy / "fixtures" / "x_posts.json").write_text("{bad")
    home = open_home(tmp_path / "home")
    report = run_once(load_beat(pack_copy), home, models({}), NOW, offline=True)
    assert report.errors and report.errors[0].startswith("source: x_posts.json")


def test_the_model_budget_stops_writing(tmp_path: Path) -> None:
    from newsroom_memory.usage import UsageLedger

    home = open_home(tmp_path / "home")
    UsageLedger(home.engine).add("city-hall", "llm_usd", 5.0, NOW)  # city-hall allows $5 a day
    report = run_once(
        load_beat(CITY_HALL), home, models({"desk.decide": [C.PITCH]}), NOW, offline=True
    )
    assert report.queued == 0 and "daily model budget" in report.errors[0]


def test_the_live_x_source_is_used_with_a_token(tmp_path: Path, monkeypatch: Any) -> None:
    from newsroom_agents import x_api

    calls: list[str] = []

    def fake_get(url: str, headers: dict[str, str]) -> tuple[int, dict[str, Any]]:
        calls.append(url)
        return 200, {"data": [], "meta": {"result_count": 0}}

    monkeypatch.setenv("X_BEARER_TOKEN", "t")
    monkeypatch.setattr(x_api, "_http_get", fake_get)
    monkeypatch.setattr("newsroom_agents.scout.HttpFeedFetcher.fetch", lambda self, url: b"")
    home = open_home(tmp_path / "home")
    report = run_once(load_beat(CITY_HALL), home, models({}), NOW)
    assert calls and "api.x.com" in calls[0] and report.candidates == 0


def test_the_model_budget_ends_the_sweep_with_one_reason(tmp_path: Path) -> None:
    from newsroom_memory.usage import UsageLedger

    home = open_home(tmp_path / "home")
    from newsroom_agents.models import ModelResult

    class Costly(ScriptedModel):
        def complete(self, task: ModelTask) -> ModelResult:
            return ModelResult(super().complete(task).output, 0.05)

    # $4.96 spent: the desk's $0.05 call uses up the rest, so the writer can't be called.
    UsageLedger(home.engine).add("city-hall", "llm_usd", 4.96, NOW)
    pack = load_beat(CITY_HALL)
    model = Costly({"desk.decide": [C.PITCH]})
    report = run_once(pack, home, Models(model, model), NOW, offline=True)
    budget_errors = [e for e in report.errors if "daily model budget" in e]
    assert len(budget_errors) == 1
    assert any("not processed" in line for line in report.lines)


class LiveX:
    """Stands in for the live X API: records each read's `since`."""

    def __init__(self, posts: list[XPost] | None = None, fail: bool = False) -> None:
        self.reads: list[datetime] = []
        self._posts, self._fail = posts or [], fail

    def posts(self, handles: list[str], since: datetime) -> list[XPost]:
        self.reads.append(since)
        if self._fail:
            raise RuntimeError("X API returned 503")
        return self._posts


def _cursor(home: Any) -> datetime | None:
    from newsroom_memory.sweeps import SweepLog

    return SweepLog(home.engine).last_clean("city-hall")


def test_a_sweep_that_read_x_in_full_moves_the_cursor(tmp_path: Path) -> None:
    home = open_home(tmp_path / "home")
    x = LiveX()
    run_once(load_beat(CITY_HALL), home, models({}), NOW, offline=True, x=x, lane="fast")
    assert x.reads == [NOW - timedelta(days=1)]  # no cursor yet: the last day
    assert _cursor(home) == NOW
    later = NOW + timedelta(minutes=15)
    run_once(load_beat(CITY_HALL), home, models({}), later, offline=True, x=x)
    assert x.reads[-1] == NOW - timedelta(minutes=1)  # from the cursor, less a minute
    assert _cursor(home) == later


def test_recorded_posts_and_failed_reads_never_move_the_cursor(tmp_path: Path) -> None:
    home = open_home(tmp_path / "home")
    answers = {"desk.decide": [C.PITCH], "writer.write": [C.STORY]}
    run_once(load_beat(CITY_HALL), home, models(answers), NOW, offline=True)  # the pack's posts
    assert _cursor(home) is None
    run_once(load_beat(CITY_HALL), home, models({}), NOW, offline=True, x=LiveX(fail=True))
    assert _cursor(home) is None


def test_a_narrower_window_than_the_cursor_does_not_move_it(tmp_path: Path) -> None:
    home = open_home(tmp_path / "home")
    first = NOW - timedelta(hours=6)
    run_once(load_beat(CITY_HALL), home, models({}), first, offline=True, x=LiveX())
    run_once(load_beat(CITY_HALL), home, models({}), NOW, since=NOW - timedelta(hours=1),
             offline=True, x=LiveX())  # fmt: skip
    assert _cursor(home) == first  # the 5 hours before were never read
    run_once(load_beat(CITY_HALL), home, models({}), NOW, since=NOW - timedelta(hours=7),
             offline=True, x=LiveX())  # fmt: skip
    assert _cursor(home) == NOW  # a wider window covers it


def test_a_cursor_older_than_a_day_is_reported(tmp_path: Path) -> None:
    home = open_home(tmp_path / "home")
    run_once(load_beat(CITY_HALL), home, models({}), NOW - timedelta(days=3), offline=True,
             x=LiveX())  # fmt: skip
    x = LiveX()
    report = run_once(load_beat(CITY_HALL), home, models({}), NOW, offline=True, x=x)
    assert x.reads == [NOW - timedelta(days=1)]
    assert any("older than a day" in line for line in report.lines)


def test_a_failing_feed_does_not_hold_the_x_cursor(tmp_path: Path, monkeypatch: Any) -> None:
    def down(self: Any, url: str) -> bytes:
        raise OSError("feed down")

    monkeypatch.setattr("newsroom_agents.scout.HttpFeedFetcher.fetch", down)
    home = open_home(tmp_path / "home")
    report = run_once(load_beat(CITY_HALL), home, models({}), NOW, x=LiveX())
    assert report.errors and _cursor(home) == NOW


def test_a_candidate_is_considered_once_however_often_its_posts_are_read(tmp_path: Path) -> None:
    home = open_home(tmp_path / "home")
    answers = {"desk.decide": [C.PITCH], "writer.write": [C.STORY]}
    first = run_once(load_beat(CITY_HALL), home, models(answers), NOW, offline=True)
    assert first.queued == 1
    again = run_once(load_beat(CITY_HALL), home, models({}), NOW + timedelta(minutes=15),
                     offline=True)  # fmt: skip
    assert again.candidates == 0 and not again.errors  # no second desk call


def test_candidates_left_by_a_spent_budget_wait_for_the_next_day(tmp_path: Path) -> None:
    from newsroom_agents.models import ModelResult
    from newsroom_memory.usage import UsageLedger

    class Costly(ScriptedModel):
        def complete(self, task: ModelTask) -> ModelResult:
            return ModelResult(super().complete(task).output, 0.05)

    home = open_home(tmp_path / "home")
    UsageLedger(home.engine).add("city-hall", "llm_usd", 4.96, NOW)
    model = Costly({"desk.decide": [C.PITCH]})
    run_once(load_beat(CITY_HALL), home, Models(model, model), NOW, offline=True)
    tomorrow = NOW + timedelta(hours=12)  # a new UTC day, so a new budget
    answers = {"desk.decide": [C.PITCH], "writer.write": [C.STORY]}
    report = run_once(load_beat(CITY_HALL), home, models(answers), tomorrow, offline=True,
                      since=tomorrow - timedelta(hours=1))  # fmt: skip
    assert report.queued == 1  # from the inbox: the posts weren't read again


def test_a_failing_candidate_is_retried_then_retired(tmp_path: Path) -> None:
    from newsroom_memory.inbox import MAX_ATTEMPTS

    home = open_home(tmp_path / "home")
    results = [
        run_once(
            load_beat(CITY_HALL), home, models({}), NOW + timedelta(minutes=15 * n), offline=True
        )
        for n in range(MAX_ATTEMPTS + 1)
    ]
    assert [r.candidates for r in results] == [1] * MAX_ATTEMPTS + [0]


def test_a_spent_model_budget_skips_the_sweep_before_reading_anything(tmp_path: Path) -> None:
    from newsroom_memory.sweeps import SweepLog
    from newsroom_memory.usage import UsageLedger

    class NoX:
        def posts(self, handles: list[str], since: datetime) -> list[XPost]:
            raise AssertionError("X must not be read (or paid for) when nothing can be written")

    home = open_home(tmp_path / "home")
    UsageLedger(home.engine).add("city-hall", "llm_usd", 5.0, NOW)
    report = run_once(load_beat(CITY_HALL), home, models({}), NOW, offline=True, x=NoX())
    assert report.candidates == 0 and "daily model budget" in report.errors[0]
    assert SweepLog(home.engine).last_clean("city-hall") is None


def test_a_backend_outage_ends_the_sweep_and_retires_nothing(tmp_path: Path) -> None:
    from newsroom_agents.models import ModelResult, ModelUnavailable
    from newsroom_memory.inbox import MAX_ATTEMPTS

    class Down:
        def complete(self, task: ModelTask) -> ModelResult:
            raise ModelUnavailable("claude timed out")

    home = open_home(tmp_path / "home")
    for n in range(MAX_ATTEMPTS + 1):
        report = run_once(load_beat(CITY_HALL), home, Models(Down(), Down()),
                          NOW + timedelta(minutes=15 * n), offline=True)  # fmt: skip
        assert report.candidates == 1 and "timed out" in report.errors[-1]
        assert any("not processed" in line for line in report.lines)
    answers = {"desk.decide": [C.PITCH], "writer.write": [C.STORY]}
    back = run_once(load_beat(CITY_HALL), home, models(answers), NOW + timedelta(hours=2),
                    offline=True)  # fmt: skip
    assert back.queued == 1


def test_the_daily_cap_counts_only_this_beats_stories(tmp_path: Path) -> None:
    answers = {"desk.decide": [C.PITCH], "writer.write": [C.STORY]}
    home = open_home(tmp_path / "home")
    run_once(load_beat(CITY_HALL), home, models(answers), NOW, offline=True)
    parks = Path(shutil.copytree(CITY_HALL, tmp_path / "parks"))
    beat = parks / "beat.yaml"
    beat.write_text(beat.read_text().replace("beat: city-hall", "beat: parks")
                    .replace("max_stories_per_day: 6", "max_stories_per_day: 1"))  # fmt: skip
    report = run_once(load_beat(parks), home, models({}), NOW, offline=True)
    assert not report.capped and report.candidates == 1


def test_evidence_that_waited_more_than_a_day_is_reported(tmp_path: Path) -> None:
    from newsroom_memory.inbox import Inbox

    home = open_home(tmp_path / "home")
    run_once(load_beat(CITY_HALL), home, Models(_Down(), _Down()), NOW, offline=True)
    assert Inbox(home.engine).pending("city-hall", NOW - timedelta(days=1))
    later = NOW + timedelta(days=2)
    report = run_once(load_beat(CITY_HALL), home, models({}), later, offline=True,
                      since=later - timedelta(hours=1))  # fmt: skip
    assert any("more than a day" in line for line in report.lines)


class _Down:
    def complete(self, task: ModelTask) -> Any:
        from newsroom_agents.models import ModelUnavailable

        raise ModelUnavailable("claude timed out")


def test_full_sweeps_search_the_web_and_the_fast_lane_does_not(
    tmp_path: Path, monkeypatch: Any
) -> None:
    from newsroom_agents import web_search

    queries: list[str] = []

    def fake_post(url: str, body: dict[str, Any], headers: dict[str, str]) -> Any:
        queries.append(body["query"])
        return 200, {"results": []}

    monkeypatch.setenv("TAVILY_API_KEY", "tvly-k")
    monkeypatch.setattr(web_search, "_http_post", fake_post)
    monkeypatch.setattr("newsroom_agents.scout.HttpFeedFetcher.fetch", lambda self, url: b"")
    home = open_home(tmp_path / "home")
    pack = load_beat(CITY_HALL)
    run_once(pack, home, models({}), NOW, x=LiveX(), lane="fast")
    assert queries == []
    run_once(pack, home, models({}), NOW, x=LiveX(), lane="full")
    assert queries == ["city council vote", "transit budget"]
    run_once(pack, home, models({}), NOW, x=LiveX(), lane="full", offline=True)
    assert len(queries) == 2  # offline: no web


def test_no_search_budget_means_no_search(tmp_path: Path, monkeypatch: Any) -> None:
    from newsroom_agents import web_search

    def fake_post(url: str, body: dict[str, Any], headers: dict[str, str]) -> Any:
        raise AssertionError("searched without a budget")

    monkeypatch.setenv("TAVILY_API_KEY", "tvly-k")
    monkeypatch.setattr(web_search, "_http_post", fake_post)
    monkeypatch.setattr("newsroom_agents.scout.HttpFeedFetcher.fetch", lambda self, url: b"")
    pack = load_beat(CITY_HALL)
    budget = pack.beat.budget.model_copy(update={"searches_per_day": None})
    unbudgeted = replace(pack, beat=pack.beat.model_copy(update={"budget": budget}))
    report = run_once(unbudgeted, open_home(tmp_path / "home"), models({}), NOW, x=LiveX())
    assert not any("search" in e for e in report.errors)


def test_a_bad_search_key_skips_search_not_the_sweep(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-a\nb")
    monkeypatch.setattr("newsroom_agents.scout.HttpFeedFetcher.fetch", lambda self, url: b"")
    home = open_home(tmp_path / "home")
    x = LiveX()
    report = run_once(load_beat(CITY_HALL), home, models({}), NOW, x=x, lane="full")
    assert x.reads and any("control characters" in e for e in report.errors)
    assert _cursor(home) == NOW


# --- the publish gate (ADR 0022): off by default; on, only clean stories publish alone ---


def _gate(tmp_path: Path, monkeypatch: Any, approval: str, clean: bool,
          story_type: str = "preview",
          breaking: str | None = None) -> tuple[Any, Any]:  # fmt: skip
    from newsroom_agents.verifier import Verification
    from newsroom_core.queue import Queue
    from newsroom_schema.beat import Breaking

    monkeypatch.setattr(Verification, "auto_publishable", property(lambda self: clean))
    home = open_home(tmp_path / "home")
    pack = load_beat(CITY_HALL)
    update: dict[str, Any] = {"approval": approval}
    if breaking is not None:
        update["breaking"] = Breaking(approval=breaking)  # type: ignore[arg-type]
    pack = replace(pack, beat=pack.beat.model_copy(update=update))
    queue = Queue(home.engine, home.stories, home.site)
    answers = {"desk.decide": [{**C.PITCH, "story_type": story_type}], "writer.write": [C.STORY]}
    report = run_once(pack, home, models(answers), NOW, offline=True, queue=queue)
    return report, home


def _status(home: Any) -> str:
    [story] = StoryLedger(home.engine).recent()
    return str(story.frontmatter.status)


def test_with_the_gate_off_a_clean_story_waits_for_a_person(
    tmp_path: Path, monkeypatch: Any
) -> None:
    report, home = _gate(tmp_path, monkeypatch, "queue", clean=True)
    assert report.queued == 1 and report.published == 0 and _status(home) == "queued"


def test_with_the_gate_on_a_clean_story_publishes_on_its_own(
    tmp_path: Path, monkeypatch: Any
) -> None:
    report, home = _gate(tmp_path, monkeypatch, "auto_after_checks", clean=True)
    assert report.published == 1 and _status(home) == "published"
    assert any("published on its own" in line for line in report.lines)
    from newsroom_memory.events import EventLog

    [story] = StoryLedger(home.engine).recent()
    story_id = story.frontmatter.id
    [export] = home.stories.rglob("*.md")  # published: the markdown copy is written
    assert load_story(export).frontmatter.status == "published"
    approved = next(e for e in EventLog(home.engine).history(story_id) if e.status == "approved")
    assert approved.note["by"] == "newsroom (auto)"


def test_with_the_gate_on_a_breaking_story_still_waits_by_default(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """ADR 0064: breaking stories rest on early reports; unless the owner says otherwise they
    wait for a person, even on a beat that publishes clean stories alone."""
    report, home = _gate(tmp_path, monkeypatch, "auto_after_checks", clean=True,
                         story_type="breaking")  # fmt: skip
    assert report.published == 0 and _status(home) == "queued"
    assert any("breaking" in line and "waits for a person" in line for line in report.lines)
    explicit, home2 = _gate(tmp_path / "2", monkeypatch, "auto_after_checks", clean=True,
                            story_type="breaking", breaking="queue")  # fmt: skip
    assert explicit.published == 0 and _status(home2) == "queued"


def test_a_breaking_story_may_follow_the_beats_approval_when_the_owner_says(
    tmp_path: Path, monkeypatch: Any
) -> None:
    report, home = _gate(tmp_path, monkeypatch, "auto_after_checks", clean=True,
                         story_type="breaking", breaking="follow_beat")  # fmt: skip
    assert report.published == 1 and _status(home) == "published"


def test_following_the_beat_never_opens_a_closed_gate(tmp_path: Path, monkeypatch: Any) -> None:
    """Adversarial: follow_beat only removes the breaking exception; with the gate off, or a
    doubtful story, nothing publishes alone."""
    off, home = _gate(tmp_path, monkeypatch, "queue", clean=True, story_type="breaking",
                      breaking="follow_beat")  # fmt: skip
    assert off.published == 0 and _status(home) == "queued"
    doubtful, home2 = _gate(tmp_path / "2", monkeypatch, "auto_after_checks", clean=False,
                            story_type="breaking", breaking="follow_beat")  # fmt: skip
    assert doubtful.published == 0 and _status(home2) == "queued"


def test_with_the_gate_on_a_doubtful_story_still_waits(tmp_path: Path, monkeypatch: Any) -> None:
    report, home = _gate(tmp_path, monkeypatch, "auto", clean=False)
    assert report.published == 0 and _status(home) == "queued"


def test_a_single_source_story_never_publishes_on_its_own(tmp_path: Path, monkeypatch: Any) -> None:
    from newsroom_agents.verifier import Verification
    from newsroom_core.queue import Queue

    monkeypatch.setattr(Verification, "auto_publishable", property(lambda self: True))
    home = open_home(tmp_path / "home")
    pack = load_beat(CITY_HALL)
    pack = replace(pack, beat=pack.beat.model_copy(update={"approval": "auto_after_checks"}))
    council_only = {**C.STORY, "body": "The full council vote on the transit budget moves to "
                    "March 12, the council said.\n\nThe plan cleared committee 7-2 on Nov. 17.",
                    "claims": C.STORY["claims"][:2]}  # fmt: skip
    answers = {"desk.decide": [{**C.PITCH, "evidence_ids": [C.COUNCIL]}],
               "writer.write": [council_only]}  # fmt: skip
    report = run_once(pack, home, models(answers), NOW, offline=True,
                      queue=Queue(home.engine, home.stories, home.site))  # fmt: skip
    assert report.published == 0 and _status(home) == "queued"
    assert any("one source" in line for line in report.lines)


def test_without_a_queue_nothing_publishes_on_its_own(tmp_path: Path, monkeypatch: Any) -> None:
    from newsroom_agents.verifier import Verification

    monkeypatch.setattr(Verification, "auto_publishable", property(lambda self: True))
    home = open_home(tmp_path / "home")
    pack = load_beat(CITY_HALL)
    pack = replace(pack, beat=pack.beat.model_copy(update={"approval": "auto"}))
    answers = {"desk.decide": [C.PITCH], "writer.write": [C.STORY]}
    report = run_once(pack, home, models(answers), NOW, offline=True)
    assert report.published == 0 and _status(home) == "queued"


def test_a_refused_or_failed_auto_publish_is_reported_and_the_sweep_goes_on(
    tmp_path: Path, monkeypatch: Any
) -> None:
    from newsroom_core.queue import Queue, QueueError

    def refuse(self: Queue, *args: Any, **kwargs: Any) -> Any:
        raise QueueError("the verifier still fails this story against today's data")

    monkeypatch.setattr(Queue, "approve", refuse)
    report, _ = _gate(tmp_path, monkeypatch, "auto_after_checks", clean=True)
    assert report.published == 0 and any("stays queued" in line for line in report.lines)

    def crash(self: Queue, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("fact source unreadable")

    monkeypatch.setattr(Queue, "approve", crash)
    report, _ = _gate(tmp_path / "2", monkeypatch, "auto_after_checks", clean=True)
    assert report.published == 0 and any("fact source unreadable" in e for e in report.errors)


def test_an_auto_approval_that_reached_no_channel_is_an_error(
    tmp_path: Path, monkeypatch: Any
) -> None:
    from newsroom_core.queue import Approval, Queue

    def nowhere(self: Queue, story_id: str, *args: Any, **kwargs: Any) -> Any:
        return Approval([], ["site_markdown"], [], {"site_markdown": "disk full"})

    monkeypatch.setattr(Queue, "approve", nowhere)
    report, _ = _gate(tmp_path, monkeypatch, "auto_after_checks", clean=True)
    assert report.published == 0
    assert any("disk full" in e and "queue approve" in e for e in report.errors)


def test_a_sweeps_stories_keep_research_notes_and_outline(tmp_path: Path) -> None:
    from newsroom_memory.research import ResearchStore

    home = open_home(tmp_path / "home")
    answers = {"desk.decide": [C.PITCH], "writer.write": [C.STORY], "research.notes": [C.NOTES],
               "outline": [C.OUTLINE]}  # fmt: skip
    run_once(load_beat(CITY_HALL), home, models(answers), NOW, offline=True)
    [story] = StoryLedger(home.engine).recent()
    kept = ResearchStore(home.engine).get(story.frontmatter.id)
    assert kept is not None and kept.notes is not None
    assert kept.notes["summary"] == C.NOTES["summary"] and kept.outline == C.OUTLINE


# --- auto-write off (ADR 0044) ---


def _no_auto_write(approval: str = "queue") -> Any:
    from newsroom_schema.beat import Writing

    pack = load_beat(CITY_HALL)
    update = {"writing": Writing(auto_write=False), "approval": approval}
    return replace(pack, beat=pack.beat.model_copy(update=update))


def test_a_waiting_story_counts_toward_the_daily_cap(tmp_path: Path) -> None:
    pack = _no_auto_write()
    capped = replace(pack, beat=pack.beat.model_copy(update={"max_stories_per_day": 1}))
    home = open_home(tmp_path / "home")
    first = run_once(capped, home, models({"desk.decide": [C.PITCH]}), NOW, offline=True)
    assert first.ready == 1 and first.queued == 0
    assert any(line.startswith("ready to write st_") for line in first.lines)
    again = run_once(capped, home, models({}), NOW, offline=True)
    assert again.capped


def test_write_article_writes_a_waiting_story_and_applies_the_beats_gate(
    tmp_path: Path, monkeypatch: Any
) -> None:
    from newsroom_agents.verifier import Verification
    from newsroom_core.queue import Queue
    from newsroom_core.run import write_ready

    monkeypatch.setattr(Verification, "auto_publishable", property(lambda self: True))
    pack = _no_auto_write("auto_after_checks")
    home = open_home(tmp_path / "home")
    preview = {**C.PITCH, "story_type": "preview"}  # a breaking story waits (ADR 0064)
    run_once(pack, home, models({"desk.decide": [preview]}), NOW, offline=True)
    [story_id] = StoryLedger(home.engine).ids_with_status("ready_to_write")
    queue = Queue(home.engine, home.stories, home.site)
    report = write_ready(pack, home, models({"writer.write": [C.STORY]}), story_id, NOW,
                         queue=queue)  # fmt: skip
    assert report.published == 1
    stored = StoryLedger(home.engine).get(story_id)
    assert stored is not None and stored.frontmatter.status == "published"


def test_write_article_keeps_a_breaking_story_waiting(tmp_path: Path, monkeypatch: Any) -> None:
    """ADR 0064 on the Write article path: the same gate, the same wait."""
    from newsroom_agents.verifier import Verification
    from newsroom_core.queue import Queue
    from newsroom_core.run import write_ready

    monkeypatch.setattr(Verification, "auto_publishable", property(lambda self: True))
    pack = _no_auto_write("auto_after_checks")
    home = open_home(tmp_path / "home")
    run_once(pack, home, models({"desk.decide": [C.PITCH]}), NOW, offline=True)
    [story_id] = StoryLedger(home.engine).ids_with_status("ready_to_write")
    report = write_ready(pack, home, models({"writer.write": [C.STORY]}), story_id, NOW,
                         queue=Queue(home.engine, home.stories, home.site))  # fmt: skip
    assert report.published == 0
    stored = StoryLedger(home.engine).get(story_id)
    assert stored is not None and stored.frontmatter.status == "queued"


def test_a_story_of_unknown_type_waits(tmp_path: Path) -> None:
    from newsroom_agents.verifier import Verification
    from newsroom_core.pipeline import Result
    from newsroom_core.run import RunReport, _may_publish_alone

    pack = load_beat(CITY_HALL)
    pack = replace(pack, beat=pack.beat.model_copy(update={"approval": "auto_after_checks"}))

    class Clean(Verification):
        @property
        def auto_publishable(self) -> bool:
            return True

    clean = Clean("pass", (), (), (), True, True)
    report = RunReport()
    assert not _may_publish_alone(pack, Result("queued", "st_x", clean, "r"), report)
    assert any("story type is unknown" in line for line in report.lines)


def test_a_sweep_says_what_the_nightly_recheck_found_and_survives_its_failure(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """ADR 0072: the re-check's lines reach the sweep's report; its failure is an error there,
    and never costs the sweep its record."""
    from sqlalchemy import func, select

    from newsroom_core import run as module
    from newsroom_memory.tables import sweeps

    home = open_home(tmp_path / "home")
    monkeypatch.setattr(module, "recheck_due", lambda home, now: ["hall: suggests 1"])
    report = run_once(load_beat(CITY_HALL), home, models({}), NOW, offline=True)
    assert "hall: suggests 1" in report.lines

    def broken(home: Any, now: Any) -> list[str]:
        raise RuntimeError("boom")

    monkeypatch.setattr(module, "recheck_due", broken)
    later = NOW + timedelta(hours=1)
    report = run_once(load_beat(CITY_HALL), home, models({}), later, offline=True)
    assert "nightly re-check: RuntimeError" in report.errors
    with home.engine.connect() as conn:  # both sweeps recorded, the failed re-check's too
        assert conn.execute(select(func.count()).select_from(sweeps)).scalar_one() == 2


def test_a_sweep_embeds_what_it_used_once_its_stories_are_queued(tmp_path: Path) -> None:
    """ADR 0076: after the sweep, never on the publish path; off without an embedder."""
    from newsroom_agents.embeddings import FakeEmbedder
    from newsroom_memory.vectors import VectorStore

    home = open_home(tmp_path / "home")
    answers = {"desk.decide": [C.PITCH], "writer.write": [C.STORY]}
    report = run_once(load_beat(CITY_HALL), home, models(answers), NOW, offline=True,
                      embedder=FakeEmbedder(16))  # fmt: skip
    assert report.queued == 1
    assert any(line.startswith("embedded ") for line in report.lines)
    assert VectorStore(home.engine).models()["fake/16"] >= 1  # the story, at least


def test_no_embedder_embeds_nothing(tmp_path: Path) -> None:
    from newsroom_memory.vectors import VectorStore

    home = open_home(tmp_path / "home")
    answers = {"desk.decide": [C.PITCH], "writer.write": [C.STORY]}
    run_once(load_beat(CITY_HALL), home, models(answers), NOW, offline=True)
    assert VectorStore(home.engine).models() == {}


def test_a_failing_embedder_never_costs_the_sweep_its_record(tmp_path: Path) -> None:
    """Review: an embedding fault is said, the sweep is still recorded and its story queued."""
    from sqlalchemy import func, select

    from newsroom_memory.tables import sweeps

    class Broken:
        model = "fake/16"

        def embed(self, texts: Any) -> Any:
            raise RuntimeError("an unexpected fault")

    home = open_home(tmp_path / "home")
    answers = {"desk.decide": [C.PITCH], "writer.write": [C.STORY]}
    report = run_once(load_beat(CITY_HALL), home, models(answers), NOW, offline=True,
                      embedder=Broken())  # fmt: skip
    assert report.queued == 1
    assert report.errors == ["embedding: RuntimeError"]  # its type, never its text
    with home.engine.connect() as conn:  # the sweep is recorded all the same
        assert conn.execute(select(func.count()).select_from(sweeps)).scalar() == 1


def test_the_fast_lane_never_embeds(tmp_path: Path) -> None:
    from newsroom_agents.embeddings import FakeEmbedder
    from newsroom_memory.vectors import VectorStore

    home = open_home(tmp_path / "home")
    answers = {"desk.decide": [C.PITCH], "writer.write": [C.STORY]}
    run_once(load_beat(CITY_HALL), home, models(answers), NOW, offline=True, lane="fast",
             embedder=FakeEmbedder(16))  # fmt: skip
    assert VectorStore(home.engine).models() == {}


def test_a_sweeps_desk_searches_memory_with_a_short_wait() -> None:
    """ADR 0077: the desk's query embedding waits a search's seconds, never the sweep's minute."""
    from newsroom_agents.embeddings import QUERY_TIMEOUT_S, FakeEmbedder, LiteLLMEmbedder
    from newsroom_core.run import _for_queries

    quick = _for_queries(LiteLLMEmbedder("ollama/x"))
    assert isinstance(quick, LiteLLMEmbedder) and quick.timeout == QUERY_TIMEOUT_S
    fake = FakeEmbedder(8)
    assert _for_queries(fake) is fake and _for_queries(None) is None
