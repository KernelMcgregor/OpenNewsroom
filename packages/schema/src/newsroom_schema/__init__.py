"""Story file and API contracts (JSON Schema) and generated models."""

import json
from functools import cache
from importlib.resources import files
from typing import Any

from newsroom_schema.beat_profile import BeatProfile
from newsroom_schema.story import ChannelState, Claim, Hero, Source, Story

__all__ = ["BeatProfile", "ChannelState", "Claim", "Hero", "Source", "Story", "load_schema"]


@cache
def load_schema(name: str) -> dict[str, Any]:
    """Return a JSON Schema from this package, e.g. load_schema("story")."""
    text = files("newsroom_schema").joinpath("schemas", f"{name}.schema.json").read_text()
    schema: dict[str, Any] = json.loads(text)
    return schema
