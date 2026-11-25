# Generated from schemas/ by scripts/generate.py. Do not edit.
# ruff: noqa

from __future__ import annotations

from typing import Annotated
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, RootModel


class XPost(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    id: Annotated[str, Field(pattern="^[0-9]+$")]
    handle: Annotated[str, Field(pattern="^@[A-Za-z0-9_]{1,15}$")]
    text: Annotated[str, Field(min_length=1)]
    created_at: AwareDatetime
    """
    UTC, whole seconds, Z suffix.
    """


class XPosts(RootModel[list[XPost]]):
    """
    Recorded X posts, as the scout's X source returns them.
    """

    root: Annotated[list[XPost], Field(title="XPosts")]
    """
    Recorded X posts, as the scout's X source returns them.
    """
