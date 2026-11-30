"""voice-draft: a custom voice drafted from writing the owner likes (docs/beat-settings.md;
ADR 0056).

The owner pastes two to five samples. Code checks and measures them (the voice fingerprint,
ADR 0054); the model gets them only as data and describes the voice: its point of view,
formality and stance on opinion, how it sounds, and the rules that keep a writer in it. The
samples themselves become the voice's example articles. Code holds what comes back:
- a bullet that copies six words from a sample is dropped (the copy guard, ADR 0055), since the
  writer reads these sections as instructions, and so is one that would set a voice field
  (`Point of view:`, `Formality:`, `Opinion:`): only code writes those lines;
- every bullet is one line, and a sample's heading marks are taken out, so nothing the model
  or a sample says can open or close a section of the style;
- a point of view or stance the samples leave open is never guessed: its line is left out, and
  there's one question about it (the model's, or one written here), so at most two in all; a
  question about anything else is dropped.
"""

import re
from dataclasses import dataclass
from typing import Any, Literal

from newsroom_agents.copying import copied
from newsroom_agents.fingerprint import FingerprintError, build_fingerprint
from newsroom_agents.models import Model, ModelError, ModelTask, Untrusted
from newsroom_agents.prompts import Prompt
from newsroom_agents.style import sets_voice_field
from newsroom_schema.voice_fingerprint import VoiceFingerprint

MIN_SAMPLES, MAX_SAMPLES = 2, 5
MAX_SAMPLE_WORDS = 800
MAX_QUESTIONS = 2

# A markdown heading's marks, a bare "#" line included: either would end a style section.
_HEADING = re.compile(r"^[ \t]*#+(?:[ \t]+|$)", re.MULTILINE)
About = Literal["point_of_view", "opinion"]  # all a voice question may be about

# What code asks when the samples leave a field open and the model asked nothing about it.
_ASK: dict[About, tuple[str, tuple[str, ...]]] = {
    "point_of_view": (
        "Your samples use 'I' in some places and not others. Should stories use the first person?",
        ("Yes, first person", "No, third person"),
    ),
    "opinion": (
        "Some samples argue a side and some don't. Should news stories argue a view, or only "
        "labelled opinion pieces?",
        ("Only labelled opinion pieces", "News stories may argue", "Neither: report only"),
    ),
}


class VoiceDraftError(ValueError):
    """Samples that can't make a voice: too few, too many, too long or too short."""


@dataclass(frozen=True)
class VoiceQuestion:
    about: About
    text: str
    chips: tuple[str, ...]


@dataclass(frozen=True)
class VoiceDraft:
    style: str  # ## Voice, ## Rules and ## Example articles, as a preset has them
    fingerprint: VoiceFingerprint
    questions: tuple[VoiceQuestion, ...]
    dropped: tuple[str, ...]  # bullets the copy guard took out


def check_samples(samples: list[str]) -> list[str]:
    """The samples, trimmed, or VoiceDraftError saying what's wrong with them."""
    trimmed = [s.strip() for s in samples]
    if not MIN_SAMPLES <= len(trimmed) <= MAX_SAMPLES:
        raise VoiceDraftError(f"a voice takes {MIN_SAMPLES} to {MAX_SAMPLES} samples, not "
                              f"{len(trimmed)}")  # fmt: skip
    if any(not s for s in trimmed):
        raise VoiceDraftError("a sample is empty")
    if any(len(s.split()) > MAX_SAMPLE_WORDS for s in trimmed):
        raise VoiceDraftError(f"a sample is over {MAX_SAMPLE_WORDS} words")
    return trimmed


