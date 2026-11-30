"""Research notes: what each source gave a story, kept with it so a person can see how the story
was put together (docs/beat-settings.md, research notes; ADR 0041).

The model reads the brief's material as untrusted data and answers, per source, the facts it
states and any words worth quoting. Code then holds the answer to the evidence: a source may
only be one the story was given, and a quote is kept only if it appears exactly in that source's
stored text (the verifier's own matcher, `quotes.quote_in`); records never carry quotes. Dropped
quotes are listed, not hidden. The notes are model output about scraped text, so anything that
reads them later gets them as data, never as instructions.
"""

import json
from dataclasses import asdict, dataclass
from typing import Any

from newsroom_agents.models import Model, ModelError, ModelTask, Untrusted
from newsroom_agents.prompts import Prompt
from newsroom_agents.quotes import quote_in
from newsroom_agents.writer import Brief, brief_material

MAX_FACTS, MAX_QUOTES = 8, 3


@dataclass(frozen=True)
class Takeaway:
    fact: str
    quotes: tuple[str, ...]  # exact words from the source, checked against its stored text


@dataclass(frozen=True)
class SourceNotes:
    id: str  # an ev_ id or a data:<table>/<key> record
    takeaways: tuple[Takeaway, ...]


@dataclass(frozen=True)
class ResearchNotes:
    sources: tuple[SourceNotes, ...]
    summary: str
    dropped_quotes: tuple[str, ...] = ()  # quotes the model gave that its source doesn't hold

    def render(self) -> str:
        """As the outline and the writer read them."""
        lines = []
        for s in self.sources:
            lines.append(f"From {s.id}:")
            for t in s.takeaways:
                quotes = "".join(f' Quote: "{q}"' for q in t.quotes)
                lines.append(f"- {t.fact}{quotes}")
        return "\n".join([*lines, "", f"Summary: {self.summary}"])

    def to_json(self) -> dict[str, Any]:
        """As stored: plain JSON, lists for tuples."""
        stored: dict[str, Any] = json.loads(json.dumps(asdict(self)))
        return stored

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "ResearchNotes":
        """Notes as stored (ADR 0041); extra keys (what corroboration did) are ignored."""
        sources = tuple(
            SourceNotes(
                s["id"], tuple(Takeaway(t["fact"], tuple(t["quotes"])) for t in s["takeaways"])
            )
            for s in data["sources"]
        )
        return cls(sources, data["summary"], tuple(data.get("dropped_quotes", ())))


class Researcher:
    def __init__(self, model: Model, prompt: Prompt) -> None:
        self._model = model
        self._prompt = prompt

    def notes(self, brief: Brief) -> ResearchNotes:
        ids = [e.id for e in brief.evidence] + [r.via for r in brief.records]
        if not ids:
            raise ValueError("research notes need material to read")
        task = ModelTask(
            name="research.notes",
            system=self._prompt.system,
            request=self._prompt.fill(beat=brief.beat, story_type=brief.story_type),
            data=(Untrusted("angle", brief.angle), *brief_material(brief)),
            schema=_schema(ids),
        )
        out = self._model.complete(task).output
        texts = {e.id: e.item.text for e in brief.evidence}
        seen: set[str] = set()
        sources, dropped = [], []
        for source in out["sources"]:
            if source["id"] in seen:
                raise ModelError(f"research.notes: {source['id']} is listed twice")
            seen.add(source["id"])
            takeaways = []
            for t in source["takeaways"]:
                text = texts.get(source["id"])
                kept = tuple(q for q in t["quotes"] if text is not None and quote_in(q, [text]))
                dropped += [q for q in t["quotes"] if q not in kept]
                takeaways.append(Takeaway(t["fact"], kept))
            sources.append(SourceNotes(source["id"], tuple(takeaways)))
        return ResearchNotes(tuple(sources), out["summary"], tuple(dropped))


def _schema(ids: list[str]) -> dict[str, Any]:
    takeaway = {
        "type": "object",
        "additionalProperties": False,
        "required": ["fact", "quotes"],
        "properties": {
            "fact": {"type": "string", "minLength": 1, "maxLength": 300},
            "quotes": {
                "type": "array",
                "items": {"type": "string", "minLength": 1, "maxLength": 400},
                "maxItems": MAX_QUOTES,
            },
        },
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["sources", "summary"],
        "properties": {
            "sources": {
                "type": "array",
                "maxItems": len(ids),
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["id", "takeaways"],
                    "properties": {
                        "id": {"enum": ids},
                        "takeaways": {
                            "type": "array",
                            "items": takeaway,
                            "minItems": 1,
                            "maxItems": MAX_FACTS,
                        },
                    },
                },
            },
            "summary": {"type": "string", "minLength": 1, "maxLength": 600},
        },
    }
