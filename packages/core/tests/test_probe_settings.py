"""The owner's step-1 settings (ADR 0052): confirmed where they cover a slot, kept over every
model update, and the only way approval, publishing, auto-write and humanize change."""

import importlib.util
from pathlib import Path
from typing import Any

import pytest

from newsroom_core.probe.generate import pack_from_profile
from newsroom_core.probe.playback import describe, setting_lines
from newsroom_core.probe.profile import next_slot
from newsroom_core.probe.settings import NEUTRAL, SettingsError, apply_settings
from newsroom_schema.beat_profile import Settings


def _generate_cases() -> Any:
    path = Path(__file__).with_name("test_probe_generate.py")
    spec = importlib.util.spec_from_file_location("probe_generate_cases", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


G = _generate_cases()


def test_a_setting_that_covers_a_slot_confirms_it_and_its_never_asked() -> None:
    profile = apply_settings(G._mma(), Settings(editorial_line="Fighter-first coverage",
                                                single_source_briefs=True))  # fmt: skip
    assert profile.editorial_line.state == "confirmed" and profile.editorial_line.confidence == 1
    assert profile.editorial_line.value == "Fighter-first coverage"
    assert (profile.editorial_line.evidence or [])[-1].kind == "setting"
    assert profile.thin_sourcing.value.single_source_briefs is True  # type: ignore[union-attr]
    assert next_slot(profile, 0) not in ("editorial_line", "thin_sourcing")


def test_neutral_is_a_line_the_owner_can_choose() -> None:
    profile = apply_settings(G._mma(), Settings(editorial_line="  "))
    assert profile.editorial_line.state == "confirmed" and profile.editorial_line.value == NEUTRAL


def test_part_of_a_slot_keeps_the_owners_fields_and_leaves_the_rest_open() -> None:
    profile = apply_settings(G._mma(), Settings(max_stories_per_day=12))
    cadence = profile.volume_cadence
    assert cadence.state != "confirmed" and cadence.value.max_stories_per_day == 12  # type: ignore[union-attr]
    full = apply_settings(G._mma(), Settings(max_stories_per_day=12, schedule="0 */6 * * *",
                                             fast_lane=False))  # fmt: skip
    assert full.volume_cadence.state == "confirmed"


def test_an_audience_with_a_preset_voice_settles_the_slot() -> None:
    alone = apply_settings(G._mma(), Settings(audience="New fans"))
    assert alone.audience_voice.state != "confirmed"
    assert alone.audience_voice.value.audience == "New fans"  # type: ignore[union-attr]
    both = apply_settings(G._mma(), Settings(audience="New fans", voice="wire"))
    assert both.audience_voice.state == "confirmed"


@pytest.mark.parametrize(("settings", "problem"),
                         [(Settings(voice="pirate"), "no preset 'pirate'"),
                          (Settings(audience="   "), "audience"),
                          (Settings(schedule="every day"), "schedule")])  # fmt: skip
def test_a_bad_setting_is_refused(settings: Settings, problem: str) -> None:
    with pytest.raises(SettingsError, match=problem):
        apply_settings(G._mma(), settings)


def test_the_beat_is_made_from_the_settings() -> None:
    settings = Settings(voice="columnist", approval="auto_after_checks", auto_write=False,
                        humanize=False, publish=["site_markdown", "webhook"])  # fmt: skip
    content = pack_from_profile(apply_settings(G._mma(), settings))
    beat = content.beat
    assert beat["approval"] == "auto_after_checks" and beat["publish"] == [
        "site_markdown",
        "webhook",
    ]
    assert beat["writing"] == {"auto_write": False, "humanize": False}
    assert "Point of view: first person" in content.style  # the Columnist preset's voice
    assert "## Example articles" in content.style and "## Audience" in content.style


def test_without_settings_the_safe_defaults_stand() -> None:
    content = pack_from_profile(G._mma())
    assert content.beat["approval"] == "queue" and content.beat["publish"] == ["site_markdown"]
    assert "writing" not in content.beat
    lines = {line.name: line for line in setting_lines(G._mma())}
    assert not any(line.chosen for line in lines.values())
    assert lines["approval"].sentence == "Every story waits for your approval."


def test_the_playback_says_each_setting_in_plain_words() -> None:
    profile = apply_settings(G._mma(), Settings(voice="columnist", auto_write=False,
                                                approval="auto_after_checks"))  # fmt: skip
    lines = {line.name: line for line in setting_lines(profile)}
    assert lines["voice"].sentence == (
        "Stories are written in the Columnist voice (first person, labelled Opinion)."
    )
    assert lines["voice"].chosen and lines["auto_write"].chosen and not lines["humanize"].chosen
    assert "wait for you" in lines["auto_write"].sentence
    assert "publish on their own" in lines["approval"].sentence
    assert [line.slot for line in describe(profile)]  # slots still described


def test_a_playback_edit_replaces_the_setting_it_covers() -> None:
    from newsroom_core.probe.session import _without_settings_for

    profile = apply_settings(G._mma(), Settings(editorial_line="Fighter-first", auto_write=False))
    edited = _without_settings_for(profile, "editorial_line")
    assert edited.settings is not None and edited.settings.editorial_line is None
    assert edited.settings.auto_write is False  # other settings stay


def test_a_preset_voice_is_said_once_and_an_audience_edit_keeps_it() -> None:
    from newsroom_core.probe.session import _without_settings_for

    profile = apply_settings(G._mma(), Settings(voice="columnist", audience="New fans"))
    assert profile.audience_voice.value is not None and profile.audience_voice.value.voice == []
    [voice_line] = [line for line in describe(profile) if line.slot == "audience_voice"]
    assert "Voice: the Columnist preset." in voice_line.sentences
    edited = _without_settings_for(profile, "audience_voice")
    assert edited.settings is not None and edited.settings.voice == "columnist"
    assert edited.settings.audience is None


def test_the_owners_part_of_a_slot_carries_setting_evidence() -> None:
    profile = apply_settings(G._mma(), Settings(max_stories_per_day=12))
    assert any(e.kind == "setting" for e in profile.volume_cadence.evidence or [])


def test_settings_never_reach_the_model() -> None:
    from newsroom_agents.probe import _profile_data

    profile = apply_settings(G._mma(), Settings(approval="auto_after_checks"))
    assert "auto_after_checks" not in _profile_data(profile)


def test_research_depth_and_sides_are_the_owners_and_said_back() -> None:
    """ADR 0063: never inferred; on step 1 they go into beat.yaml's research block."""
    assert "research" not in pack_from_profile(G._mma()).beat
    plain = {line.name: line for line in setting_lines(G._mma())}["research"]
    assert not plain.chosen and "may get one search for a second" in plain.sentence
    profile = apply_settings(G._mma(), Settings(research_depth="deep",
                                                research_perspectives="lean_to_line"))  # fmt: skip
    beat = pack_from_profile(profile).beat
    assert beat["research"] == {"depth": "deep", "perspectives": "lean_to_line"}
    line = {line.name: line for line in setting_lines(profile)}["research"]
    assert line.chosen and "editorial line cares about first" in line.sentence
    quick = apply_settings(G._mma(), Settings(research_depth="quick"))
    assert pack_from_profile(quick).beat["research"] == {"depth": "quick"}
    said = {line.name: line for line in setting_lines(quick)}["research"].sentence
    assert "no extra searching" in said
    ours = apply_settings(G._mma(), Settings(research_depth="deep",
                                             research_perspectives="mostly_our_side"))  # fmt: skip
    said = {line.name: line for line in setting_lines(ours)}["research"].sentence
    assert "mostly the sides the editorial line cares about" in said


@pytest.mark.parametrize("depth", [None, "quick", "standard"])
def test_sides_without_deep_are_refused(depth: str | None) -> None:
    with pytest.raises(SettingsError, match="only with research depth deep"):
        apply_settings(G._mma(), Settings(research_depth=depth,  # type: ignore[arg-type]
                                          research_perspectives="lean_to_line"))  # fmt: skip


def test_breaking_approval_is_the_owners_and_said_back() -> None:
    """ADR 0064: breaking stories wait by default; only the owner lets them follow the gate."""
    gated = apply_settings(G._mma(), Settings(approval="auto_after_checks"))
    assert "breaking" not in pack_from_profile(gated).beat
    line = {line.name: line for line in setting_lines(gated)}["approval"]
    assert "and every breaking story" in line.sentence
    follow = apply_settings(G._mma(), Settings(approval="auto_after_checks",
                                               breaking_approval="follow_beat"))  # fmt: skip
    assert pack_from_profile(follow).beat["breaking"] == {"approval": "follow_beat"}
    line = {line.name: line for line in setting_lines(follow)}["approval"]
    assert "breaking ones too" in line.sentence and line.chosen


def test_following_the_beat_without_the_gate_is_refused() -> None:
    with pytest.raises(SettingsError, match="only with approval auto_after_checks"):
        apply_settings(G._mma(), Settings(breaking_approval="follow_beat"))


def test_the_cadence_is_the_owners_and_said_back() -> None:
    """ADR 0066: time zone, quiet hours and the fast-lane interval, never inferred."""
    plain = {line.name: line for line in setting_lines(G._mma())}["cadence"]
    assert not plain.chosen and plain.sentence == "Sweeps follow UTC time."
    quiet = {"start": "23:00", "end": "07:00"}
    chosen = Settings.model_validate({"timezone": "Europe/London", "fast_lane": True,
                                      "fast_lane_minutes": 5, "quiet_hours": quiet})  # fmt: skip
    profile = apply_settings(G._mma(), chosen)
    beat = pack_from_profile(profile).beat
    assert beat["timezone"] == "Europe/London" and beat["fast_lane_minutes"] == 5
    assert beat["quiet_hours"] == {"start": "23:00", "end": "07:00"}
    line = {line.name: line for line in setting_lines(profile)}["cadence"]
    assert line.chosen and line.sentence == ("Sweeps follow Europe/London time; none run from "
                                             "23:00 to 07:00; the fast lane checks every 5 "
                                             "minutes.")  # fmt: skip


@pytest.mark.parametrize(
    ("given", "problem"),
    [
        ({"timezone": "Mars/Olympus"}, "timezone"),
        ({"quiet_hours": {"start": "07:00", "end": "07:00"}}, "quiet_hours"),
        ({"fast_lane": False, "fast_lane_minutes": 5}, "turn the fast lane on"),
        ({"fast_lane_minutes": 5}, "turn the fast lane on"),
    ],
)
def test_a_bad_cadence_setting_is_refused(given: dict[str, object], problem: str) -> None:
    with pytest.raises(SettingsError, match=problem):
        apply_settings(G._mma(), Settings.model_validate(given))


def test_a_cadence_edit_drops_the_interval_with_the_fast_lane() -> None:
    """The owner's newer word on the cadence slot replaces the interval too (ADR 0066): never an
    interval said or written for a lane that may not run."""
    from newsroom_core.probe.session import _without_settings_for

    chosen = Settings(fast_lane=True, fast_lane_minutes=5)
    edited = _without_settings_for(apply_settings(G._mma(), chosen), "volume_cadence")
    assert edited.settings is not None and edited.settings.fast_lane_minutes is None
    off = apply_settings(G._mma(), chosen)
    assert off.volume_cadence.value is not None
    off.volume_cadence.value.fast_lane = False  # as a model update could leave it
    line = {line.name: line for line in setting_lines(off)}["cadence"]
    assert "fast lane" not in line.sentence
    assert "fast_lane_minutes" not in pack_from_profile(off).beat
