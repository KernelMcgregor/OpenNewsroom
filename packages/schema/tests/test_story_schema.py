"""The story JSON Schema, the generated models and the example story agree."""

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from newsroom_schema import Story, load_schema, upgrade_story

EXAMPLE = Path(__file__).parents[1] / "examples" / "transit-budget-vote-delayed.md"


def example_frontmatter() -> dict[str, Any]:
    _, frontmatter, _ = EXAMPLE.read_text().split("---\n", 2)
    data: dict[str, Any] = yaml.safe_load(frontmatter)
    return data


def schema_errors(data: dict[str, Any]) -> list[str]:
    validator = Draft202012Validator(load_schema("story"))
    return [error.message for error in validator.iter_errors(data)]


def test_schema_is_valid_json_schema() -> None:
    Draft202012Validator.check_schema(load_schema("story"))


def test_example_validates_against_schema_and_model() -> None:
    data = example_frontmatter()
    assert schema_errors(data) == []
    story = Story.model_validate(data)
    assert story.id == "st_01JD8K3Q5Z7X9V2B4N6M8P0R1T"
    assert story.claims[0].via == ["data:votes/5521"]


def _without(key: str) -> dict[str, Any]:
    data = example_frontmatter()
    del data[key]
    return data


def _with(path: list[str | int], value: Any) -> dict[str, Any]:
    data = copy.deepcopy(example_frontmatter())
    target: Any = data
    for step in path[:-1]:
        target = target[step]
    target[path[-1]] = value
    return data


INVALID = {
    "an AI disclosure line": _with(["ai_disclosure"], "Drafted with AI."),  # gone in v2
    "version 1": _with(["schema_version"], 1),
    "missing claims": _without("claims"),
    "unknown field": _with(["mood"], "upbeat"),
    "bad story id": _with(["id"], "st_123"),
    "unknown status": _with(["status"], "live"),
    "unknown verdict": _with(["claims", 0, "verdict"], "probably"),
    "via is free text": _with(["claims", 0, "via"], ["the mayor said so"]),
    "source without url scheme": _with(["sources", 0, "url"], "x.com/CityCouncil"),
    "hero without licence": _with(
        ["hero"], {"type": "image", "url": "https://a.b/c.jpg", "credit": "A"}
    ),
    "via data ref without a key": _with(["claims", 0, "via"], ["data:votes"]),
    "story id past the ULID range": _with(["id"], "st_81JD8K3Q5Z7X9V2B4N6M8P0R1T"),
    "created is not a date": _with(["created"], "banana"),
    "created has no offset": _with(["created"], "2026-11-24T14:05:00"),
}


@pytest.mark.parametrize("data", INVALID.values(), ids=INVALID.keys())
def test_invalid_frontmatter_is_rejected_by_schema_and_model(data: dict[str, Any]) -> None:
    assert schema_errors(data)
    with pytest.raises(ValidationError):
        Story.model_validate(data)


# Pydantic can't express these, so the story file loader runs the JSON Schema too.
SCHEMA_ONLY = {
    "duplicate entities": _with(["entities"], ["org/city-council", "org/city-council"]),
    "non-Z offset": _with(["created"], "2026-11-24T15:05:00+01:00"),
    "fractional seconds": _with(["created"], "2026-11-24T14:05:00.5Z"),
}


@pytest.mark.parametrize("data", SCHEMA_ONLY.values(), ids=SCHEMA_ONLY.keys())
def test_schema_catches_what_the_model_cannot(data: dict[str, Any]) -> None:
    assert schema_errors(data)


def test_a_version_1_story_upgrades_by_dropping_its_disclosure() -> None:
    current = example_frontmatter()
    old = {key: value for key, value in current.items() if key != "author"}
    old = {**old, "schema_version": 1, "ai_disclosure": "Drafted with AI."}
    upgraded = upgrade_story(old)
    assert upgraded == current  # ADR 0038, 0046: an agent's story, nothing else changes
    assert schema_errors(upgraded) == []
    assert old["ai_disclosure"] == "Drafted with AI."  # the input is left as it was


def test_a_version_2_story_upgrades_as_an_agents() -> None:
    current = example_frontmatter()
    old = {**{k: v for k, v in current.items() if k != "author"}, "schema_version": 2}
    assert upgrade_story(old) == current


def test_upgrade_leaves_the_current_version_and_unknown_ones_alone() -> None:
    current = example_frontmatter()
    assert upgrade_story(current) is current
    future = {**current, "schema_version": 4}
    assert upgrade_story(future) is future  # left for the schema to refuse


def test_only_a_persons_story_may_have_claims_with_no_sources() -> None:
    """ADR 0046: the schema's if/then; the Pydantic model can't say it, the story file check
    runs the schema."""
    story = example_frontmatter()
    empty = [{"text": "Something", "verdict": "needs_review", "via": []}]
    unsigned = {k: v for k, v in story.items() if k != "author"}
    assert schema_errors({**unsigned, "claims": empty})  # no author: an agent's story
    assert schema_errors({**story, "author": "agent", "claims": empty})
    assert schema_errors({**story, "author": "human", "claims": empty}) == []


@pytest.mark.parametrize(
    ("fact", "ok"),
    [
        (None, True),  # a claim with no label: every story from before labels (ADR 0074)
        (
            {"kind": "fact", "entity": "event/a-vs-b", "attribute": "date", "value": "March 12"},
            True,
        ),
        ({"kind": "attributed", "entity": None, "attribute": None, "value": None}, True),
        ({"kind": "rumour"}, False),
        ({"kind": "fact", "attribute": "Fight Date"}, False),
        ({"kind": "fact", "entity": "Not An Id"}, False),
    ],
)
def test_a_claims_fact_label_is_checked(fact: dict[str, Any] | None, ok: bool) -> None:
    data = copy.deepcopy(example_frontmatter())
    if fact is not None:
        data["claims"][0]["fact"] = fact
    assert (schema_errors(data) == []) is ok
    if ok:
        Story.model_validate(data)
    else:
        with pytest.raises(ValidationError):
            Story.model_validate(data)
