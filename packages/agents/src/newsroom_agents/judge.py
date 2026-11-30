"""The writing judge (spec: Writing quality, items 4 and 6): a separate model call that grades a
draft for readability and editorial-line adherence, 1 to 5, and quotes each problem sentence
with a label. It never rewrites, and it sees only the angle, the house style and the draft, all
as untrusted data. An issue whose sentence isn't in the draft exactly is set aside as misquoted,
so a fix step can always find what it points at.

Used by the writer evals now; the editor pass (review, never rewrite) will use it in the pipeline.
"""

from dataclasses import dataclass
from typing import Any

from newsroom_agents.models import Model, ModelTask, Untrusted
from newsroom_agents.prompts import Prompt
from newsroom_agents.writer import Draft

ISSUE_LABELS = ("slop_phrase", "weak_lede", "buried_news", "repetition", "unsupported_claim",
                "off_line", "rhetorical_question", "summary_ending")  # fmt: skip


@dataclass(frozen=True)
class Issue:
    sentence: str  # copied exactly from the draft (a sentence, or the part of one at fault)
    label: str


@dataclass(frozen=True)
class Verdict:
    readability: int  # 1-5
    line: int  # 1-5: adherence to the house style and editorial line
    issues: tuple[Issue, ...]
    misquoted: tuple[str, ...]  # "problem sentences" that aren't in the draft


class WritingJudge:
    def __init__(self, model: Model, prompt: Prompt) -> None:
        self._model, self._prompt = model, prompt

    def score(self, draft: Draft, style: str, angle: str) -> Verdict:
        copy = f"{draft.headline}\n\n{draft.dek}\n\n{draft.body}"
        task = ModelTask(
            name="judge.writing",
            system=self._prompt.system,
            request=self._prompt.fill(),
            data=(Untrusted("angle", angle), Untrusted("style", style), Untrusted("draft", copy)),
            schema=_SCHEMA,
        )
        out = self._model.complete(task).output
        issues, misquoted = [], []
        for item in out["issues"]:
            if item["sentence"] and item["sentence"] in copy:
                issues.append(Issue(item["sentence"], item["label"]))
            else:
                misquoted.append(item["sentence"])
        return Verdict(out["readability"], out["line"], tuple(issues), tuple(misquoted))


_SCORE: dict[str, Any] = {"type": "integer", "minimum": 1, "maximum": 5}
_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["readability", "line", "issues"],
    "properties": {
        "readability": _SCORE,
        "line": _SCORE,
        "issues": {
            "type": "array",
            "maxItems": 30,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["sentence", "label"],
                "properties": {
                    "sentence": {"type": "string", "maxLength": 1000},
                    "label": {"enum": list(ISSUE_LABELS)},
                },
            },
        },
    },
}


@dataclass(frozen=True)
class VoiceScore:
    score: int  # 1 (another voice) to 5 (the voice itself)
    notes: tuple[str, ...]


class VoiceJudge:
    """Does a story read in a given voice (ADR 0051)? A separate call from the writing judge,
    which grades news writing and so marks down voices built to argue or explain. It sees the
    voice and the story as data, and judges the voice only."""

    def __init__(self, model: Model, prompt: Prompt) -> None:
        self._model, self._prompt = model, prompt

    def score(self, draft: Draft, voice: str) -> VoiceScore:
        copy = f"{draft.headline}\n\n{draft.dek}\n\n{draft.body}"
        task = ModelTask(
            name="judge.voice",
            system=self._prompt.system,
            request=self._prompt.fill(),
            data=(Untrusted("voice", voice), Untrusted("draft", copy)),
            schema=_VOICE_SCHEMA,
        )
        out = self._model.complete(task).output
        return VoiceScore(out["score"], tuple(out["notes"]))


_VOICE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["score", "notes"],
    "properties": {
        "score": _SCORE,
        "notes": {"type": "array", "maxItems": 3,
                  "items": {"type": "string", "minLength": 1, "maxLength": 200}},
    },
}  # fmt: skip
