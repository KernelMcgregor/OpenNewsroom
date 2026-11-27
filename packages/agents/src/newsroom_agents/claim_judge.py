"""The claim judge (spec: Verification, claim routing; ADR 0016). One separate call per claim:
the model sees only the claim and the passages the story cites for it (evidence and data rows,
never web search results, ADR 0015), never the draft, so the writer's framing can't steer it.

Each passage goes in two blocks: `pN.about` (what it is, who published it, when: metadata from
the source, flattened so it can't fake another block) and `pN` (its text). The judge labels every
passage exactly once, supports, contradicts or silent, quoting the exact span it relies on.
Code then reads the answer strictly:
- a support counts as silent (it proves nothing) unless its span is in the passage and shares a
  number, or three real words (all, for a shorter claim), with the claim, and the passage
  holds every number the claim gives
  (a passage that supports all of a claim has all of its figures);
- a contradiction whose span isn't in the passage is unproven: kept apart, so the verifier sends
  the claim to a person (it never just disappears) while proven failures still fail it;
- a passage labelled twice or left out makes the answer unusable (ModelError).
A doubt is never read in the story's favour.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from newsroom_agents.models import Model, ModelError, ModelTask, Untrusted
from newsroom_agents.prompts import Prompt

Label = Literal["supports", "contradicts", "silent"]
MAX_ABOUT_CHARS = 120
_WORD = re.compile(r"\d+|[^\W\d_]{4,}")
# Words too common to show a span is about the claim.
_COMMON = frozenset(
    [
        "about",
        "after",
        "again",
        "also",
        "been",
        "before",
        "being",
        "could",
        "does",
        "from",
        "have",
        "here",
        "into",
        "just",
        "more",
        "most",
        "much",
        "only",
        "other",
        "over",
        "said",
        "says",
        "same",
        "some",
        "such",
        "than",
        "that",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "very",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "will",
        "with",
        "would",
        "your",
    ]
)


@dataclass(frozen=True)
class Passage:
    id: str  # an evidence id, or data:<table>/<key>
    header: str  # what it is and who published it, for attribution
    text: str
    published: datetime | None  # None for a data row: the fact source is current


@dataclass(frozen=True)
class Judgement:
    labels: list["PassageLabel"]  # one per passage, in order
    unproven: tuple[str, ...]  # passages it said contradict, quoting words they lack


@dataclass(frozen=True)
class PassageLabel:
    id: str
    label: Label
    span: str  # exactly from the passage's text; "" when silent


class ClaimJudge:
    def __init__(self, model: Model, prompt: Prompt) -> None:
        self._model, self._prompt = model, prompt

    def judge(self, claim: str, passages: list[Passage]) -> Judgement:
        """A label for every passage, in order. Raises ModelError if the answer is unusable."""
        keys = [f"p{n}" for n in range(1, len(passages) + 1)]
        blocks = [Untrusted("claim", claim)]
        for key, p in zip(keys, passages, strict=True):
            blocks += [Untrusted(f"{key}.about", _flat(p.header)), Untrusted(key, p.text)]
        task = ModelTask(
            name="judge.claim",
            system=self._prompt.system,
            request=self._prompt.fill(),
            data=tuple(blocks),
            schema=_schema(keys),
        )
        answer = self._model.complete(task).output["labels"]
        answered = [item["id"] for item in answer]
        if sorted(answered) != sorted(keys):
            raise ModelError("judge.claim: the answer didn't label every passage exactly once")
        by_key = {item["id"]: item for item in answer}
        claim_words, claim_numbers = _words(claim), _numbers(claim)
        labels, unproven = [], []
        for key, p in zip(keys, passages, strict=True):
            label: Label = by_key[key]["label"]
            span: str = by_key[key]["span"]
            found = bool(span.strip()) and _normal(span) in _normal(p.text)
            if label == "contradicts" and not found:
                unproven.append(p.id)
                label = "silent"
            if label == "supports" and not (
                found and _about(span, claim_words) and claim_numbers <= _numbers(p.text)
            ):
                label = "silent"  # a span it can't show, about nothing in the claim, or short
            labels.append(PassageLabel(p.id, label, span if label != "silent" else ""))
        return Judgement(labels, tuple(unproven))


def _flat(text: str) -> str:
    """One line, no brackets, capped: source metadata can't pose as another block or line."""
    return " ".join(text.replace("[", " ").replace("]", " ").split())[:MAX_ABOUT_CHARS]


def _normal(text: str) -> str:
    return " ".join(text.replace(chr(0x2019), "'").replace(chr(0x2018), "'").split()).casefold()


def _about(span: str, claim_words: set[str]) -> bool:
    """A span is about the claim when it shares a number with it, or three of its real words
    (all of them, for a claim with fewer): a name and a title alone are only its subject."""
    shared = _words(span) & claim_words
    words = {w for w in claim_words if not w.isdigit()}
    return any(w.isdigit() for w in shared) or len(shared) >= max(1, min(3, len(words)))


def _numbers(text: str) -> set[int]:
    """Bare digit runs, thousands separators removed (1,200 is 1200)."""
    return {int(n) for n in re.findall(r"\d+", re.sub(r"(?<=\d),(?=\d{3}\b)", "", text))}


def _words(text: str) -> set[str]:
    return set(_WORD.findall(_normal(text))) - _COMMON


def _schema(keys: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["labels"],
        "properties": {
            "labels": {
                "type": "array",
                "minItems": len(keys),
                "maxItems": len(keys),
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["id", "label", "span"],
                    "properties": {
                        "id": {"enum": keys},
                        "label": {"enum": ["supports", "contradicts", "silent"]},
                        "span": {"type": "string", "maxLength": 600},
                    },
                },
            }
        },
    }
