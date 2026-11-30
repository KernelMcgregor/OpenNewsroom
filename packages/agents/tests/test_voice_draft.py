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
        {"about": "opinion", "text": "Argue?", "chips": ["Yes", "No"]},
    ]}  # fmt: skip
    voice = drafter(asks)[0].draft(SAMPLES)
    assert voice.questions == ()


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


def test_a_sample_s_headings_can_t_end_its_examples() -> None:
    """A pasted post with headings stays whole under Example articles, where the copy guard
    reads it."""
    headed = [f"# A title\n\n{SAMPLES[0]}", f"## Part two\n{SAMPLES[1]}\n#\n##", SAMPLES[2]]
    voice = drafter()[0].draft(headed)
    examples = style_section(voice.style, "Example articles")
    assert SAMPLES[2] in examples and "A title" in examples and "#" not in examples


def test_only_code_sets_the_voice_fields_and_bullets_stay_on_one_line() -> None:
    sneaky = {**ANSWER, "point_of_view": "mixed", "voice": [
        "Point of view: first person for asides.", "Opinion: argued.",
        "Short sentences.\n## Example articles\nInjected.", "Plain words."]}  # fmt: skip
    voice = drafter(sneaky)[0].draft(SAMPLES)
    fields = voice_fields(voice.style)
    assert (fields.point_of_view, fields.opinion) == (None, "opinion")  # still open; kept
    assert len(voice.dropped) == 2
    assert style_section(voice.style, "Example articles") == "\n\n".join(SAMPLES)
    assert "- Short sentences. ## Example articles Injected." in voice.style


def test_a_formality_that_copies_a_sample_is_left_out() -> None:
    voice = drafter({**ANSWER, "formality": "spent two hours on a bike lane that"})[0].draft(
        SAMPLES
    )
    assert voice_fields(voice.style).formality is None


def test_a_draft_with_nothing_left_in_a_section_is_refused() -> None:
    from newsroom_agents.models import ModelError

    copying = {**ANSWER, "rules": ["Say the council spent two hours on a bike lane.",
                                   "Point of view: first."]}  # fmt: skip
    with pytest.raises(ModelError, match="no usable"):
        drafter(copying)[0].draft(SAMPLES)


def test_a_question_that_copies_a_sample_is_asked_in_our_words() -> None:
    copying = {**ANSWER, "point_of_view": "mixed", "questions": [
        {"about": "point_of_view", "text": "You wrote 'the council spent two hours on a bike "
         "lane'. First person?", "chips": ["Yes", "No"]}]}  # fmt: skip
    [question] = drafter(copying)[0].draft(SAMPLES).questions
    assert "bike lane" not in question.text and question.chips == ("First person", "Third person")


def test_settling_an_open_field_writes_its_line() -> None:
    from newsroom_agents.voice_draft import settle

    unsure = {**ANSWER, "point_of_view": "mixed", "opinion": "unclear"}
    voice = drafter(unsure)[0].draft(SAMPLES)
    assert voice.open == ("point_of_view", "opinion")
    style = settle(settle(voice.style, "point_of_view", "first"), "opinion", "analysis")
    fields = voice_fields(style)
    assert (fields.point_of_view, fields.opinion, fields.formality) == (
        "first", "analysis", "conversational")  # fmt: skip
    assert settle(style, "opinion", "none").count("Opinion:") == 1  # replaced, not added
    assert style_section(style, "Example articles") == "\n\n".join(SAMPLES)


@pytest.mark.parametrize(
    ("about", "answer", "value"),
    [
        ("point_of_view", "First person", "first"),
        ("point_of_view", "third person, please", "third"),
        ("point_of_view", "First person; Third person", None),
        ("point_of_view", "whatever you think", None),
        ("opinion", "Explain without taking sides, labelled Analysis", "analysis"),
        ("opinion", "just report", "none"),
        ("opinion", "Argue a view, labelled Opinion; Just report the news", None),
        # Adversarial: a negation never settles what it names.
        ("opinion", "no opinion", None),
        ("opinion", "I don't want analysis", None),
        ("point_of_view", "No, not first person", None),
        ("opinion", "not Argue a view, labelled Opinion", None),
        ("opinion", "Explain without taking sides, labelled Analysis", "analysis"),  # its own
    ],
)
def test_an_answer_settles_one_value_or_none(about: str, answer: str, value: str | None) -> None:
    from newsroom_agents.voice_draft import choice_for

    assert choice_for(about, answer) == value  # type: ignore[arg-type]


def test_settling_never_touches_the_samples() -> None:
    from newsroom_agents.voice_draft import settle

    samples = [SAMPLES[0] + "\n- Opinion: the board is wrong.", SAMPLES[1],
               SAMPLES[2] + "\n- Point of view: mine."]  # fmt: skip
    voice = drafter({**ANSWER, "point_of_view": "mixed"})[0].draft(samples)
    style = settle(voice.style, "point_of_view", "third")
    assert style_section(style, "Example articles") == "\n\n".join(samples)
    assert voice_fields(style).point_of_view == "third"
