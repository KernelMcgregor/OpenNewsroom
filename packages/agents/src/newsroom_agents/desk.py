"""The desk editor: decides whether a candidate becomes a story (spec: Architecture, Sourcing).

Dedupe comes first and needs no model: a candidate whose every item is already cited by a story
is skipped. Otherwise the small model sees the candidate's evidence and our recent coverage of
the same entities, all as untrusted data, and answers pitch, follow_up or skip. Items a story
already cites are shown as context but can't be the evidence for a new one, and the answer may
only name stories it was shown; the schema enforces both. Threads are assigned after the desk,
in code (newsroom_core.pipeline, ADR 0013): a pitch on an existing thread becomes a follow-up.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from newsroom_agents.models import Model, ModelError, ModelTask, Untrusted
from newsroom_agents.prompts import Prompt
from newsroom_agents.scout import Candidate
from newsroom_memory.evidence import StoredEvidence

Action = Literal["pitch", "follow_up", "skip"]
# "brief" is never the desk's choice: the pipeline makes a single-source story a brief.
StoryType = Literal["breaking", "follow_up", "preview", "recap", "stat_feature", "brief"]
STORY_TYPES = ["breaking", "follow_up", "preview", "recap", "stat_feature"]


@dataclass(frozen=True)
class Coverage:
    """One of our earlier stories: about the same entities, or `related` (found by Recall,
    naming others; `nearby`: context for what we already ran, never a story to follow; ADR 0077)."""

    story_id: str
    headline: str
    published: str  # YYYY-MM-DD
    nearby: bool = False
    # For the story a follow-up follows: what it reported that's still current, each with the
    # date it was true as of (ADR 0077, #234). The writer's background, never a source.
    claims: tuple[str, ...] = ()
    # Past coverage imported from the beat's archive (ADR 0078, #293): always `nearby`, its
    # `excerpt` the passage Recall found in it. Never checked by our verifier, never followed.
    imported: bool = False
    excerpt: str = ""


@dataclass(frozen=True)
class DeskLead:
    """A follow-up lead memory found in the candidate's own evidence (ADR 0079): a `change`
    (what we published said `said`; the evidence now says `now_says`) or an `answer` (a
    question an earlier story left open, `said`, that the evidence answers, `now_says`). Our
    copy and scraped text: data for the desk, never a source, never citable."""

    kind: Literal["change", "answer"]
    said: str
    now_says: str
    story_id: str | None  # the story that said it, or that asked the question


@dataclass(frozen=True)
class DeskDecision:
    action: Action
    reason: str
    story_type: StoryType | None
    angle: str | None
    follows: str | None  # the earlier story a follow_up advances
    evidence_ids: tuple[str, ...]  # the items that belong to this story


class Desk:
    def __init__(
        self, model: Model, prompt: Prompt, beat: str, news: str = "", line: str = ""
    ) -> None:
        self._model = model
        self._prompt = prompt
        self._beat = beat
        self._news = news.strip()  # the pack's news.md (ADR 0026)
        self._line = line.strip()  # the house style's editorial line (ADR 0040)

    def decide(
        self,
        candidate: Candidate,
        evidence: list[StoredEvidence],
        coverage: list[Coverage],
        cited: set[str],
        leads: Sequence[DeskLead] = (),
    ) -> DeskDecision:
        if set(candidate.evidence_ids) <= cited:
            return DeskDecision(
                "skip", "every item is already cited by a story", None, None, None, ()
            )
        evidence = [e for e in evidence if e.id in candidate.evidence_ids]
        usable = [e.id for e in evidence if e.id not in cited]
        if not usable:
            return DeskDecision(
                "skip", "none of the candidate's evidence is available", None, None, None, ()
            )
        task = ModelTask(
            name="desk.decide",
            system=_with_beat(self._prompt.system, self._news, self._line),
            request=self._prompt.fill(beat=self._beat, entities=", ".join(candidate.entities)),
            data=(
                *(Untrusted(e.id, _describe(e, e.id in cited)) for e in evidence),
                *(Untrusted(c.story_id, _covered(c)) for c in coverage),
                *(Untrusted(f"lead_{n}", _lead(lead)) for n, lead in enumerate(leads, 1)),
            ),
            # A related story is never the one a follow-up follows: threads stay in code
            schema=_schema(usable, [c.story_id for c in coverage if not c.nearby]),
        )
        out = self._model.complete(task).output
        decision = DeskDecision(
            action=out["action"],
            reason=out["reason"],
            story_type=out["story_type"],
            angle=out["angle"],
            follows=out["follows"],
            evidence_ids=tuple(out["evidence_ids"]),
        )
        check_decision(decision)
        if decision.action == "skip":  # nothing downstream may act on a skip's leftovers
            return DeskDecision("skip", decision.reason, None, None, None, ())
        return decision


def _covered(c: Coverage) -> str:
    excerpt = f"\n{c.excerpt}" if c.excerpt else ""
    return f"{_label(c)}\n{c.headline}{excerpt}"


def _label(c: Coverage) -> str:
    if c.imported:
        return f"[a story we ran before this newsroom, {c.published}: from our archive]"
    if c.nearby:
        return f"[a related story of ours, {c.published}: it names other people or events]"
    return f"[our story, {c.published}]"


def _lead(lead: DeskLead) -> str:
    """A lead as the desk reads it: what we said, or asked, and what the evidence says now."""
    ours = f" (our story {lead.story_id})" if lead.story_id else ""
    if lead.kind == "change":
        head = f"this candidate's evidence says other than what we published{ours}"
        return (
            f"[a lead from our memory: {head}]\nWe said: {lead.said}\nIt now says: {lead.now_says}"
        )
    head = f"this candidate's evidence answers a question an earlier story left open{ours}"
    return (
        f"[a lead from our memory: {head}]\nThe question: {lead.said}\nIt answers: {lead.now_says}"
    )


def _describe(e: StoredEvidence, cited: bool) -> str:
    item = e.item
    note = "[already cited by one of our stories]\n" if cited else ""
    when = item.published_at.date().isoformat() if item.published_at else "undated"
    meta = f"[{item.kind}, {item.trust} trust, from {item.source or 'unknown'}, {when}]"
    return f"{note}{meta}\n{item.text}"


def _schema(evidence_ids: list[str], story_ids: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["action", "reason", "story_type", "angle", "follows", "evidence_ids"],
        "properties": {
            "action": {"enum": ["pitch", "follow_up", "skip"]},
            "reason": {"type": "string", "minLength": 1, "maxLength": 400},
            "story_type": {"enum": [*STORY_TYPES, None]},
            "angle": {"type": ["string", "null"], "maxLength": 300},
            "follows": {"enum": [*story_ids, None]},
            "evidence_ids": {
                "type": "array",
                "items": {"enum": evidence_ids},
                "minItems": 1,
                "uniqueItems": True,
            },
        },
    }


def check_decision(d: DeskDecision) -> None:
    """Rules the schema can't say: what each action needs."""
    problem = None
    if d.action in ("pitch", "follow_up") and not (d.angle and d.story_type):
        problem = f"{d.action} needs an angle and a story type"
    elif d.action == "follow_up" and (d.follows is None or d.story_type != "follow_up"):
        problem = "follow_up needs the story it follows and the story type follow_up"
    elif d.action == "pitch" and (d.follows is not None or d.story_type == "follow_up"):
        problem = "a pitch is a new story and can't follow one; that's a follow_up"
    if problem:
        raise ModelError(f"desk.decide: {problem}")


def _with_beat(system: str, news: str, line: str) -> str:
    # The beat's news judgment (ADR 0026) and editorial line (ADR 0040) are the pack owner's
    # configuration, so they are instructions; scraped text never goes here.
    if news:
        system = f"{system}\n\nWhat counts as news on this beat, from its editors:\n\n{news}"
    if line:
        system = f"{system}\n\nThis beat's editorial line, from its editors:\n\n{line}"
    return system
