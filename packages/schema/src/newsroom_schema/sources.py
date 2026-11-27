# Generated from schemas/ by scripts/generate.py. Do not edit.
# ruff: noqa

from __future__ import annotations

from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class DocumentSource(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    kind: Literal["local_folder"]
    path: Annotated[str, Field(min_length=1)]


class XWatchlistItem(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    handle: Annotated[str, Field(pattern="^@[A-Za-z0-9_]{1,15}$")]
    trust: Literal["high", "medium", "low"]


class RssItem(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    url: Annotated[str, Field(pattern="^https?://\\S+$")]
    trust: Literal["high", "medium", "low"]
    full_text: bool | None = True
    """
    Read each new item's article page on the feed's own site for its full text (ADR 0025). False keeps only the feed's headline and summary.
    """


class Sources(BaseModel):
    """
    A beat pack's sources.yaml: where the scout looks.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    x_watchlist: list[XWatchlistItem] | None = None
    rss: list[RssItem] | None = None
    search_seeds: list[Annotated[str, StringConstraints(min_length=1)]] | None = None
    document_sources: list[DocumentSource] | None = None
    x_fixture: Annotated[str | None, Field(pattern="^[A-Za-z0-9_.][A-Za-z0-9_./-]*$")] = None
    """
    A JSON file of recorded X posts (x_posts.schema.json) the scout reads instead of the X API. Relative to the pack; for offline runs and tests.
    """
