"""Entity resolution from a beat pack's entities.yaml aliases."""

import pytest

from newsroom_memory.entities import EntityIndex, Mention, collisions, normalize
from newsroom_schema.entities import Entity

ENTITIES = [
    Entity(
        id="person/maria-alvarez",
        name="Maria Alvarez",
        aliases=["Mayor Alvarez", "the mayor"],
        x_handles=["@MayorAlvarez"],
    ),
    Entity(id="org/city-council", name="City Council", aliases=["the council", "council"]),
    Entity(
        id="event/transit-budget-vote",
        name="Transit budget vote",
        aliases=["the transit budget", "transit plan vote"],
    ),
]


@pytest.fixture
def index() -> EntityIndex:
    return EntityIndex(ENTITIES)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("the mayor", "person/maria-alvarez"),
        ("The Mayor", "person/maria-alvarez"),
        ("  the   MAYOR. ", "person/maria-alvarez"),
        ("mayor", "person/maria-alvarez"),
        ("Maria Alvarez", "person/maria-alvarez"),
        ("Mayor Alvarez", "person/maria-alvarez"),
        ("@mayoralvarez", "person/maria-alvarez"),
        ("the City Council", "org/city-council"),
        ("Transit Plan Vote", "event/transit-budget-vote"),
        ("nobody", None),
        ("", None),
    ],
)
def test_resolve(index: EntityIndex, name: str, expected: str | None) -> None:
    assert index.resolve(name) == expected


def test_normalize_folds_case_space_punctuation_and_leading_the() -> None:
    assert normalize("  The   Mayor\u2019s office! ") == "mayor's office"
    assert normalize("\uff2d\uff41\uff59\uff4f\uff52") == "mayor"  # full-width letters (NFKC)


def test_find_mentions_returns_each_entity_with_its_span(index: EntityIndex) -> None:
    text = "Mayor Alvarez told the council the transit plan vote would wait."
    assert index.find_mentions(text) == [
        Mention("person/maria-alvarez", 0, 13, "Mayor Alvarez"),
        Mention("org/city-council", 19, 30, "the council"),
        Mention("event/transit-budget-vote", 35, 52, "transit plan vote"),
    ]


def test_find_mentions_prefers_the_longest_alias(index: EntityIndex) -> None:
    mentions = index.find_mentions("The City Council met.")
    assert [(m.entity_id, m.text) for m in mentions] == [("org/city-council", "City Council")]


def test_find_mentions_respects_word_boundaries(index: EntityIndex) -> None:
    assert index.find_mentions("The councilor and the mayoral race.") == []
    assert [m.text for m in index.find_mentions("Mayor Alvarez's plan")] == ["Mayor Alvarez"]


def test_find_mentions_matches_handles(index: EntityIndex) -> None:
    assert [m.entity_id for m in index.find_mentions("cc @MayorAlvarez")] == [
        "person/maria-alvarez"
    ]


def test_shared_alias_is_a_collision() -> None:
    clash = Entity(id="org/county-council", name="County Council", aliases=["the council"])
    problems = collisions([*ENTITIES, clash])
    assert problems == ["'council' names both org/city-council and org/county-council"]
    with pytest.raises(ValueError, match="names both"):
        EntityIndex([*ENTITIES, clash])


@pytest.mark.parametrize(
    "text", [f"MAR{chr(0x130)}A ALVAREZ said", f"{chr(0x131)}van and Maria Alvarez"]
)
def test_find_mentions_never_crashes_on_odd_casing(index: EntityIndex, text: str) -> None:
    # Regex case-folding matches more than casefold() does; each mention maps back by alias.
    for mention in index.find_mentions(text):
        assert mention.entity_id == "person/maria-alvarez"


def test_short_and_all_caps_aliases_match_case_sensitively() -> None:
    index = EntityIndex(
        [
            Entity(id="place/united-states", name="United States", aliases=["US"]),
            Entity(id="team/miami-heat", name="Miami Heat", aliases=["Heat"]),
        ]
    )
    assert index.find_mentions("tell us more about the heat wave") == []
    assert [m.entity_id for m in index.find_mentions("The US and the Heat")] == [
        "place/united-states",
        "team/miami-heat",
    ]


def test_alias_with_nothing_to_match_on_is_a_problem() -> None:
    blank = Entity(id="org/x", name="X Corp", aliases=["!!!"])
    assert collisions([blank]) == ["'!!!' on org/x has no letters or digits to match on"]
