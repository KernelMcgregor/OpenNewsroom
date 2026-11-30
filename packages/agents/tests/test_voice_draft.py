"""voice-draft (docs/beat-settings.md, ADR 0056): a custom voice drafted from the owner's
samples, which reach the model only as data, with code holding what comes back."""

from typing import Any

import pytest

from newsroom_agents.models import ScriptedModel
from newsroom_agents.prompts import load_prompt
from newsroom_agents.style import style_section, voice_fields
from newsroom_agents.voice_draft import (
    MAX_QUESTIONS,
    VoiceDrafter,
    VoiceDraftError,
    check_samples,
)

SAMPLES = [
    "I went to the hearing expecting a fight, and I got one. The council spent two hours on a "
    "bike lane that will cost less than the coffee budget. I think that tells you something "
    "about priorities, and none of it good.",
    "Here's my problem with the plan. Nobody asked the people who ride the 14 every morning. "
    "I did. They want the bus on time, not a consultant's report about why it can't be.",
    "I'll say it plainly: the library cuts are a mistake. The savings are small, the damage is "
    "not, and the board knows it. I watched three members admit as much and vote yes anyway.",
]

ANSWER: dict[str, Any] = {
    "point_of_view": "first",
    "formality": "conversational",
    "opinion": "opinion",
    "voice": ["Argues a view in the first person, plainly.", "Short sentences, then a turn."],
    "rules": ["State the view early.", "Back each view with something checkable."],
    "questions": [],
}


def drafter(answer: dict[str, Any] | None = None) -> tuple[VoiceDrafter, ScriptedModel]:
    model = ScriptedModel({"voice.draft": [answer or ANSWER]})
    return VoiceDrafter(model, load_prompt("voice-draft")), model


def test_a_voice_is_drafted_with_the_samples_as_its_examples() -> None:
    d, model = drafter()
    voice = d.draft(SAMPLES)
    fields = voice_fields(voice.style)
    assert (fields.point_of_view, fields.opinion, fields.formality) == (
        "first", "opinion", "conversational")  # fmt: skip
    assert "State the view early." in style_section(voice.style, "Rules")
    assert style_section(voice.style, "Example articles") == "\n\n".join(SAMPLES)
    assert voice.fingerprint.samples == 3 and voice.questions == ()
    # The samples reach the model only as data, never in its instructions.
    [task] = model.tasks
    assert [d.id for d in task.data] == ["samples", "fingerprint"]
    assert "bike lane" not in task.system and "bike lane" not in task.request


def test_a_bullet_that_copies_a_sample_is_dropped() -> None:
    copying = {**ANSWER, "rules": ["State the view early.",
               "Say the council spent two hours on a bike lane."]}  # fmt: skip
    voice = drafter(copying)[0].draft(SAMPLES)
    assert "bike lane" not in style_section(voice.style, "Rules")
    assert voice.dropped == ("Say the council spent two hours on a bike lane.",)


def test_what_the_samples_leave_open_is_asked_and_left_out() -> None:
    """A mixed point of view or an unclear stance isn't guessed: the line is left out, and
    there's a question about it, even if the model didn't ask one."""
    unsure = {**ANSWER, "point_of_view": "mixed", "opinion": "unclear", "questions": [
        {"about": "other", "text": "Should stories use headlines in sentence case?",
         "chips": ["Yes", "No"]},
        {"about": "point_of_view", "text": "Some samples say 'I'. Should stories?",
         "chips": ["Yes, first person", "No, third person"]},
    ]}  # fmt: skip
    voice = drafter(unsure)[0].draft(SAMPLES)
    fields = voice_fields(voice.style)
    assert (fields.point_of_view, fields.opinion) == (None, None)
    assert len(voice.questions) == MAX_QUESTIONS == 2
    assert [q.about for q in voice.questions] == ["point_of_view", "opinion"]
    assert voice.questions[0].text == "Some samples say 'I'. Should stories?"  # the model's own
    assert voice.questions[1].chips  # one code wrote, with choices


def test_settled_fields_are_never_asked_about() -> None:
    asks = {**ANSWER, "questions": [
        {"about": "point_of_view", "text": "First person?", "chips": ["Yes", "No"]},
        {"about": "formality", "text": "How formal should stories be?", "chips": ["Formal"]},
    ]}  # fmt: skip
    voice = drafter(asks)[0].draft(SAMPLES)
    assert [q.about for q in voice.questions] == ["formality"]


@pytest.mark.parametrize(
    ("samples", "problem"),
    [
        ([SAMPLES[0]], "2 to 5 samples"),
        ([*SAMPLES, *SAMPLES], "2 to 5 samples"),
        ([SAMPLES[0], "  "], "empty"),
        ([SAMPLES[0], " ".join(["word"] * 900)], "800 words"),
        (["Too short.", "Also short."], "words"),
    ],
)
def test_samples_are_checked_before_any_model_call(samples: list[str], problem: str) -> None:
    d, model = drafter()
    with pytest.raises(VoiceDraftError, match=problem):
        d.draft(samples)
    assert model.tasks == []


def test_check_samples_trims_them() -> None:
    assert check_samples([f"  {SAMPLES[0]}\n", SAMPLES[1]]) == SAMPLES[:2]
