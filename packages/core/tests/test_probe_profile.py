"""The beat profile's question picker: which slot to ask about next, and when to stop."""

import pytest

from newsroom_core.probe.profile import (
    FUNNEL,
    IMPACT,
    MAX_QUESTIONS,
    READY_CONFIDENCE,
    REQUIRED_SLOTS,
    SlotName,
    State,
    empty_profile,
    is_ready,
    next_slot,
    priority,
)
from newsroom_schema import BeatProfile

OPTIONAL: tuple[SlotName, ...] = ("editorial_line", "thin_sourcing", "fact_source")


# Something in each slot: a slot the probe has inferred or asked about holds a value.
FILLER: dict[str, object] = {
    "name_pitch": {"slug": "x", "display_name": "X", "pitch": "p"},
    "scope_in": ["a"],
    "scope_out": ["b"],
    "entities": [{"id": "person/a", "kind": "person", "name": "A"}],
    "news_judgment": {"rules": ["r"]},
    "story_types": [{"type": "breaking", "weight": 1}],
    "sources": {"search_seeds": ["s"]},
    "audience_voice": {"audience": "a", "voice": ["v"]},
    "editorial_line": "neutral",
    "volume_cadence": {"max_stories_per_day": 1, "schedule": "0 * * * *", "fast_lane": False},
    "thin_sourcing": {"single_source_briefs": False},
    "fact_source": {"suggestion": "s"},
}


def _set(profile: BeatProfile, name: SlotName, state: State, confidence: float) -> None:
    slot = getattr(profile, name)
    slot.state = state
    slot.confidence = confidence
    slot.value = None if state == "empty" else FILLER[name]


def _all(profile: BeatProfile, state: State, confidence: float) -> BeatProfile:
    for name in FUNNEL:
        _set(profile, name, state, confidence)
    return profile


def test_empty_profile_has_every_slot_empty() -> None:
    profile = empty_profile()
    for name in FUNNEL:
        slot = getattr(profile, name)
        assert (slot.state, slot.confidence, slot.value) == ("empty", 0.0, None)
    assert len(FUNNEL) == 12
    assert set(REQUIRED_SLOTS) == set(FUNNEL) - set(OPTIONAL)


def test_impact_ranks_scope_and_news_judgment_highest_and_voice_lowest() -> None:
    top = max(IMPACT.values())
    assert IMPACT["scope_in"] == IMPACT["scope_out"] == IMPACT["news_judgment"] == top
    assert IMPACT["audience_voice"] == min(IMPACT.values())
    assert IMPACT["entities"] > IMPACT["audience_voice"]


def test_priority_is_uncertainty_times_weight_times_impact() -> None:
    profile = empty_profile()
    _set(profile, "scope_in", "inferred", 0.25)
    assert priority("scope_in", profile.scope_in) == pytest.approx(0.75 * 1.0 * IMPACT["scope_in"])
    _set(profile, "editorial_line", "inferred", 0.5)
    expected = 0.5 * 0.4 * IMPACT["editorial_line"]
    assert priority("editorial_line", profile.editorial_line) == pytest.approx(expected)


def test_next_slot_on_an_empty_profile_is_the_broadest_high_impact_slot() -> None:
    # scope_in, scope_out and news_judgment tie; funnel order picks scope_in.
    assert next_slot(empty_profile(), 0) == "scope_in"


def test_ties_break_by_funnel_order() -> None:
    profile = _all(empty_profile(), "inferred", 0.9)
    # Entities and voice equally uncertain: entities touches more agents, so it comes first.
    _set(profile, "audience_voice", "inferred", 0.2)
    _set(profile, "entities", "inferred", 0.2)
    voice = priority("audience_voice", profile.audience_voice)
    entities = priority("entities", profile.entities)
    assert entities > voice
    assert next_slot(profile, 0) == "entities"
    # An exact tie between two equal-impact slots goes to the earlier one in the funnel.
    profile = _all(empty_profile(), "inferred", 0.9)
    _set(profile, "scope_out", "inferred", 0.1)
    _set(profile, "news_judgment", "inferred", 0.1)
    _set(profile, "scope_in", "inferred", 0.1)
    assert next_slot(profile, 0) == "scope_in"
    _set(profile, "scope_in", "confirmed", 0.1)
    assert next_slot(profile, 0) == "scope_out"


def test_the_most_uncertain_high_impact_slot_wins() -> None:
    profile = _all(empty_profile(), "inferred", 0.6)
    _set(profile, "audience_voice", "empty", 0.0)  # 1.0 * 1.0 * low impact
    _set(profile, "news_judgment", "inferred", 0.3)  # 0.7 * 1.0 * high impact
    assert next_slot(profile, 0) == "news_judgment"


def test_confirmed_slots_are_never_chosen() -> None:
    profile = empty_profile()
    for name in FUNNEL:
        _set(profile, name, "confirmed", 0.0)
    _set(profile, "audience_voice", "inferred", 0.5)
    assert next_slot(profile, 0) == "audience_voice"
    _set(profile, "audience_voice", "confirmed", 0.5)
    assert next_slot(profile, 0) is None


def test_ready_when_every_required_slot_is_at_least_the_bar() -> None:
    profile = _all(empty_profile(), "inferred", READY_CONFIDENCE)
    for name in OPTIONAL:
        _set(profile, name, "empty", 0.0)  # optional slots don't hold it up
    assert is_ready(profile)
    assert next_slot(profile, 0) is None


def test_not_ready_below_the_bar_or_when_a_required_slot_is_empty() -> None:
    profile = _all(empty_profile(), "inferred", READY_CONFIDENCE)
    _set(profile, "audience_voice", "inferred", 0.69)
    assert not is_ready(profile)
    # The one slot holding things up is the one asked: settled slots aren't open.
    assert next_slot(profile, 0) == "audience_voice"
    profile = _all(empty_profile(), "inferred", READY_CONFIDENCE)
    _set(profile, "sources", "empty", 1.0)  # empty is never ready, whatever the number says
    assert not is_ready(profile)
    assert next_slot(profile, 0) == "sources"  # and counts as fully uncertain


def test_stops_after_eight_questions() -> None:
    assert MAX_QUESTIONS == 8
    profile = empty_profile()
    assert next_slot(profile, 7) is not None
    assert next_slot(profile, 8) is None
    assert next_slot(profile, 9) is None


def test_a_fully_certain_slot_is_not_open() -> None:
    profile = _all(empty_profile(), "inferred", 1.0)
    _set(profile, "audience_voice", "inferred", 0.5)
    assert next_slot(profile, 0) == "audience_voice"


def test_a_slot_with_nothing_in_it_is_never_settled() -> None:
    profile = _all(empty_profile(), "inferred", 0.9)
    profile.scope_in.value = []
    assert not is_ready(profile)
    assert next_slot(profile, 0) == "scope_in"


def test_a_confirmed_slot_with_nothing_in_it_is_asked_again() -> None:
    profile = _all(empty_profile(), "inferred", 0.9)
    _set(profile, "scope_out", "confirmed", 1.0)
    profile.scope_out.value = []
    assert next_slot(profile, 0) == "scope_out"
