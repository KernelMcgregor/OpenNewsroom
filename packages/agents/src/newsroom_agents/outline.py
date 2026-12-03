"""The outline: the story's lede and its points in order, each citing the sources it rests on,
written before the story and kept with it (docs/beat-settings.md; ADR 0042). It was the first
field of the writer's answer and then thrown away (ADR 0024); now it's its own step, so a person
can see, and later edit, what a story will be written from.

The model gets the angle, the research notes and the material, all as untrusted data. Code keeps
its citations to the story's own evidence and records (the schema). The writer then gets the
outline as data too: it's model output about scraped text, never an instruction. Any quote it
plans must appear exactly in a source it cites, or the outline is unusable.
"""

import json
from dataclasses import asdict, dataclass
from typing import Any

from newsroom_agents.models import Model, ModelError, ModelTask, Untrusted
from newsroom_agents.prompts import Prompt
from newsroom_agents.quotes import extract_quotes, quote_in
from newsroom_agents.research import numbered
from newsroom_agents.writer import Brief, brief_material, material_ids, target_words

MAX_POINTS = 8
MAX_NEEDS = 2  # per point: what it still lacks that the beat's own data could state


@dataclass(frozen=True)
class Point:
    text: str
    via: tuple[str, ...]  # ev_ ids, data:<table>/<key> rows and q_ answers it rests on
    # What the point still lacks that the beat's own data could state, each as a question
    # (docs/memory.md Part 2, the RaPID middle step): asked of the database, never written
    needs: tuple[str, ...] = ()


@dataclass(frozen=True)
class Outline:
    lede: str
    points: tuple[Point, ...]

    def render(self) -> str:
        """As the writer reads it."""
        points = "\n".join(f"{i}. {p.text} [{', '.join(p.via)}]"
                           for i, p in enumerate(self.points, 1))  # fmt: skip
        return f"Lede: {self.lede}\n\nPoints, in order:\n{points}"

    def to_json(self) -> dict[str, Any]:
        """As stored: plain JSON, lists for tuples."""
        stored: dict[str, Any] = json.loads(json.dumps(asdict(self)))
        for point in stored["points"]:  # a point with nothing to ask is stored as before
            if not point["needs"]:
                del point["needs"]
        return stored

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "Outline":
        """A stored outline, or one a person edited (ADR 0044). Raises ValueError if it isn't
        one: a lede, and up to MAX_POINTS points, each with text and at least one id."""
        try:
            lede, raw = str(data["lede"]).strip(), list(data["points"])
            points = tuple(Point(str(p["text"]).strip(), tuple(str(v) for v in p["via"]),
                                 _needs(p.get("needs", ())))
                           for p in raw)  # fmt: skip
        except (KeyError, TypeError) as exc:
            raise ValueError(f"not an outline: {exc!r}") from exc
        if not lede or not points or len(points) > MAX_POINTS:
            raise ValueError(f"an outline needs a lede and 1 to {MAX_POINTS} points")
        if any(not p.text or not p.via for p in points):
            raise ValueError("every point needs text and at least one source")
        return cls(lede, points)


class Outliner:
    def __init__(self, model: Model, prompt: Prompt) -> None:
        self._model = model
        self._prompt = prompt

    def outline(self, brief: Brief) -> Outline:
        citable = list(dict.fromkeys(material_ids(brief)))
        if not citable:
            raise ValueError("an outline needs material to cite")
        notes = (Untrusted("notes", brief.notes),) if brief.notes else ()
        # The perspective step's questions (ADR 0061): which to answer, never where answers are.
        asked = (Untrusted("questions", numbered(brief.questions)),) if brief.questions else ()
        task = ModelTask(
            name="outline",
            system=self._prompt.system
            + (f"\n\nTemplate for this story type:\n\n{brief.template}" if brief.template else ""),
            request=self._prompt.fill(
                beat=brief.beat, story_type=brief.story_type, target_words=str(target_words(brief))
            ),
            data=(Untrusted("angle", brief.angle), *notes, *asked, *brief_material(brief)),
            schema=_schema(citable),
        )
        out = self._model.complete(task).output
        points = tuple(Point(p["text"], tuple(p["via"]), _needs(p.get("needs", ())))
                       for p in out["points"])  # fmt: skip
        outline = Outline(out["lede"], points)
        check_quotes(outline, {e.id: e.item.text for e in brief.evidence})
        return outline


def _needs(raw: Any) -> tuple[str, ...]:
    """A point's needs, trimmed, at most MAX_NEEDS."""
    return tuple(n for n in (" ".join(str(x).split()) for x in raw or ()) if n)[:MAX_NEEDS]


def check_quotes(outline: Outline, texts: dict[str, str]) -> None:
    """Quotes must match stored evidence exactly (CLAUDE.md): a point's quote must be in an
    item it cites, the lede's in any of the story's evidence. An outline that bends one is
    unusable, so the pipeline falls back to the writer's own (ADR 0042)."""
    planned = [(outline.lede, list(texts.values()))] + [
        (p.text, [texts[v] for v in p.via if v in texts]) for p in outline.points
    ]
    for text, sources in planned:
        for quote in extract_quotes(text):
            if not quote_in(quote, sources):
                raise ModelError(f"outline: quote not in its sources: {quote[:80]!r}")


def _schema(citable: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["lede", "points"],
        "properties": {
            "lede": {"type": "string", "minLength": 1, "maxLength": 300},
            "points": {
                "type": "array",
                "minItems": 1,
                "maxItems": MAX_POINTS,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["text", "via"],
                    "properties": {
                        "text": {"type": "string", "minLength": 1, "maxLength": 300},
                        "needs": {
                            "type": "array",
                            "maxItems": MAX_NEEDS,
                            "items": {"type": "string", "minLength": 1, "maxLength": 160},
                        },
                        "via": {
                            "type": "array",
                            "items": {"enum": citable},
                            "minItems": 1,
                            "uniqueItems": True,
                        },
                    },
                },
            },
        },
    }
