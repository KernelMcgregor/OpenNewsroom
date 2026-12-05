"""Open questions new evidence answers (docs/memory.md Part 1, Open questions as leads; ADR
0079).

One call per piece of evidence, on the judge's model: of the open questions on its entities,
which it answers, each with the span that answers it. Code holds every answer: the span must be
in the evidence word for word (a paraphrase, or words from nowhere, is no answer), and each
question is answered at most once. The evidence is scraped text and the questions are model
text: both reach the model as data only.
"""

import json
import re
from typing import Any

from newsroom_agents.models import Model, ModelTask, Untrusted
from newsroom_agents.prompts import Prompt
from newsroom_memory.items import content_words

MAX_QUESTIONS = 5  # asked of one piece of evidence
MAX_SPAN = 400


class QuestionAnswerer:
    def __init__(self, model: Model, prompt: Prompt) -> None:
        self._model, self._prompt = model, prompt

    def answer(self, questions: list[str], evidence: str) -> list[tuple[int, str]]:
        """Which of `questions` (the first MAX_QUESTIONS) `evidence` answers: each by its index,
        with the exact span. Raises ModelError when the answer is unusable."""
        asked = questions[:MAX_QUESTIONS]
        if not asked or not evidence.strip():
            return []
        numbered = [{"n": n, "text": text} for n, text in enumerate(asked, 1)]
        out = self._model.complete(ModelTask(
            name="answer.questions",
            system=self._prompt.system,
            request=self._prompt.fill(),
            data=(Untrusted("evidence", evidence), Untrusted("questions", json.dumps(numbered))),
            schema=_schema(len(asked)),
        )).output  # fmt: skip
        found: dict[int, str] = {}
        flat = " ".join(evidence.split())
        for item in out.get("answers", []):
            try:  # a malformed entry is no answer, never the end of the others
                n, span = int(item["n"]), " ".join(str(item["span"]).split())
            except (KeyError, TypeError, ValueError):
                continue
            if 1 <= n <= len(asked) and n - 1 not in found and _holds(flat, span, asked[n - 1]):
                found[n - 1] = span
        return sorted(found.items())


def _holds(evidence: str, span: str, question: str) -> bool:
    """A span is an answer only when the evidence holds it as whole words, and it says
    something the question doesn't: never "the", never the question repeated back."""
    if not span or not re.search(rf"(?<!\w){re.escape(span)}(?!\w)", evidence):
        return False
    return bool(content_words(span) - content_words(question))


def _schema(count: int) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["answers"],
        "properties": {"answers": {"type": "array", "maxItems": count * 2, "items": {
            "type": "object", "additionalProperties": False, "required": ["n", "span"],
            "properties": {"n": {"enum": list(range(1, count + 1))},
                           "span": {"type": "string", "minLength": 1,
                                    "maxLength": MAX_SPAN}}}}},
    }  # fmt: skip
