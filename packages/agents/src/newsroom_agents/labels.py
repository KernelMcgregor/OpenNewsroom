"""Labelling a story's claims as dated facts (docs/memory.md Part 1, Dated facts; ADR 0074).

One call, once a story has passed verification: for each claim, its kind (a fact about the
world, what someone said, or an opinion), the entity it's about, the attribute it states and
its value. The facts ledger keeps them when the story goes out, and a newer fact with the same
entity and attribute closes an older one, so code holds every label:
- an entity must be one the story names; any other is dropped;
- a value must be in the claim's own words; one it doesn't say is dropped, so a value is
  never made up (and a fact with no value never closes a known one);
- an attribute must be a short snake_case name;
- an answer that doesn't label every claim exactly once is unusable: nothing is labelled.
When a fact was true is worked out in code from its evidence, never asked of the model.
"""

import json
import re
from dataclasses import dataclass
from typing import Any, Literal

from newsroom_agents.models import Model, ModelError, ModelTask, Untrusted
from newsroom_agents.prompts import Prompt

Kind = Literal["fact", "attributed", "opinion"]
MAX_CLAIMS = 60
_ATTRIBUTE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


@dataclass(frozen=True)
class Label:
    kind: Kind
    entity: str | None
    attribute: str | None
    value: str | None


class ClaimLabeller:
    def __init__(self, model: Model, prompt: Prompt) -> None:
        self._model, self._prompt = model, prompt

    def label(self, claims: list[str], entities: list[tuple[str, str]]) -> list[Label]:
        """A label for every claim, in order. Raises ModelError when the answer is unusable."""
        if not claims:
            return []
        numbered = [{"n": n, "text": text} for n, text in enumerate(claims[:MAX_CLAIMS], 1)]
        known = [{"id": i, "name": name} for i, name in entities]
        out = self._model.complete(
            ModelTask(
                name="label.claims",
                system=self._prompt.system,
                request=self._prompt.fill(),
                data=(
                    Untrusted("claims", json.dumps(numbered)),
                    Untrusted("entities", json.dumps(known)),
                ),
                schema=_SCHEMA,
            )
        ).output["labels"]
        by_n = {item["n"]: item for item in out}
        if sorted(by_n) != [c["n"] for c in numbered] or len(out) != len(numbered):
            raise ModelError("label.claims: the answer didn't label every claim exactly once")
        ids = {i for i, _ in entities}
        return [_held(by_n[n]["kind"], by_n[n], text, ids)
                for n, text in enumerate(claims[:MAX_CLAIMS], 1)]  # fmt: skip


def _held(kind: Kind, item: dict[str, Any], claim: str, entities: set[str]) -> Label:
    """The model's label, held to the claim and the story: nothing it can't show."""
    entity = item.get("entity")
    attribute = item.get("attribute")
    value = item.get("value")
    if entity not in entities:
        entity = None
    if not isinstance(attribute, str) or not _ATTRIBUTE.match(attribute):
        attribute = None
    if not isinstance(value, str) or not value.strip() or _flat(value) not in _flat(claim):
        value = None  # never a value the claim doesn't state in its own words
    return Label(kind, entity, attribute, value.strip() if value else None)


def _flat(text: str) -> str:
    quotes = {0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"'}
    return " ".join(text.translate(quotes).split()).casefold()


_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["labels"],
    "properties": {
        "labels": {
            "type": "array",
            "maxItems": MAX_CLAIMS,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["n", "kind", "entity", "attribute", "value"],
                "properties": {
                    "n": {"type": "integer"},
                    "kind": {"enum": ["fact", "attributed", "opinion"]},
                    "entity": {"type": ["string", "null"], "maxLength": 80},
                    "attribute": {"type": ["string", "null"], "maxLength": 40},
                    "value": {"type": ["string", "null"], "maxLength": 200},
                },
            },
        }
    },
}
