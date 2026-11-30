"""The beat probe's question loop (docs/beat-probe.md steps 1-4, playback and confirm; ADR 0035):
draft, ask, update, stop, play back, edit, confirm into a beat. Scripted models only."""

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from newsroom_agents.models import ModelError, Models, ModelTask, ScriptedModel
from newsroom_agents.probe import Prober
from newsroom_core.beats import BeatLibrary
from newsroom_core.home import Home, open_home
from newsroom_core.probe.playback import describe
from newsroom_core.probe.profile import FUNNEL, MAX_QUESTIONS
from newsroom_core.probe.session import ProbeError, ProbeSession, UnknownProbe, mode_for
from newsroom_memory.probes import ProbeStore

NOW = datetime(2026, 11, 28, 10, 0, tzinfo=UTC)

# Everything a beat needs, as the model would say it: (value, confidence) per slot.
FULL: dict[str, Any] = {
    "name_pitch": {"pitch": "UFC news for hardcore fans"},
    "scope_in": ["UFC", "PFL"],
    "scope_out": ["Boxing"],
    "entities": [{"id": "org/ufc", "kind": "org", "name": "UFC", "x_handles": ["@ufc"]}],
    "news_judgment": {"rules": ["Results and signings are news"]},
    "story_types": [{"type": "breaking", "weight": 0.6}, {"type": "recap", "weight": 0.4}],
    "sources": {
        "x_watchlist": [{"handle": "@ufc", "trust": "medium"}],
        "search_seeds": ["UFC results"],
    },
    "audience_voice": {"audience": "Hardcore fans", "voice": ["Direct"]},
    "volume_cadence": {"max_stories_per_day": 6, "schedule": "0 */3 * * *", "fast_lane": True},
}


def _guesses(confidence: float, **values: Any) -> dict[str, Any]:
    return {k: {"value": v, "confidence": confidence} for k, v in values.items()}


def _question(task: ModelTask) -> dict[str, Any]:
    slot = task.request.split("Slot to ask about: ")[1].split(" ")[0]
    return {"text": f"About {slot}?", "chips": ["Yes", "No"]}


@pytest.fixture
def home(tmp_path: Path) -> Home:
    return open_home(tmp_path / "home")


Start = Callable[..., tuple[ProbeSession, ScriptedModel]]


@pytest.fixture
def start(home: Home) -> Start:
    def make(
        draft: dict[str, Any],
        updates: Any = (),
        name: str = "Cage Notes",
        description: str = "UFC news",
    ) -> tuple[ProbeSession, ScriptedModel]:
        answers: dict[str, Any] = {"probe.draft": [draft], "probe.ask": _question}
        answers["probe.update"] = updates if callable(updates) else list(updates)
        model = ScriptedModel(answers)
        session = ProbeSession.start(
            ProbeStore(home.engine),
            BeatLibrary(home),
            Prober(Models(model, model)),
            name,
            description,
            NOW,
        )
        return session, model

    return make


def _reload(session: ProbeSession, home: Home, model: ScriptedModel) -> ProbeSession:
    return ProbeSession.load(
        ProbeStore(home.engine), BeatLibrary(home), Prober(Models(model, model)), session.id
    )


def test_a_rich_description_leaves_nothing_to_ask(start: Start, home: Home) -> None:
    session, model = start(_guesses(0.9, **FULL))
    assert (session.status, session.id[:3]) == ("asking", "pr_")
    assert session.next_question(NOW) is None
    assert session.status == "playback"
    assert [t.name for t in model.tasks] == ["probe.draft"]
    assert _reload(session, home, model).status == "playback"


def test_questions_go_to_the_least_settled_slot_and_answers_fill_it(start: Start) -> None:
    sure = {k: v for k, v in FULL.items() if k != "scope_out"}
    update = _guesses(0.9, scope_out=["Boxing", "Betting"])
    session, _ = start(_guesses(0.9, **sure), [update])
    question = session.next_question(NOW)
    assert question is not None and (question.id, question.slot, question.mode) == (
        "q1",
        "scope_out",
        "open",
    )
    assert session.next_question(NOW) == question  # the open question, not a new one
    session.answer("q1", "  Boxing and betting are out  ", NOW)
    assert session.profile.scope_out.value == ["Boxing", "Betting"]
    assert session.profile.scope_out.state == "asked"
    assert session.questions[0].answer == "Boxing and betting are out"
    assert session.next_question(NOW) is None and session.status == "playback"
    assert session.asked == 1


