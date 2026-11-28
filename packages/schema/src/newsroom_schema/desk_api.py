# Generated from schemas/ by scripts/generate.py. Do not edit.
# ruff: noqa

from __future__ import annotations

from typing import Annotated, Any, Literal
from pydantic import BaseModel, ConfigDict, Field, RootModel


class DeskApi(RootModel[Any]):
    root: Annotated[Any, Field(title="DeskApi")]
    """
    What the desk API (ADR 0031) answers: the web UI's contract with the engine. Generated into Pydantic models (newsroom_schema.desk_api) and TypeScript types.
    """


class Verdicts(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    pass_: Annotated[int, Field(alias="pass", ge=0)]
    needs_review: Annotated[int, Field(ge=0)]
    fail: Annotated[int, Field(ge=0)]


class StorySummary(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    id: str
    beat: str
    type: str
    status: Literal["draft", "queued", "approved", "published", "rejected"]
    headline: str
    dek: str | None
    created: str
    """
    UTC, YYYY-MM-DDTHH:MM:SSZ
    """
    outcome: Literal["pass", "block"] | None
    """
    The verifier's review; null before one exists
    """
    claims: Verdicts
    sources: Annotated[int, Field(ge=0)]
    problems: list[str]
    needs_human: list[str]


class Source(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    id: str
    url: str
    kind: str
    trust: Literal["high", "medium", "low"]
    outlet: str | None
    title: str | None
    published_at: str | None
    text: str | None
    """
    The stored evidence: untrusted scraped text, to be shown as plain text only
    """


class Event(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    at: str
    status: str
    note: dict[str, Any]


class StoryDetail(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    summary: StorySummary
    story: dict[str, Any]
    """
    The story file's frontmatter, as story.schema.json defines it
    """
    body: str
    """
    The story's markdown: render with raw HTML off
    """
    sources: list[Source]
    events: list[Event]


class Approval(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    published: list[str]
    failed: list[str]
    skipped: list[str]
    errors: dict[str, str]


class Rejection(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    status: Literal["rejected"]


class Beat(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    beat: str
    """
    The beat's slug
    """
    name: str
    """
    How the desk shows the beat
    """
    description: str
    """
    One line on what it covers; may be empty
    """
    approval: Literal["queue", "auto", "auto_after_checks"]
    max_stories_per_day: int
    single_source_briefs: bool


class ProbeQuestion(BaseModel):
    """
    One question the beat probe asks (docs/beat-probe.md), with quick replies. Model-written: show as plain text.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    id: str
    slot: str
    """
    The profile slot it asks about
    """
    mode: Literal["open", "confirm", "edge_case"]
    text: str
    chips: list[str]


class ProbeSlot(BaseModel):
    """
    One slot of the playback, Here's what I understood: plain sentences written by code from the slot's value. Show as plain text.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    name: str
    label: str
    required: bool
    state: Literal["empty", "inferred", "asked", "confirmed"]
    """
    inferred lines are shown dotted
    """
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    sentences: list[str]


class Probe(BaseModel):
    """
    A beat probe session (ADR 0035): asking questions, then the playback, then confirmed into a beat.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    id: str
    name: str
    description: str
    status: Literal["asking", "playback", "confirmed"]
    asked: Annotated[int, Field(ge=0)]
    """
    Questions answered so far
    """
    max_questions: Annotated[int, Field(ge=0)]
    question: ProbeQuestion | None
    """
    The question waiting for an answer; null outside asking
    """
    slots: list[ProbeSlot]
    beat: str | None
    """
    The beat's slug, once confirmed
    """
    problems: list[str]
    """
    Why the last confirm didn't save the beat
    """
