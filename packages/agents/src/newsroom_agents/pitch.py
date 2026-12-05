"""The pitch (spec: Assignments, "research this topic"; ADR 0023). A person assigns a topic; the
research comes back as a pitch before anything is written: findings, one to four possible
angles, and how strong the sourcing is. The topic is the person's own words, so it's part of the
request; everything found is untrusted data, and every finding and angle may cite only items it
was shown (the schema enforces it). The person picks an angle, and the normal pipeline writes it.
"""

from dataclasses import asdict, dataclass
from typing import Any, Literal

from newsroom_agents.desk import STORY_TYPES
from newsroom_agents.models import Model, ModelTask, Untrusted
from newsroom_agents.prompts import Prompt
from newsroom_memory.evidence import StoredEvidence

Sourcing = Literal["strong", "moderate", "weak"]
# A follow-up names the story it follows; the pipeline's threads decide that, not the pitch.
PITCH_TYPES = [t for t in STORY_TYPES if t != "follow_up"]


@dataclass(frozen=True)
class Finding:
    text: str
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class Angle:
    angle: str
    story_type: str
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class Pitch:
    findings: tuple[Finding, ...]
    angles: tuple[Angle, ...]
    sourcing: Sourcing
    sourcing_reason: str

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "Pitch":
        return cls(
            tuple(Finding(f["text"], tuple(f["evidence_ids"])) for f in data["findings"]),
            tuple(
                Angle(a["angle"], a["story_type"], tuple(a["evidence_ids"])) for a in data["angles"]
            ),
            data["sourcing"],
            data["sourcing_reason"],
        )


class Pitcher:
    def __init__(self, model: Model, prompt: Prompt) -> None:
        self._model, self._prompt = model, prompt

    def pitch(
        self,
        beat: str,
        topic: str,
        evidence: list[StoredEvidence],
        remembered: frozenset[str] = frozenset(),
        answers: tuple[tuple[str, str], ...] = (),
    ) -> Pitch:
        """`remembered`: ids among `evidence` the beat kept before (ADR 0077), what we already
        have, labelled so. `answers`: what the beat's databases hold on the topic (ADR 0071),
        each a q_ id and the answer as read (what it covers, then its rows)."""
        if not evidence and not answers:
            return Pitch((), (), "weak", "The research found nothing on this topic.")
        task = ModelTask(
            name="pitch.assignment",
            system=self._prompt.system,
            request=self._prompt.fill(beat=beat, topic=" ".join(topic.split())),
            data=(
                *(Untrusted(e.id, _describe(e, e.id in remembered)) for e in evidence),
                *(Untrusted(ref, shown) for ref, shown in answers),
            ),
            schema=_schema([e.id for e in evidence] + [ref for ref, _ in answers]),
        )
        out = self._model.complete(task).output
        return Pitch.from_json(out)


def _describe(e: StoredEvidence, remembered: bool = False) -> str:
    item = e.item
    when = item.published_at.date().isoformat() if item.published_at else "undated"
    memory = ", from our memory" if remembered else ""
    return (
        f"[{item.kind}, {item.trust} trust, from {item.source or 'unknown'}, {when}{memory}]\n"
        f"{item.text}"
    )


def _schema(ids: list[str]) -> dict[str, Any]:
    cited = {"type": "array", "items": {"enum": ids}, "minItems": 1, "uniqueItems": True}
    text = {"type": "string", "minLength": 1, "maxLength": 400}
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["findings", "angles", "sourcing", "sourcing_reason"],
        "properties": {
            "findings": {"type": "array", "maxItems": 8, "items": {
                "type": "object", "additionalProperties": False,
                "required": ["text", "evidence_ids"],
                "properties": {"text": text, "evidence_ids": cited}}},
            "angles": {"type": "array", "maxItems": 4, "items": {
                "type": "object", "additionalProperties": False,
                "required": ["angle", "story_type", "evidence_ids"],
                "properties": {"angle": {**text, "maxLength": 300},
                               "story_type": {"enum": PITCH_TYPES}, "evidence_ids": cited}}},
            "sourcing": {"enum": ["strong", "moderate", "weak"]},
            "sourcing_reason": text,
        },
    }  # fmt: skip