def test_the_mode_is_chosen_in_code(start: Start) -> None:
    session, _ = start(_guesses(0.9, **FULL))
    profile = session.profile
    profile.scope_in.confidence = 0.2
    assert mode_for(profile, "scope_in") == "open"
    profile.scope_in.confidence = 0.5
    assert mode_for(profile, "scope_in") == "confirm"
    profile.scope_in.confidence = 0.8
    assert mode_for(profile, "scope_in") == "edge_case"
    assert mode_for(profile, "editorial_line") == "open"  # empty


def test_a_slot_is_asked_about_twice_at_most(start: Start) -> None:
    sure = {k: v for k, v in FULL.items() if k != "scope_out"}
    unsure = _guesses(0.4, scope_out=["Boxing"])
    session, _ = start(_guesses(0.9, **sure), [unsure, unsure])
    first = session.next_question(NOW)
    assert first is not None and first.slot == "scope_out"
    session.answer(first.id, "not sure", NOW)
    second = session.next_question(NOW)
    assert second is not None and (second.slot, second.mode) == ("scope_out", "confirm")
    session.answer(second.id, "still not sure", NOW)
    # Asked out: the playback shows its low confidence, for the owner to fix there.
    assert session.next_question(NOW) is None and session.status == "playback"


def test_a_tapped_or_edited_quick_reply_never_vouches_for_a_source(home: Home) -> None:
    unsure = {k: v for k, v in FULL.items() if k != "sources"}
    trusted = {
        "sources": {
            "value": {"x_watchlist": [{"handle": "@ufc", "trust": "high"}]},
            "confidence": 0.9,
        }
    }
    model = ScriptedModel(
        {
            "probe.draft": [_guesses(0.9, **unsure)] * 2,
            "probe.ask": [{"text": "Whose posts do you trust?", "chips": ["@ufc", "Nobody yet"]}]
            * 2,
            "probe.update": [trusted, trusted],
        }
    )
    # A tapped chip, or a chip the owner edited, is still the model's handle: it never
    # vouches. (The owner confirms it by typing it in the playback edit.)
    for reply, expected in (("@UFC", ("medium", None)), ("@ufc, I trust them", ("medium", None))):
        session = ProbeSession.start(
            ProbeStore(home.engine),
            BeatLibrary(home),
            Prober(Models(model, model)),
            "Cage Notes",
            "",
            NOW,
        )
        question = session.next_question(NOW)
        assert question is not None and question.slot == "sources"
        session.answer(question.id, reply, NOW)
        sources = session.profile.sources.value
        assert sources and sources.x_watchlist
        [ufc] = sources.x_watchlist
        assert (ufc.trust, ufc.confirmed_by) == expected, reply


def test_answering_the_last_question_again_changes_nothing(start: Start) -> None:
    sure = {k: v for k, v in FULL.items() if k != "scope_out"}
    session, model = start(_guesses(0.9, **sure), [_guesses(0.9, scope_out=["Boxing"])])
    question = session.next_question(NOW)
    assert question is not None
    session.answer(question.id, "Boxing", NOW)
    session.answer(question.id, "Boxing", NOW)  # a retry: no second update
    assert [t.name for t in model.tasks].count("probe.update") == 1
    with pytest.raises(ProbeError):
        session.answer(question.id, "Something else", NOW)


def test_the_probe_stops_after_the_question_cap(start: Start) -> None:
    session, _ = start(_guesses(0.9, name_pitch=FULL["name_pitch"]), lambda task: {})
    for _ in range(MAX_QUESTIONS):
        question = session.next_question(NOW)
        assert question is not None
        session.answer(question.id, "pass", NOW)
    assert session.next_question(NOW) is None and session.status == "playback"
    assert session.asked == MAX_QUESTIONS


