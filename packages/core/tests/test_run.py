"""run_once: one sweep of a beat, end to end, with the day's story cap."""

import importlib.util
import shutil
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from newsroom_agents.models import ModelError, Models, ModelTask, ScriptedModel
from newsroom_agents.scout import XPost
from newsroom_core.beatpack import load_beat
from newsroom_core.home import open_home
from newsroom_core.run import run_once
from newsroom_core.storyfile import load_story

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
    [path] = (home.stories).rglob("*.md")
    review = load_story(path).frontmatter.review
    assert review is not None and review.outcome == "pass"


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

    again = run_once(load_beat(CITY_HALL), home, models({"desk.decide": desk}), NOW, offline=True)
    assert again.skipped == 1 and again.queued == 0
    assert seen == [[C.NEWS]]  # the council and mayor posts are already cited: not choosable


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
    UsageLedger(home.engine).add("city-hall", "llm_usd", 5.0, NOW)
    pack = load_beat(CITY_HALL)
    report = run_once(pack, home, models({}), NOW, offline=True)
    budget_errors = [e for e in report.errors if "daily model budget" in e]
    assert len(budget_errors) == 1
    assert any("not processed" in line for line in report.lines)
