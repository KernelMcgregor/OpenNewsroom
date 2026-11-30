# Generated from schemas/ by scripts/generate.py. Do not edit.
# ruff: noqa

from __future__ import annotations

from typing import Annotated, Literal
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints


class Source(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    id: Annotated[str, Field(pattern="^ev_[A-Za-z0-9]+$")]
    url: Annotated[str, Field(pattern="^https?://\\S+$")]
    kind: Literal["x_post", "article", "document", "search_result", "video", "other"]
    trust: Literal["high", "medium", "low"]


class Claim(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    text: Annotated[str, Field(min_length=1)]
    verdict: Literal["pass", "fail", "needs_review"]
    via: list[Annotated[str, StringConstraints(pattern=r"^(data:[a-z0-9_]+/\S+|ev_[A-Za-z0-9]+)$")]]
    """
    What supports the claim: fact-source rows (data:<table>/<key>) and/or evidence ids. At least one for an agent's story; none for a person's, whose claims nothing has checked (ADR 0046).
    """


class ChannelState(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    status: Literal["pending", "published", "failed"]
    remote_id: str | None = None
    url: Annotated[str | None, Field(pattern="^https?://\\S+$")] = None
    published_at: AwareDatetime | None = None
    """
    UTC time, ISO 8601, whole seconds, Z suffix (e.g. 2026-11-24T14:05:00Z).
    """


class Hero(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    type: Literal["image", "video"]
    url: Annotated[str, Field(pattern="^https?://\\S+$")]
    caption: str | None = None
    credit: Annotated[str, Field(min_length=1)]
    licence: Annotated[str, Field(min_length=1)]


class Review(BaseModel):
    """
    The verifier's report on this story, for the person who approves it (ADR 0009).
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    outcome: Literal["pass", "block"]
    """
    pass, or block: still failing after the writer's revisions.
    """
    problems: list[str]
    """
    What the verifier found wrong, story-wide and per claim.
    """
    needs_human: list[str]
    """
    Why a person must approve, even if the outcome is pass.
    """


class Story(BaseModel):
    """
    Frontmatter of a story markdown file. The story file is the source of truth; publishers render from it and never change it.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: Literal[3]
    """
    Version of this story file format. 3 adds author and ready_to_write (ADR 0046).
    """
    author: Literal["agent", "human"] | None = "agent"
    """
    Who wrote the copy: agent (the newsroom's writer, checked by the verifier) or human (a person, via I'll write it; not checked, its claims kept as needs_review). Internal: never shown to readers (ADRs 0038, 0046).
    """
    id: Annotated[str, Field(pattern="^st_[0-7][0-9A-HJKMNP-TV-Z]{25}$")]
    """
    st_ followed by a ULID.
    """
    beat: Annotated[str, Field(pattern="^[a-z0-9][a-z0-9-]*$")]
    """
    Beat pack name, e.g. city-hall.
    """
    type: Literal["breaking", "follow_up", "preview", "recap", "stat_feature", "brief"]
    """
    Story type; each has its own template in the beat pack.
    """
    headline: Annotated[str, Field(min_length=1)]
    label: Literal["Opinion", "Analysis"] | None = None
    """
    What kind of story it is, from the beat's voice (Opinion: opinion; Opinion: analysis): shown to readers. Says nothing about how it was made (ADRs 0038, 0050).
    """
    dek: Annotated[str | None, Field(min_length=1)] = None
    """
    Standfirst under the headline.
    """
    status: Literal["draft", "ready_to_write", "queued", "approved", "published", "rejected"]
    """
    ready_to_write: researched and outlined, waiting for a person to say Write article (a beat with auto-write off, ADR 0044); no body or claims yet, never published.
    """
    created: AwareDatetime
    """
    When the story was created. Sets the file's stories/YYYY/MM/DD/ folder.
    """
    thread: Annotated[str | None, Field(pattern="^thread/[a-z0-9][a-z0-9-]*$")] = None
    """
    Ongoing storyline this story belongs to.
    """
    entities: list[Annotated[str, StringConstraints(pattern=r"^[a-z]+/[a-z0-9][a-z0-9-]*$")]]
    """
    Canonical entity ids from the beat pack's entities.yaml.
    """
    related: (
        list[Annotated[str, StringConstraints(pattern=r"^st_[0-7][0-9A-HJKMNP-TV-Z]{25}$")]] | None
    ) = None
    """
    Earlier stories this one builds on.
    """
    sources: list[Source]
    claims: list[Claim]
    channels: dict[str, ChannelState] | None = None
    """
    Per-publisher state, keyed by publisher name.
    """
    hero: Hero | None = None
    review: Review | None = None
