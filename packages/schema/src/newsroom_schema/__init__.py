"""Story file and API contracts (JSON Schema) and generated models."""

import json
from functools import cache
from importlib.resources import files
from typing import Any

from newsroom_schema.beat_profile import BeatProfile
from newsroom_schema.story import ChannelState, Claim, Hero, Source, Story

__all__ = [
    "BeatProfile",
    "ChannelState",
    "Claim",
    "Hero",
    "Source",
    "Story",
    "load_schema",
    "upgrade_story",
]


@cache
def load_schema(name: str) -> dict[str, Any]:
    """Return a JSON Schema from this package, e.g. load_schema("story")."""
    text = files("newsroom_schema").joinpath("schemas", f"{name}.schema.json").read_text()
    schema: dict[str, Any] = json.loads(text)
    return schema


def upgrade_story(data: dict[str, Any]) -> dict[str, Any]:
    """A story's frontmatter in the current format (`schema_version: 3`), from any older one.

    Version 1 had a required `ai_disclosure` line; version 2 has none (ADR 0038). Version 3 adds
    `author` (ADR 0046): every story before it was an agent's. Stories saved or exported before
    still load: the line is dropped and the author set, nothing else changes. Returns a new
    dict; anything that isn't version 1 or 2 comes back as it was, for the schema to judge.
    """
    version = data.get("schema_version")
    if version not in (1, 2):
        return data
    upgraded = {key: value for key, value in data.items() if key != "ai_disclosure"}
    upgraded["schema_version"] = 3
    upgraded.setdefault("author", "agent")
    return upgraded
