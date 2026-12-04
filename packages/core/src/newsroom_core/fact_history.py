"""Each claim of a story as the facts ledger holds it (ADR 0074): current, superseded by a newer
fact on the same key, or retracted, with the other facts on its key. What the story page and
`queue show` show; nothing here writes."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import Engine

from newsroom_memory.claims import Fact, FactLedger, Kind
from newsroom_memory.events import EventLog

State = Literal["current", "superseded", "retracted"]


@dataclass(frozen=True)
class FactRef:
    story_id: str
    position: int
    kind: Kind  # an attributed statement or opinion on the key is shown, never closes it
    text: str  # model output from a story: show as plain text
    value: str | None
    valid_at: datetime
    state: State


@dataclass(frozen=True)
class Retraction:
    at: datetime
    by: str
    reason: str


@dataclass(frozen=True)
class ClaimState:
    position: int  # the claim's place in its story, from 0
    kind: Kind
    entity: str | None
    attribute: str | None
    value: str | None
    valid_at: datetime
    state: State
    superseded_by: FactRef | None
    retracted: Retraction | None
    history: list[FactRef]  # the other facts on its entity and attribute, oldest first


def claim_states(engine: Engine, story_id: str) -> list[ClaimState]:
    """The story's claims that have facts, in order; a claim with none (never recorded) is
    left out."""
    ledger = FactLedger(engine)
    facts = ledger.of_stories([story_id])
    if not facts:
        return []
    retractions = {
        int(e.note["position"]): Retraction(
            e.at, str(e.note.get("by", "")), str(e.note.get("reason", ""))
        )
        for e in EventLog(engine).history(story_id)
        if e.status == "claim_retracted" and isinstance(e.note.get("position"), int)
    }
    states = []
    for (_, position), fact in sorted(facts.items()):
        closer = ledger.get(fact.superseded_by) if fact.superseded_by is not None else None
        history = (ledger.history(fact.entity, fact.attribute_key)
                   if fact.entity and fact.attribute_key else [])  # fmt: skip
        states.append(ClaimState(
            position=position, kind=fact.kind, entity=fact.entity, attribute=fact.attribute_key,
            value=fact.value, valid_at=fact.valid_at, state=_state(fact),
            superseded_by=_ref(closer) if closer and not fact.retracted else None,
            retracted=retractions.get(position) if fact.retracted else None,
            history=[_ref(f) for f in history if f.id != fact.id],
        ))  # fmt: skip
    return states


def _state(fact: Fact) -> State:
    if fact.retracted:
        return "retracted"
    return "superseded" if fact.expired_at is not None else "current"


def _ref(fact: Fact) -> FactRef:
    return FactRef(fact.story_id, fact.position, fact.kind, fact.text, fact.value,
                   fact.valid_at, _state(fact))  # fmt: skip
