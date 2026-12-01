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
class QuestionNote:
    question: str  # a perspective step's question (ADR 0060)
    answered: bool  # whether the story's sources answer it


@dataclass(frozen=True)
class ResearchNotes:
    sources: tuple[SourceNotes, ...]
    summary: str
    dropped_quotes: tuple[str, ...] = ()  # quotes the model gave that its source doesn't hold
    questions: tuple[QuestionNote, ...] = ()  # what the story should answer, and if it can

    def render(self) -> str:
        """As the outline and the writer read them: never the questions, which reach only the
        outline, with their answer state (`asked`), so the writer can't guess at an open one."""
        lines = []
        for s in self.sources:
            lines.append(f"From {s.id}:")
            for t in s.takeaways:
                quotes = "".join(f' Quote: "{q}"' for q in t.quotes)
                lines.append(f"- {t.fact}{quotes}")
        return "\n".join([*lines, "", f"Summary: {self.summary}"])

    def asked(self) -> tuple[str, ...]:
        """The perspective step's questions, each with whether the sources answer it: the
        outline's questions once the notes are written (ADR 0061)."""
        return tuple(f"{q.question} ({'the sources answer it' if q.answered else 'open'})"
                     for q in self.questions)  # fmt: skip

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
        questions = tuple(QuestionNote(str(q["question"]), bool(q["answered"]))
                          for q in data.get("questions", ()))  # fmt: skip
        return cls(sources, data["summary"], tuple(data.get("dropped_quotes", ())), questions)


class Researcher:
    def __init__(self, model: Model, prompt: Prompt) -> None:
        self._model = model
        self._prompt = prompt

    def notes(self, brief: Brief) -> ResearchNotes:
        ids = [e.id for e in brief.evidence] + [r.via for r in brief.records]
        if not ids:
            raise ValueError("research notes need material to read")
        asked = (Untrusted("questions", numbered(brief.questions)),) if brief.questions else ()
        task = ModelTask(
            name="research.notes",
            system=self._prompt.system,
            request=self._prompt.fill(beat=brief.beat, story_type=brief.story_type),
            data=(Untrusted("angle", brief.angle), *asked, *brief_material(brief)),
            schema=_schema(ids, len(brief.questions)),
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
        answered = set(out.get("answered", []))
        questions = tuple(QuestionNote(q, i in answered)
                          for i, q in enumerate(brief.questions, 1))  # fmt: skip
        return ResearchNotes(tuple(sources), out["summary"], tuple(dropped), questions)


def numbered(questions: tuple[str, ...]) -> str:
    """The questions as the notes and the outline read them."""
    return "\n".join(f"{i}. {q}" for i, q in enumerate(questions, 1))


def _schema(ids: list[str], questions: int = 0) -> dict[str, Any]:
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
    schema: dict[str, Any] = {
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
    if questions:  # which of the perspective step's questions the sources answer, by number
        schema["required"].append("answered")
        schema["properties"]["answered"] = {
            "type": "array",
            "uniqueItems": True,
            "items": {"type": "integer", "minimum": 1, "maximum": questions},
        }
    return schema