class VoiceDrafter:
    def __init__(self, model: Model, prompt: Prompt) -> None:
        self._model, self._prompt = model, prompt

    def draft(self, samples: list[str]) -> VoiceDraft:
        samples = check_samples(samples)
        try:
            fingerprint = build_fingerprint(samples)
        except FingerprintError as exc:
            raise VoiceDraftError(str(exc)) from exc
        task = ModelTask(
            name="voice.draft",
            system=self._prompt.system,
            request=self._prompt.fill(),
            data=(
                Untrusted("samples", "\n\n---\n\n".join(samples)),
                Untrusted("fingerprint", fingerprint.model_dump_json(indent=1)),
            ),
            schema=_SCHEMA,
        )
        out = self._model.complete(task).output
        joined = "\n\n".join(_HEADING.sub("", s) for s in samples)
        voice: list[str] = []
        rules: list[str] = []
        dropped: list[str] = []
        for kept, bullets in ((voice, out["voice"]), (rules, out["rules"])):
            for bullet in (" ".join(b.split()) for b in bullets):
                bad = copied(bullet, joined) or sets_voice_field(f"- {bullet}")
                (dropped if bad else kept).append(bullet)
        if not voice or not rules:
            # Everything in a section copied a sample or set a field: nothing usable is left.
            raise ModelError("the drafted voice had no usable voice or rule bullets left")
        pov, opinion = out["point_of_view"], out["opinion"]
        formality = " ".join(out["formality"].split())
        lines = [] if copied(formality, joined) else [f"- Formality: {formality}"]
        if pov in ("first", "third"):
            lines.insert(0, f"- Point of view: {pov} person")
        if opinion in ("none", "analysis", "opinion"):
            lines.append(f"- Opinion: {opinion}")
        style = "\n\n".join((
            "## Voice\n" + "\n".join([*lines, *(f"- {b}" for b in voice)]),
            "## Rules\n" + "\n".join(f"- {b}" for b in rules),
            "## Example articles\n" + joined,
        ))  # fmt: skip
        open_fields: list[About] = []
        if pov not in ("first", "third"):
            open_fields.append("point_of_view")
        if opinion == "unclear":
            open_fields.append("opinion")
        return VoiceDraft(style, fingerprint, _questions(out["questions"], open_fields, joined),
                          tuple(dropped))  # fmt: skip


def _questions(
    asked: list[dict[str, Any]], open_fields: list[About], samples: str
) -> tuple[VoiceQuestion, ...]:
    """One question per field the samples leave open, in the model's words if it asked one
    (and didn't copy a sample in it), else in ours. A question about a settled field is
    dropped: there's nothing to ask."""
    theirs = {q["about"]: VoiceQuestion(q["about"], " ".join(q["text"].split()),
                                        tuple(" ".join(c.split()) for c in q["chips"]))
              for q in reversed(asked)  # the first one asked about a field wins
              if not copied(" ".join([q["text"], *q["chips"]]), samples)}  # fmt: skip
    return tuple(theirs.get(f) or VoiceQuestion(f, *_ASK[f]) for f in open_fields)


_BULLET = {"type": "string", "minLength": 1, "maxLength": 200}
_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["point_of_view", "formality", "opinion", "voice", "rules", "questions"],
    "properties": {
        "point_of_view": {"enum": ["first", "third", "mixed"]},
        "formality": {"type": "string", "minLength": 1, "maxLength": 60},
        "opinion": {"enum": ["none", "analysis", "opinion", "unclear"]},
        "voice": {"type": "array", "minItems": 2, "maxItems": 6, "items": _BULLET},
        "rules": {"type": "array", "minItems": 2, "maxItems": 8, "items": _BULLET},
        "questions": {
            "type": "array",
            "maxItems": MAX_QUESTIONS,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["about", "text", "chips"],
                "properties": {
                    "about": {"enum": ["point_of_view", "opinion"]},
                    "text": {"type": "string", "minLength": 1, "maxLength": 200},
                    "chips": {"type": "array", "minItems": 2, "maxItems": 4,
                              "items": {"type": "string", "minLength": 1, "maxLength": 60}},
                },
            },
        },
    },
}  # fmt: skip