def test_enough_drops_the_open_question_and_plays_back(start: Start, home: Home) -> None:
    session, model = start(_guesses(0.9, name_pitch=FULL["name_pitch"]))
    assert session.next_question(NOW) is not None
    session.enough(NOW)
    assert session.status == "playback" and session.question is None and session.questions == []
    with pytest.raises(ProbeError, match="isn't asking"):
        session.answer("q1", "late", NOW)
    assert _reload(session, home, model).status == "playback"


def test_answers_must_match_the_open_question(start: Start) -> None:
    session, _ = start(_guesses(0.9, name_pitch=FULL["name_pitch"]))
    session.next_question(NOW)
    with pytest.raises(ProbeError, match="q9"):
        session.answer("q9", "x", NOW)
    with pytest.raises(ProbeError, match="empty"):
        session.answer("q1", "   ", NOW)


def test_a_model_error_changes_nothing(start: Start, home: Home) -> None:
    session, model = start(_guesses(0.9, name_pitch=FULL["name_pitch"]), [])
    question = session.next_question(NOW)
    assert question is not None
    with pytest.raises(ModelError):
        session.answer(question.id, "UFC only", NOW)
    again = _reload(session, home, model)
    assert again.question == question and again.questions[0].answer is None


def test_edits_in_the_playback_confirm_the_slot(start: Start) -> None:
    edit = _guesses(0.5, scope_out=["Boxing", "Kickboxing"])
    session, _ = start(_guesses(0.9, **FULL), [edit])
    with pytest.raises(ProbeError, match="playback"):
        session.edit("scope_out", "x", NOW)
    session.enough(NOW)
    session.edit("scope_out", "No boxing or kickboxing", NOW)
    assert session.profile.scope_out.value == ["Boxing", "Kickboxing"]
    assert session.profile.scope_out.state == "confirmed"
    assert (session.profile.scope_out.evidence or [])[-1].ref == "edit-1"
    with pytest.raises(ProbeError, match="nope"):
        session.edit("nope", "x", NOW)


def test_confirm_saves_the_beat(start: Start, home: Home) -> None:
    session, model = start(_guesses(0.9, **FULL))
    session.next_question(NOW)
    assert session.confirm(NOW) == []
    assert (session.status, session.beat) == ("confirmed", "cage-notes")
    assert all(getattr(session.profile, s).state == "confirmed" for s in FULL)
    pack = BeatLibrary(home).get("cage-notes")
    assert pack.beat.approval == "queue"
    stored = _reload(session, home, model)
    assert (stored.status, stored.beat) == ("confirmed", "cage-notes")
    with pytest.raises(ProbeError, match="confirmed"):
        stored.confirm(NOW)


def test_confirm_reports_problems_and_stays_in_playback(start: Start, home: Home) -> None:
    thin = {k: v for k, v in FULL.items() if k != "audience_voice"}
    session, model = start(_guesses(0.9, **thin))
    session.enough(NOW)
    problems = session.confirm(NOW)
    assert problems == ["audience_voice: required slot is empty"]
    assert session.status == "playback" and session.problems == problems
    assert session.profile.scope_in.state == "inferred"  # nothing was confirmed
    assert BeatLibrary(home).slugs() == []
    assert _reload(session, home, model).status == "playback"


def test_the_slug_never_clashes_with_a_beat(start: Start, home: Home) -> None:
    first, _ = start(_guesses(0.9, **FULL))
    first.enough(NOW)
    assert first.confirm(NOW) == []
    second, _ = start(_guesses(0.9, **FULL))
    value = second.profile.name_pitch.value
    assert value is not None and value.slug == "cage-notes-2"


def test_unknown_probes(home: Home) -> None:
    model = ScriptedModel({})
    with pytest.raises(UnknownProbe):
        ProbeSession.load(
            ProbeStore(home.engine), BeatLibrary(home), Prober(Models(model, model)), "pr_nope"
        )


