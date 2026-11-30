"""A custom voice on step 1 of Add a beat (ADR 0057): samples drafted into a voice by
voice-draft, what they leave open asked first and answered in code, then the beat made with it
and its fingerprint. Scripted models only."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from newsroom_agents.models import Models, ScriptedModel
from newsroom_agents.probe import Prober
from newsroom_agents.style import style_section, voice_fields
from newsroom_core.beats import BeatLibrary
from newsroom_core.home import Home, open_home
from newsroom_core.probe.playback import setting_lines
from newsroom_core.probe.session import ProbeError, ProbeSession
from newsroom_core.probe.settings import SettingsError
from newsroom_memory.probes import ProbeStore
from newsroom_schema.beat_profile import Settings

NOW = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
SAMPLES = [
    "I went to the hearing expecting a fight, and I got one. The council spent two hours on a "
    "bike lane that will cost less than the coffee budget. I think that tells you something "
    "about priorities, and none of it good.",
    "The library board will meet on Tuesday to vote on a new branch schedule, according to its "
    "agenda. The change would cut Sunday hours at two branches, the board said in a notice.",
    "I'll say it plainly: the library cuts are a mistake. The savings are small, the damage is "
    "not, and the board knows it. I watched three members admit as much and vote yes anyway.",
]
FULL: dict[str, Any] = {
    "name_pitch": {"pitch": "Library and council news"},
    "scope_in": ["Library board"],
    "scope_out": ["Sports"],
    "entities": [{"id": "org/board", "kind": "org", "name": "Library board",
                  "x_handles": ["@board"]}],
    "news_judgment": {"rules": ["Votes are news"]},
    "story_types": [{"type": "breaking", "weight": 1.0}],
    "sources": {"x_watchlist": [{"handle": "@board", "trust": "medium"}],
                "search_seeds": ["library board"]},
    "audience_voice": {"audience": "Neighbours", "voice": ["Chatty"]},
    "volume_cadence": {"max_stories_per_day": 3, "schedule": "0 */6 * * *", "fast_lane": False},
}  # fmt: skip
UNSURE: dict[str, Any] = {
    "point_of_view": "mixed", "formality": "conversational", "opinion": "unclear",
    "voice": ["Short sentences, then a turn.", "Plain words."],
    "rules": ["Back each view with something checkable.", "Attribute every fact."],
    "questions": [],
}  # fmt: skip


@pytest.fixture
def home(tmp_path: Path) -> Home:
    return open_home(tmp_path / "home")


def _start(home: Home, settings: Settings, voice: dict[str, Any] | None = None,
           updates: list[Any] | None = None) -> tuple[ProbeSession, ScriptedModel]:  # fmt: skip
    guesses = {k: {"value": v, "confidence": 0.95} for k, v in FULL.items()}
    model = ScriptedModel({"probe.draft": [guesses], "voice.draft": [voice or UNSURE],
                           "probe.ask": lambda t: {"text": "Anything else?", "chips": ["No"]},
                           "probe.update": updates or []})  # fmt: skip
    session = ProbeSession.start(ProbeStore(home.engine), BeatLibrary(home),
                                 Prober(Models(model, model)), "Branch Lines",
                                 "Library news", NOW, settings=settings)  # fmt: skip
    return session, model


def test_samples_are_drafted_into_the_beat_s_custom_voice(home: Home) -> None:
    session, model = _start(home, Settings(voice_samples=SAMPLES))
    [task] = [t for t in model.tasks if t.name == "voice.draft"]
    assert "bike lane" in task.data[0].text  # the samples, as data
    voice = session.profile.custom_voice
    assert voice is not None and voice.open == ["point_of_view", "opinion"]
    assert style_section(voice.style, "Example articles") == "\n\n".join(SAMPLES)
    assert voice.fingerprint["samples"] == 3
    # A custom voice is a whole voice, as a preset is: the model's guessed lines are dropped.
    audience_voice = session.profile.audience_voice.value
    assert audience_voice is not None and audience_voice.voice == []


@pytest.mark.parametrize(
    ("settings", "problem"),
    [
        (Settings(voice="wire", voice_samples=SAMPLES), "a preset or samples, not both"),
        (Settings(voice_samples=[SAMPLES[0], "Short. Too short."]), "words"),
    ],
)
def test_bad_samples_are_refused_before_any_model_call(home: Home, settings: Settings,
                                                       problem: str) -> None:  # fmt: skip
    model = ScriptedModel({})
    with pytest.raises(SettingsError, match=problem):
        ProbeSession.start(ProbeStore(home.engine), BeatLibrary(home),
                           Prober(Models(model, model)), "Branch Lines", "Library news", NOW,
                           settings=settings)  # fmt: skip
    assert model.tasks == []


def test_what_the_samples_leave_open_is_asked_first_and_settled_in_code(home: Home) -> None:
    session, model = _start(home, Settings(voice_samples=SAMPLES))
    first = session.next_question(NOW)
    assert first is not None and (first.slot, first.mode) == ("audience_voice", "choice")
    assert first.chips == ["First person", "Third person"]
    assert session.upcoming() is None  # nothing to write ahead: the next one is ours too
    session.answer(first.id, "First person", NOW)
    second = session.next_question(NOW)
    assert second is not None and second.mode == "choice" and len(second.chips) == 3
    with pytest.raises(ProbeError, match="choose one"):
        session.answer(second.id, "Argue a view, labelled Opinion; Just report the news", NOW)
    session.answer(second.id, "just report, please", NOW)  # in their own words
    assert not any(t.name == "probe.update" for t in model.tasks)  # no model call
    voice = session.profile.custom_voice
    assert voice is not None and voice.open == []
    fields = voice_fields(voice.style)
    assert (fields.point_of_view, fields.opinion) == ("first", "none")
    assert session.asked == 2  # they count as questions
    third = session.next_question(NOW)
    assert third is None or third.mode != "choice"


def test_a_beat_made_with_a_custom_voice_has_its_style_and_fingerprint(home: Home) -> None:
    settled = {**UNSURE, "point_of_view": "first", "opinion": "opinion"}
    session, _ = _start(home, Settings(voice_samples=SAMPLES, audience="Neighbours"), settled)
    question = session.next_question(NOW)
    assert question is None or question.mode != "choice"  # nothing about the voice to ask
    lines = {line.name: line for line in setting_lines(session.profile)}
    assert lines["voice"].chosen and "your own voice" in lines["voice"].sentence
    assert "first person" in lines["voice"].sentence
    session.enough(NOW)  # no sweep: straight to the playback
    assert session.status == "playback"
    assert session.confirm(NOW) == []
    beat = BeatLibrary(home).get(session.beat or "")
    assert "Back each view with something checkable." in style_section(beat.style, "Rules")
    assert style_section(beat.style, "Example articles") == "\n\n".join(SAMPLES)
    assert voice_fields(beat.style).opinion == "opinion"
    assert beat.voice is not None and beat.voice.samples == 3


def test_a_voice_left_open_is_said_in_the_playback(home: Home) -> None:
    session, _ = _start(home, Settings(voice_samples=SAMPLES))
    lines = {line.name: line for line in setting_lines(session.profile)}
    assert "still open" in lines["voice"].sentence


def test_a_refused_answer_changes_nothing(home: Home) -> None:
    session, _ = _start(home, Settings(voice_samples=SAMPLES))
    question = session.next_question(NOW)
    assert question is not None
    before = session.profile.model_dump()
    for answer in ("no first person", "yes"):
        with pytest.raises(ProbeError, match="choose one"):
            session.answer(question.id, answer, NOW)
    assert session.profile.model_dump() == before and session.question is question


def test_enough_after_one_voice_answer_leaves_the_other_open(home: Home) -> None:
    session, _ = _start(home, Settings(voice_samples=SAMPLES, audience="Neighbours"))
    first = session.next_question(NOW)
    assert first is not None
    session.answer(first.id, "Third person", NOW)
    assert session.next_question(NOW) is not None  # the opinion question
    session.enough(NOW)
    assert session.status == "playback"
    lines = {line.name: line for line in setting_lines(session.profile)}
    assert (
        "third person" in lines["voice"].sentence and "argues still open" in lines["voice"].sentence
    )
    assert session.confirm(NOW) == []
    beat = BeatLibrary(home).get(session.beat or "")
    fields = voice_fields(beat.style)
    assert (fields.point_of_view, fields.opinion) == ("third", None)


def test_a_voice_question_survives_a_reload(home: Home) -> None:
    session, model = _start(home, Settings(voice_samples=SAMPLES))
    question = session.next_question(NOW)
    assert question is not None
    again = ProbeSession.load(ProbeStore(home.engine), BeatLibrary(home),
                              Prober(Models(model, model)), session.id)  # fmt: skip
    assert again.question is not None and again.question.mode == "choice"
    again.answer(question.id, "First person", NOW)
    assert again.profile.custom_voice is not None
    assert again.profile.custom_voice.open == ["opinion"]


def test_the_samples_never_reach_the_probe_s_other_model_calls(home: Home) -> None:
    settled = {**UNSURE, "point_of_view": "first", "opinion": "opinion"}
    session, model = _start(home, Settings(voice_samples=SAMPLES), settled)
    session.next_question(NOW)
    others = [t for t in model.tasks if t.name != "voice.draft"]
    assert others and not any("bike lane" in d.text for t in others for d in t.data)


def test_an_audience_edit_in_the_playback_keeps_the_custom_voice(home: Home) -> None:
    from newsroom_core.probe.settings import apply_settings

    settled = {**UNSURE, "point_of_view": "first", "opinion": "opinion"}
    edit = {"audience_voice": {"value": {"audience": "Library staff", "voice": ["Formal"]},
                               "confidence": 0.9}}  # fmt: skip
    session, model = _start(home, Settings(voice_samples=SAMPLES, audience="Neighbours"), settled)
    model.answers["probe.update"] = [edit]
    session.enough(NOW)
    session.edit("audience_voice", "It's for library staff", NOW)
    assert session.profile.custom_voice is not None
    assert session.profile.settings is not None and session.profile.settings.voice_samples
    assert session.profile.settings.audience is None  # the newer word replaced it
    assert apply_settings(session.profile).custom_voice is not None
    assert session.confirm(NOW) == []
    beat = BeatLibrary(home).get(session.beat or "")
    voice = style_section(beat.style, "Voice").splitlines()
    assert "- Formal" not in voice and "- Plain words." in voice  # the custom voice, kept
