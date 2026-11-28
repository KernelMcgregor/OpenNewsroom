"""Slice 4 done-when (docs/build-plan.md): `newsroom run city-hall --once` produces at least one
verified story (its ledger row, the source of truth since ADR 0033), and a story with a
fabricated quote is blocked. Models are scripted here;
the same command runs on a real model with the claude_code backend."""

import importlib.util
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from newsroom_agents.models import Models, ScriptedModel
from newsroom_core.beatpack import load_beat
from newsroom_core.beats import BeatLibrary
from newsroom_core.home import open_home
from newsroom_core.queue import Queue, QueueError
from newsroom_memory.ledger import StoryLedger
from newsroom_worker import cli

REPO = Path(__file__).parents[1]


def _cases() -> Any:
    path = REPO / "packages" / "core" / "tests" / "test_pipeline.py"
    spec = importlib.util.spec_from_file_location("pipeline_cases", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


C = _cases()


def run(
    tmp_path: Path, answers: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> tuple[int, Path]:
    model = ScriptedModel(answers)
    monkeypatch.setattr(cli, "open_models", lambda: Models(model, model))
    # The fixture posts are dated 2026-11-24; look back far enough to find them from today.
    hours = (datetime.now(UTC) - datetime(2026, 11, 24, tzinfo=UTC)).total_seconds() / 3600 + 1
    home = tmp_path / "home"
    added = open_home(home)  # beats are added, never found (ADR 0034)
    BeatLibrary(added).import_folder(REPO / "beats" / "examples" / "city-hall", datetime.now(UTC))
    added.engine.dispose()
    code = cli.main(["run", "city-hall", "--once", "--offline", "--hours", str(hours),
                     "--home", str(home), "--beats-dir", str(REPO / "beats")])  # fmt: skip
    return code, home


def test_newsroom_run_city_hall_once_produces_a_verified_story_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def supports(task: Any) -> dict[str, Any]:  # the claim judge (ADR 0016) finds support
        passages = [d for d in task.data if d.id != "claim" and not d.id.endswith(".about")]
        return {"labels": [{"id": d.id, "label": "supports", "span": d.text} for d in passages]}

    answers = {"desk.decide": [C.PITCH], "writer.write": [C.STORY], "judge.claim": supports}
    code, home = run(tmp_path, answers, monkeypatch)
    assert code == 0, capsys.readouterr()
    [story] = StoryLedger(open_home(home).engine).recent()
    assert story.frontmatter.review is not None and story.frontmatter.review.outcome == "pass"
    assert all(c.verdict == "pass" for c in story.frontmatter.claims)
    assert story.frontmatter.status == "queued"  # verified, waiting for a person


def test_a_story_with_a_fabricated_quote_is_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answers = {"desk.decide": [C.PITCH], "writer.write": [C.FABRICATED],
               "writer.revise": [C.FABRICATED, C.FABRICATED]}  # fmt: skip
    code, root = run(tmp_path, answers, monkeypatch)
    assert code == 0
    home = open_home(root)
    [story] = StoryLedger(home.engine).recent()
    assert story.frontmatter.review is not None and story.frontmatter.review.outcome == "block"
    assert any("We will win this vote" in p for p in story.frontmatter.review.problems)
    assert story.frontmatter.status == "queued"  # never approved, never published
    queue = Queue(home.engine, home.stories, home.site)
    with pytest.raises(QueueError, match="We will win this vote"):
        queue.approve(story.frontmatter.id, load_beat(REPO / "beats/examples/city-hall"),
                      datetime.now(UTC), by="editor")  # fmt: skip
    assert not (root / "site").exists() or not any((root / "site").rglob("*.md"))