def test_the_playback_is_plain_sentences_from_the_values(start: Start) -> None:
    session, _ = start(_guesses(0.9, **FULL))
    lines = {line.slot: line for line in describe(session.profile)}
    assert list(lines) == list(FUNNEL)  # every slot, broad to narrow
    assert lines["scope_in"].sentences == ("It covers UFC and PFL.",)
    assert lines["scope_out"].sentences == ("It leaves out Boxing.",)
    assert lines["volume_cadence"].sentences == (
        "Up to 6 stories a day, with a full sweep every 3 hours.",
        "A fast lane checks for breaking news between sweeps.",
    )
    assert lines["editorial_line"].sentences == ("No editorial line: stories stay neutral.",)
    assert (lines["scope_in"].required, lines["fact_source"].required) == (True, False)
    assert (lines["editorial_line"].state, lines["scope_in"].state) == ("empty", "inferred")
    sources = " ".join(lines["sources"].sentences)
    assert "@ufc" in sources and "medium trust" in sources and "unverified" in sources


def test_the_next_question_can_be_written_while_the_owner_answers(start: Start) -> None:
    sure = {k: v for k, v in FULL.items() if k not in ("scope_out", "audience_voice")}
    session, model = start(_guesses(0.9, **sure), [_guesses(0.9, scope_out=["Boxing"])])
    first = session.next_question(NOW)
    assert first is not None and first.slot == "scope_out"
    # Written ahead: the slot that comes next once this one is settled.
    upcoming = session.upcoming()
    assert upcoming == ("audience_voice", "open")
    from newsroom_agents.probe import AskedQuestion

    written = AskedQuestion("Who reads it?", ("Fans", "Insiders"))
    offered: list[tuple[str, str]] = []

    def ready(slot: str, mode: str) -> AskedQuestion | None:
        offered.append((slot, mode))
        return written if (slot, mode) == upcoming else None

    session.answer(first.id, "Boxing", NOW)
    asks = [t.name for t in model.tasks].count("probe.ask")
    second = session.next_question(NOW, ready=ready)
    assert second is not None and second.text == "Who reads it?" and second.slot == "audience_voice"
    assert [t.name for t in model.tasks].count("probe.ask") == asks  # no model call for it


def test_a_ready_question_that_no_longer_fits_is_not_used(start: Start) -> None:
    sure = {k: v for k, v in FULL.items() if k not in ("scope_out", "audience_voice")}
    session, _ = start(_guesses(0.9, **sure), [_guesses(0.9, scope_out=["Boxing"])])
    first = session.next_question(NOW)
    assert first is not None
    session.answer(first.id, "Boxing", NOW)

    second = session.next_question(
        NOW,
        ready=lambda slot, mode: None,  # the guess was for another slot: ask afresh
    )
    assert second is not None and second.text == "About audience_voice?"


def test_settings_on_step_1_are_the_owners_and_survive_the_models_updates(home: Home) -> None:
    """ADR 0052: chosen slots are never asked, and a model update never undoes the owner's
    fields (the playback edit is tested in test_probe_settings)."""
    from newsroom_schema.beat_profile import Settings

    model = ScriptedModel({"probe.draft": [_guesses(0.5, **FULL)], "probe.ask": _question,
                           "probe.update": [_guesses(0.9, volume_cadence={
                               "max_stories_per_day": 2, "schedule": "0 * * * *",
                               "fast_lane": True})]})  # fmt: skip
    settings = Settings(editorial_line="Fighter-first", max_stories_per_day=12, approval="queue")
    session = ProbeSession.start(ProbeStore(home.engine), BeatLibrary(home),
                                 Prober(Models(model, model)), "Cage Notes", "UFC news", NOW,
                                 settings=settings)  # fmt: skip
    assert session.profile.editorial_line.state == "confirmed"
    question = session.next_question()
    assert question is not None and question.slot != "editorial_line"
    session.answer(question.id, "Yes", NOW)
    cadence = session.profile.volume_cadence.value
    assert cadence is not None and cadence.max_stories_per_day == 12  # the owner's, kept
