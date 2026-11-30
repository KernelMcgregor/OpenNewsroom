"""The perspective step (docs/beat-settings.md, research depth; ADR 0060): before a story is
researched at Deep, look at it from a few sides, each with one question to answer.

Ported from STORM (stanford-oval/storm, MIT, Copyright (c) 2024 Stanford Open Virtual
Assistant Lab; see NOTICE): its persona generator (GenPersona) chooses a group of writers, each
from a different perspective, role or affiliation, and always adds a default "basic fact
writer" in code; each persona then asks a question (AskQuestionWithPersona), and each question
becomes search queries (QuestionToQuery). Here that is one model call for a news story, one
round, one question and one search per perspective, with no simulated conversation and no
related-Wikipedia step: the story's own evidence takes that place.

The angle and evidence reach the model only as untrusted data, with no tools. What comes back
is model output about scraped text, so code holds it: the searches are capped and become
queries only through corroboration, which limits them to the beat's known outlets
(ADR 0030); nothing here can write or publish.
"""

from dataclasses import dataclass
from typing import Any, Literal

from newsroom_agents.corroborate import MAX_QUERY_CHARS
from newsroom_agents.models import Model, ModelTask, Untrusted
from newsroom_agents.prompts import Prompt
from newsroom_agents.writer import evidence_block
from newsroom_memory.evidence import StoredEvidence

Sides = Literal["full_picture", "lean_to_line", "mostly_our_side"]
MAX_PERSPECTIVES = 3  # the model's, besides the basic-facts one code adds: 2 to 4 in all

# STORM's default persona, kept in code as STORM keeps it. Its search is the angle's, which
# corroboration already runs, so it has none of its own.
BASIC_FACTS = "Basic facts: what happened, when, where, and who confirms it."
BASIC_QUESTION = "What exactly happened, when, and who confirms it?"
_SIDES: dict[Sides, str] = {
    "full_picture": "every side with a stake in the story",
    "lean_to_line": "the sides the editorial line cares about first, then the others with a stake",
    "mostly_our_side": "mostly the sides the editorial line cares about",
}


@dataclass(frozen=True)
class Perspective:
    who: str  # the perspective: a role or group with a stake
    focus: str
    question: str
    search: str | None  # a news search for the question; None for the basic facts

    def to_json(self) -> dict[str, Any]:
        return {"who": self.who, "focus": self.focus, "question": self.question,
                "search": self.search}  # fmt: skip


class Perspectivist:
    def __init__(self, model: Model, prompt: Prompt) -> None:
        self._model, self._prompt = model, prompt

    def perspectives(
        self,
        beat: str,
        angle: str,
        evidence: list[StoredEvidence],
        sides: Sides = "full_picture",
        line: str = "",
    ) -> tuple[Perspective, ...]:
        """The basic-facts perspective, then the model's one to three. `line` is the beat's
        editorial line, the owner's own words: configuration, not scraped text."""
        stated = f"Our editorial line: {' '.join(line.split())}" if line.strip() else ""
        task = ModelTask(
            name="research.perspectives",
            system=self._prompt.system,
            request=self._prompt.fill(beat=beat, perspectives=_SIDES[sides], line=stated),
            data=(Untrusted("angle", angle), *(evidence_block(e) for e in evidence)),
            schema=_SCHEMA,
        )
        out = self._model.complete(task).output
        basic = Perspective("Basic facts", BASIC_FACTS, BASIC_QUESTION, None)
        theirs = tuple(
            Perspective(
                _one_line(p["who"]),
                _one_line(p["focus"]),
                _one_line(p["question"]),
                _one_line(p["search"])[:MAX_QUERY_CHARS] or None,
            )
            for p in out["perspectives"][:MAX_PERSPECTIVES]
        )
        return (basic, *theirs)


def _one_line(text: str) -> str:
    return " ".join(text.split())


_TEXT = {"type": "string", "minLength": 1, "maxLength": 300}
_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["perspectives"],
    "properties": {
        "perspectives": {
            "type": "array",
            "minItems": 1,
            "maxItems": MAX_PERSPECTIVES,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["who", "focus", "question", "search"],
                "properties": {
                    "who": {"type": "string", "minLength": 1, "maxLength": 120},
                    "focus": _TEXT,
                    "question": _TEXT,
                    "search": {"type": "string", "minLength": 1, "maxLength": MAX_QUERY_CHARS},
                },
            },
        },
    },
}
