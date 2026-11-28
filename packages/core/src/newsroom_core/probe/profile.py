"""The beat profile's question picker (docs/beat-probe.md, Question strategy): score each open
slot by how much an answer would change the profile, ask about the highest, stop when ready."""

from typing import Any, Literal, Protocol

from newsroom_schema.beat_profile import BeatProfile, Evidence

type SlotName = Literal[
    "name_pitch",
    "scope_in",
    "scope_out",
    "entities",
    "news_judgment",
    "story_types",
    "sources",
    "audience_voice",
    "editorial_line",
    "volume_cadence",
    "thin_sourcing",
    "fact_source",
]
type State = Literal["empty", "inferred", "asked", "confirmed"]

# Broad to narrow (the spec's slot order): ties go to the earlier slot, so scope comes before
# entities and entities before voice.
FUNNEL: tuple[SlotName, ...] = (
    "name_pitch",
    "scope_in",
    "scope_out",
    "entities",
    "news_judgment",
    "story_types",
    "sources",
    "audience_voice",
    "editorial_line",
    "volume_cadence",
    "thin_sourcing",
    "fact_source",
)
OPTIONAL_SLOTS: frozenset[SlotName] = frozenset({"editorial_line", "thin_sourcing", "fact_source"})
REQUIRED_SLOTS: tuple[SlotName, ...] = tuple(s for s in FUNNEL if s not in OPTIONAL_SLOTS)

REQUIRED_WEIGHT = 1.0
OPTIONAL_WEIGHT = 0.4

# Downstream impact: how many agents read the slot (docs/beat-probe.md, How the profile drives
# the agents). Scope and news judgment reach the scout, desk and researcher; voice only the writer.
IMPACT: dict[SlotName, float] = {
    "name_pitch": 1.0,  # desk
    "scope_in": 3.0,  # scout, desk, researcher
    "scope_out": 3.0,
    "entities": 2.0,  # scout, researcher
    "news_judgment": 3.0,  # scout, desk, researcher
    "story_types": 2.0,  # desk, writer
    "sources": 2.0,  # scout, verifier
    "audience_voice": 1.0,  # writer
    "editorial_line": 1.0,  # writer
    "volume_cadence": 2.0,  # scout (schedule), desk (daily cap)
    "thin_sourcing": 1.0,  # desk
    "fact_source": 1.0,  # researcher
}

READY_CONFIDENCE = 0.7
MAX_QUESTIONS = 8


class Slot(Protocol):
    """What every profile slot has besides its value."""

    @property
    def state(self) -> State: ...
    @property
    def confidence(self) -> float: ...
    @property
    def evidence(self) -> list[Evidence] | None: ...


def empty_profile() -> BeatProfile:
    """A profile with nothing known: every slot empty, at zero confidence."""
    return BeatProfile.model_validate(
        {name: {"state": "empty", "confidence": 0.0} for name in FUNNEL}
    )


def slot(profile: BeatProfile, name: SlotName) -> Slot:
    found: Slot = getattr(profile, name)
    return found


def has_value(profile: BeatProfile, name: SlotName) -> bool:
    """The slot holds something: not None, an empty list or blank text, at any depth."""
    return _filled(getattr(profile, name).value)


def _filled(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple)):
        return any(_filled(v) for v in value)
    if hasattr(value, "model_dump"):
        return any(_filled(v) for v in value.model_dump().values())
    if isinstance(value, dict):
        return any(_filled(v) for v in value.values())
    return True  # a number or a flag


def is_settled(profile: BeatProfile, name: SlotName) -> bool:
    """Filled and at least READY_CONFIDENCE sure: nothing to ask."""
    current = slot(profile, name)
    return (current.state == "confirmed" or current.confidence >= READY_CONFIDENCE) and (
        current.state != "empty" and has_value(profile, name)
    )


def is_ready(profile: BeatProfile) -> bool:
    """Every required slot holds something, at least READY_CONFIDENCE sure."""
    return all(is_settled(profile, name) for name in REQUIRED_SLOTS)


def priority(name: SlotName, current: Slot) -> float:
    """(1 - confidence) x weight x downstream impact. An empty slot counts as fully uncertain."""
    # Nothing in it, whatever its state or number says: fully uncertain.
    empty = current.state == "empty" or not _filled(getattr(current, "value", None))
    confidence = 0.0 if empty else current.confidence
    weight = OPTIONAL_WEIGHT if name in OPTIONAL_SLOTS else REQUIRED_WEIGHT
    return (1.0 - confidence) * weight * IMPACT[name]


def next_slot(profile: BeatProfile, asked_count: int) -> SlotName | None:
    """The slot to ask about next, or None once the profile is ready or MAX_QUESTIONS are asked.
    Never a slot the user has confirmed."""
    if asked_count >= MAX_QUESTIONS or is_ready(profile):
        return None
    # Open slots only: one already settled (or confirmed) isn't worth a question.
    scored = [
        (round(priority(name, slot(profile, name)), 9), -i, name)
        for i, name in enumerate(FUNNEL)
        # A confirmed slot is never re-asked, unless it holds nothing: then it must be asked.
        if not is_settled(profile, name)
        and (slot(profile, name).state != "confirmed" or not has_value(profile, name))
    ]
    best = max(scored, default=None)
    if best is None or best[0] <= 0:
        return None
    return best[2]
