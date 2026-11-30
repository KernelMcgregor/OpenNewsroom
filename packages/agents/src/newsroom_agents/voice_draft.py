"""voice-draft: a custom voice drafted from writing the owner likes (docs/beat-settings.md;
ADR 0056).

The owner pastes two to five samples. Code checks and measures them (the voice fingerprint,
ADR 0054); the model gets them only as data and describes the voice: its point of view,
formality and stance on opinion, how it sounds, and the rules that keep a writer in it. The
samples themselves become the voice's example articles. Code holds what comes back:
- a bullet that copies six words from a sample is dropped (the copy guard, ADR 0055), since the
  writer reads these sections as instructions;
- a point of view or stance the samples leave open is never guessed: its line is left out, and
  there's a question about it (the model's, or one written here), at most two in all.
"""

from dataclasses import dataclass
from typing import Any, Literal

from newsroom_agents.copying import copied
from newsroom_agents.fingerprint import FingerprintError, build_fingerprint
from newsroom_agents.models import Model, ModelTask, Untrusted
from newsroom_agents.prompts import Prompt
from newsroom_schema.voice_fingerprint import VoiceFingerprint

MIN_SAMPLES, MAX_SAMPLES = 2, 5
MAX_SAMPLE_WORDS = 800
MAX_QUESTIONS = 2

About = Literal["point_of_view", "opinion", "formality", "other"]

# What code asks when the samples leave a field open and the model asked nothing about it.
_ASK: dict[str, tuple[str, tuple[str, ...]]] = {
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
        joined = "\n\n".join(samples)
        voice: list[str] = []
        rules: list[str] = []
        dropped: list[str] = []
        for kept, bullets in ((voice, out["voice"]), (rules, out["rules"])):
            for bullet in (b.strip() for b in bullets):
                (dropped if copied(bullet, joined) else kept).append(bullet)
        pov, opinion = out["point_of_view"], out["opinion"]
        lines = [f"- Formality: {out['formality'].strip()}"]
        if pov in ("first", "third"):
            lines.insert(0, f"- Point of view: {pov} person")
        if opinion in ("none", "analysis", "opinion"):
            lines.append(f"- Opinion: {opinion}")
        style = "\n\n".join((
            "## Voice\n" + "\n".join([*lines, *(f"- {b}" for b in voice)]),
            "## Rules\n" + "\n".join(f"- {b}" for b in rules),
            "## Example articles\n" + joined,
        ))  # fmt: skip
        open_fields = [f for f, settled in (("point_of_view", pov in ("first", "third")),
                       ("opinion", opinion != "unclear")) if not settled]  # fmt: skip
        return VoiceDraft(style, fingerprint, _questions(out["questions"], open_fields),
                          tuple(dropped))  # fmt: skip


def _questions(asked: list[dict[str, Any]], open_fields: list[str]) -> tuple[VoiceQuestion, ...]:
    """What's open comes first, in the model's words if it asked, else in ours; then the model's
    other questions, but never one about a field the samples settled. At most MAX_QUESTIONS."""
    theirs = [VoiceQuestion(q["about"], q["text"].strip(), tuple(c.strip() for c in q["chips"]))
              for q in asked]  # fmt: skip
    out = []
    for field in open_fields:
        mine = next((q for q in theirs if q.about == field), None)
        text, chips = _ASK[field]
        about: About = "point_of_view" if field == "point_of_view" else "opinion"
        out.append(mine or VoiceQuestion(about, text, chips))
    settled = {"point_of_view", "opinion"} - set(open_fields)
    out += [q for q in theirs if q.about not in (*open_fields, *settled)]
    return tuple(out[:MAX_QUESTIONS])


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
                    "about": {"enum": ["point_of_view", "opinion", "formality", "other"]},
                    "text": {"type": "string", "minLength": 1, "maxLength": 200},
                    "chips": {"type": "array", "minItems": 1, "maxItems": 4,
                              "items": {"type": "string", "minLength": 1, "maxLength": 60}},
                },
            },
        },
    },
}  # fmt: skip
