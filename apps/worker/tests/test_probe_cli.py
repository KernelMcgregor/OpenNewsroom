"""`newsroom beat probe`: the beat probe's loop in the terminal (ADR 0035, ADR 0036), with
example stories to react to, and a beat from a saved profile with no questions. Scripted models
only; `--offline`, so no trial sweep reaches the network."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from newsroom_agents.models import Models, ModelTask, ScriptedModel
from newsroom_agents.probe import Prober
from newsroom_core.beats import BeatLibrary
from newsroom_core.home import open_home
from newsroom_worker import cli

FULL: dict[str, Any] = {
    "name_pitch": {"pitch": "UFC news for hardcore fans"},
    "scope_in": ["UFC", "PFL"],
    "entities": [{"id": "org/ufc", "kind": "org", "name": "UFC"}],
    "news_judgment": {"rules": ["Results and signings are news"]},
    "story_types": [{"type": "breaking", "weight": 1}],
    "sources": {"search_seeds": ["UFC results"]},
    "audience_voice": {"audience": "Hardcore fans", "voice": ["Direct"]},
    "volume_cadence": {"max_stories_per_day": 6, "schedule": "0 */3 * * *", "fast_lane": True},
}


def _guesses(values: dict[str, Any], confidence: float = 0.9) -> dict[str, Any]:
    return {k: {"value": v, "confidence": confidence} for k, v in values.items()}


def _question(task: ModelTask) -> dict[str, Any]:
    return {"text": "What's out of scope?", "chips": ["Boxing", "Nothing"]}


def _models(monkeypatch: pytest.MonkeyPatch, answers: dict[str, Any]) -> ScriptedModel:
    model = ScriptedModel(answers)
    monkeypatch.setattr(cli, "open_models", lambda: Models(model, model))
    return model


def _typing(monkeypatch: pytest.MonkeyPatch, lines: list[str]) -> None:
    replies: Iterator[str] = iter(lines)

    def fake_input(prompt: str = "") -> str:
        try:
            return next(replies)
        except StopIteration:
            raise EOFError from None

    monkeypatch.setattr("builtins.input", fake_input)


def test_a_probe_in_the_terminal_ends_in_a_beat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    model = _models(
        monkeypatch,
        {
            "probe.draft": [_guesses(FULL)],
            "probe.ask": _question,
            "probe.update": [_guesses({"scope_out": ["Boxing"]})],
        },
    )
    _typing(monkeypatch, ["1", "y"])  # chip 1, then confirm
    home = tmp_path / "home"
    code = cli.main(
        [
            "beat",
            "probe",
            "Cage Notes",
            "--description",
            "UFC news",
            "--offline",
            "--home",
            str(home),
        ]
    )
    out = capsys.readouterr().out
    assert code == 0, out
    assert "What's out of scope?" in out and "1. Boxing" in out
    assert "It leaves out Boxing." in out  # the playback
    assert "cage-notes: saved" in out
    update = next(t for t in model.tasks if t.name == "probe.update")
    assert next(d.text for d in update.data if d.id == "answer") == "Boxing"
    assert BeatLibrary(open_home(home)).slugs() == ["cage-notes"]


def test_enough_stops_the_questions_and_edits_fix_the_playback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _models(
        monkeypatch,
        {
            "probe.draft": [_guesses(FULL)],
            "probe.ask": _question,
            "probe.update": [_guesses({"scope_out": ["Boxing", "Betting"]})],
        },
    )
    # enough, then edit slot 3 (scope_out), then confirm.
    _typing(monkeypatch, ["enough", "e 3", "No boxing or betting", "y"])
    home = tmp_path / "home"
    code = cli.main(
        ["beat", "probe", "Cage Notes", "--description", "UFC", "--offline", "--home", str(home)]
    )
    out = capsys.readouterr().out
    assert code == 0, out
    assert "It leaves out Boxing and Betting." in out


def test_problems_on_confirm_are_shown_and_quitting_keeps_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    thin = {k: v for k, v in FULL.items() if k != "audience_voice"}
    _models(monkeypatch, {"probe.draft": [_guesses(thin)], "probe.ask": _question})
    _typing(monkeypatch, ["enough", "y", "q"])
    home = tmp_path / "home"
    code = cli.main(["beat", "probe", "Cage Notes", "--offline", "--home", str(home)])
    out = capsys.readouterr().out
    assert code == 1
    assert "audience_voice: required slot is empty" in out
    assert BeatLibrary(open_home(home)).slugs() == []


def _imagine(task: ModelTask) -> dict[str, Any]:
    count = int(task.request.split("Write ")[1].split(" ")[0])
    return {
        "examples": [
            {
                "headline": f"Imagined story {i}",
                "excerpt": "A scenario.",
                "label": "unsure",
                "slot": "news_judgment",
            }
            for i in range(count)
        ]
    }


def test_example_stories_take_reactions_in_the_terminal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    reading: dict[str, Any] = {"changes": {}, "contradicts": None, "follow_up": None}
    model = _models(
        monkeypatch,
        {
            "probe.draft": [_guesses(FULL)],
            "probe.ask": _question,
            "probe.update": [_guesses({"scope_out": ["Boxing"]})],
            "probe.hypothetical": _imagine,
            "probe.react": [reading, reading],
        },
    )
    # Chip 1; skip e1 as "Not news"; a bad reply, then cover e2; pass e3; enough; confirm.
    _typing(monkeypatch, ["1", "s 2", "x 9", "c", "", "enough", "y"])
    home = tmp_path / "home"
    code = cli.main(["beat", "probe", "Cage Notes", "--offline", "--home", str(home)])
    out = capsys.readouterr().out
    assert code == 0, out
    assert "e1. Imagined story 0  (hypothetical, not real news)" in out
    assert "s: 1 Off topic, 2 Not news, 3 Bad source, 4 Too minor" in out
    assert "c, m or s, then reason numbers" in out
    reacts = [t for t in model.tasks if t.name == "probe.react"]
    assert len(reacts) == 2 and "Their reasons: Not news." in reacts[0].request
    assert "cage-notes: saved" in out


def test_a_beat_from_a_saved_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    model = _models(
        monkeypatch,
        {
            "probe.draft": [_guesses({**FULL, "scope_out": ["Boxing"]})],
        },
    )
    profile = Prober(Models(model, model)).draft("Cage Notes", "UFC", "cage-notes")
    saved = tmp_path / "profile.json"
    # As a beat's row stores it (save_profile), with the handles nobody has seen yet.
    stored = profile.model_dump(mode="json", exclude_none=True) | {"unverified": ["@ufc"]}
    saved.write_text(json.dumps(stored))
    home = tmp_path / "home"
    code = cli.main(["beat", "probe", "--from", str(saved), "--home", str(home)])
    assert code == 0, capsys.readouterr()
    assert BeatLibrary(open_home(home)).slugs() == ["cage-notes"]
    # Again: the beat exists, so it isn't replaced.
    assert cli.main(["beat", "probe", "--from", str(saved), "--home", str(home)]) == 1
    assert "already a beat" in capsys.readouterr().err


def test_a_probe_needs_a_name_or_a_profile(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["beat", "probe", "--home", str(tmp_path / "home")]) == 2
    assert "name" in capsys.readouterr().err


def test_settings_flags_become_the_owners_settings() -> None:
    import argparse

    from newsroom_worker.cli import SETTING_ARGS, _probe_settings

    given = {"voice": "wire", "editorial_line": "", "auto_write": False, "schedule": "3",
             "publish": ["site_markdown", "webhook"]}  # fmt: skip
    args = argparse.Namespace(**{k: given.get(k) for k in SETTING_ARGS})
    settings = _probe_settings(args)
    assert settings is not None
    assert (settings.voice, settings.editorial_line, settings.auto_write) == ("wire", "", False)
    assert settings.schedule == "0 */3 * * *" and settings.publish == ["site_markdown", "webhook"]
    assert settings.humanize is None  # not given: left to its safe default


def test_every_takes_one_to_twenty_three_hours() -> None:
    import argparse

    import pytest

    from newsroom_worker.cli import SETTING_ARGS, _probe_settings

    for hours in ("0", "24"):
        args = argparse.Namespace(**{k: (hours if k == "schedule" else None) for k in SETTING_ARGS})
        with pytest.raises(ValueError, match="1 to 23"):
            _probe_settings(args)


def test_sample_files_become_a_custom_voice_s_samples(tmp_path: Path) -> None:
    """ADR 0057: --sample FILE, given 2 to 5 times, reads each file as a sample."""
    import argparse

    from newsroom_worker.cli import SETTING_ARGS, _probe_settings

    files = []
    for n in (1, 2):
        path = tmp_path / f"s{n}.txt"
        path.write_text(f"Sample {n} text.\n", encoding="utf-8")
        files.append(path)
    args = argparse.Namespace(**{k: (files if k == "voice_samples" else None)
                                 for k in SETTING_ARGS})  # fmt: skip
    settings = _probe_settings(args)
    assert settings is not None and settings.voice_samples == ["Sample 1 text.\n",
                                                               "Sample 2 text.\n"]  # fmt: skip


def test_depth_and_sides_flags_become_research_settings(
    capsys: pytest.CaptureFixture[str],
) -> None:
    import argparse

    from newsroom_worker.cli import SETTING_ARGS, _probe_settings

    given = {"research_depth": "deep", "research_perspectives": "mostly_our_side"}
    args = argparse.Namespace(**{k: given.get(k) for k in SETTING_ARGS})
    settings = _probe_settings(args)
    assert settings is not None
    assert (settings.research_depth, settings.research_perspectives) == ("deep", "mostly_our_side")
    with pytest.raises(SystemExit):
        cli.main(["beat", "probe", "--help"])
    shown = capsys.readouterr().out
    assert "--depth {quick,standard,deep}" in shown
    assert "--sides {full_picture,lean_to_line,mostly_our_side}" in shown


def test_breaking_flag_becomes_the_breaking_approval() -> None:
    import argparse

    from newsroom_worker.cli import SETTING_ARGS, _probe_settings

    for flag, value in (("wait", "queue"), ("follow", "follow_beat")):
        given = {"approval": "auto_after_checks", "breaking_approval": flag}
        args = argparse.Namespace(**{k: given.get(k) for k in SETTING_ARGS})
        settings = _probe_settings(args)
        assert settings is not None and settings.breaking_approval == value


def test_cadence_flags_become_settings() -> None:
    import argparse

    from newsroom_worker.cli import SETTING_ARGS, _probe_settings

    given = {"timezone": "Europe/London", "quiet_hours": "23:00 - 07:00",
             "fast_lane": True, "fast_lane_minutes": 30}  # fmt: skip
    args = argparse.Namespace(**{k: given.get(k) for k in SETTING_ARGS})
    settings = _probe_settings(args)
    assert settings is not None and settings.timezone == "Europe/London"
    assert settings.quiet_hours is not None
    assert (settings.quiet_hours.start, settings.quiet_hours.end) == ("23:00", "07:00")
    assert settings.fast_lane_minutes == 30


BAD_CADENCE = [({"quiet_hours": "2300-0700"}, "--quiet takes"),
               ({"timezone": " "}, "--timezone takes")]  # fmt: skip


@pytest.mark.parametrize(("given", "problem"), BAD_CADENCE)
def test_a_malformed_cadence_flag_is_one_plain_line(given: dict[str, str], problem: str) -> None:
    import argparse

    from newsroom_worker.cli import SETTING_ARGS, _probe_settings

    args = argparse.Namespace(**{k: given.get(k) for k in SETTING_ARGS})
    with pytest.raises(ValueError, match=problem):
        _probe_settings(args)
