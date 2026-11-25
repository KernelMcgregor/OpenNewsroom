# Generated from schemas/ by scripts/generate.py. Do not edit.
# ruff: noqa

from __future__ import annotations

from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field, RootModel, StringConstraints


class Entity(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    id: Annotated[str, Field(pattern="^[a-z]+/[a-z0-9][a-z0-9-]*$")]
    """
    kind/slug, e.g. person/maria-alvarez.
    """
    name: Annotated[str, Field(min_length=1)]
    aliases: list[Annotated[str, StringConstraints(min_length=1)]] | None = None
    """
    Other ways the entity is named. They drive dedupe and memory, so be thorough, but keep each one distinctive: a bare common word ("council") also matches other names ("County Council"). A leading "the" is ignored, so "The Times" and "Times" are the same name.
    """
    x_handles: list[Annotated[str, StringConstraints(pattern=r"^@[A-Za-z0-9_]{1,15}$")]] | None = (
        None
    )
    data_key: int | str | None = None
    """
    Row id of this entity in the fact source.
    """


class Entities(RootModel[list[Entity]]):
    """
    A beat pack's entities.yaml: canonical people, organizations and events with their aliases.
    """

    root: Annotated[list[Entity], Field(title="Entities")]
    """
    A beat pack's entities.yaml: canonical people, organizations and events with their aliases.
    """
