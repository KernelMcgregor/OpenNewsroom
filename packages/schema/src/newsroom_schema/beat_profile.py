# Generated from schemas/ by scripts/generate.py. Do not edit.
# ruff: noqa

from __future__ import annotations

from typing import Annotated, Any, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class CustomVoice(BaseModel):
    """
    The custom voice drafted from `settings.voice_samples` (ADR 0057): the style sections it adds to style.md, its fingerprint (voice_fingerprint.schema.json, checked in code), and the fields its samples left open, asked about first.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    style: Annotated[str, Field(min_length=1)]
    fingerprint: dict[str, Any]
    open: list[Literal["point_of_view", "opinion"]]


class QuietHours(BaseModel):
    """
    beat.yaml quiet_hours (ADR 0065, ADR 0066). Never inferred.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    start: Annotated[str, Field(pattern="^([01][0-9]|2[0-3]):[0-5][0-9]$")]
    end: Annotated[str, Field(pattern="^([01][0-9]|2[0-3]):[0-5][0-9]$")]


class Settings(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    voice: Annotated[str | None, Field(pattern="^[a-z][a-z0-9-]*$")] = None
    """
    A voice preset's slug (prompts/voices/; ADR 0051).
    """
    voice_samples: Annotated[
        list[Annotated[str, StringConstraints(min_length=1, max_length=8000)]] | None,
        Field(max_length=5, min_length=2),
    ] = None
    """
    A custom voice instead of a preset: 2 to 5 samples of writing the owner likes, drafted into a voice by voice-draft (ADR 0056, ADR 0057). Never with `voice`.
    """
    audience: Annotated[str | None, Field(max_length=300, min_length=1)] = None
    editorial_line: Annotated[str | None, Field(max_length=600)] = None
    """
    The owner's line in their own words; empty for neutral.
    """
    single_source_briefs: bool | None = None
    auto_write: bool | None = None
    humanize: bool | None = None
    research_depth: Literal["quick", "standard", "deep"] | None = None
    """
    beat.yaml research.depth (ADR 0060): quick, standard or deep. Never inferred.
    """
    research_perspectives: Literal["full_picture", "lean_to_line", "mostly_our_side"] | None = None
    """
    beat.yaml research.perspectives (ADR 0060): which sides the perspective step looks from. Never inferred.
    """
    schedule: Annotated[str | None, Field(max_length=60, min_length=9)] = None
    """
    When full sweeps run, as a 5-field cron.
    """
    max_stories_per_day: Annotated[int | None, Field(ge=1, le=50)] = None
    fast_lane: bool | None = None
    fast_lane_minutes: Literal[5, 15, 30] | None = None
    """
    beat.yaml fast_lane_minutes (ADR 0065, ADR 0066). Never inferred.
    """
    timezone: Annotated[str | None, Field(max_length=64, min_length=1)] = None
    """
    beat.yaml timezone, an IANA name (ADR 0065, ADR 0066). Never inferred.
    """
    quiet_hours: QuietHours | None = None
    """
    beat.yaml quiet_hours (ADR 0065, ADR 0066). Never inferred.
    """
    approval: Literal["queue", "auto_after_checks"] | None = None
    breaking_approval: Literal["queue", "follow_beat"] | None = None
    """
    beat.yaml breaking.approval (ADR 0064): queue (breaking stories always wait) or follow_beat. Never inferred.
    """
    publish: Annotated[
        list[Literal["site_markdown", "x_thread", "webhook"]] | None, Field(min_length=1)
    ] = None


class Evidence(BaseModel):
    """
    What a slot's value rests on.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    kind: Literal["description", "answer", "reaction", "decision", "setting"]
    ref: Annotated[str, Field(min_length=1)]
    """
    Which description, answer, reaction or queue decision.
    """
    text: str | None = None


class ProfileEntity(BaseModel):
    """
    An entity as the probe knows it. unverified: its X handles were proposed, not yet seen to exist.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    id: Annotated[str, Field(pattern="^[a-z]+/[a-z0-9][a-z0-9-]*$")]
    """
    kind/slug, as in entities.yaml.
    """
    kind: Annotated[str, Field(pattern="^[a-z]+$")]
    name: Annotated[str, Field(min_length=1)]
    aliases: list[Annotated[str, StringConstraints(min_length=1)]] | None = None
    x_handles: list[Annotated[str, StringConstraints(pattern=r"^@[A-Za-z0-9_]{1,15}$")]] | None = (
        None
    )
    unverified: bool | None = False


class StoryTypeWeight(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    type: Literal["breaking", "follow_up", "preview", "recap", "stat_feature", "brief"]
    weight: Annotated[float, Field(ge=0.0, le=1.0)]


class NamePitch(BaseModel):
    """
    Slot 1: the beat's name and one-line pitch. Written to beat.yaml.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    slug: Annotated[str, Field(pattern="^[a-z0-9][a-z0-9-]*$")]
    """
    The pack's folder name and beat.yaml beat.
    """
    display_name: Annotated[str, Field(min_length=1)]
    pitch: Annotated[str, Field(min_length=1)]


class NewsJudgment(BaseModel):
    """
    Slot 5: what counts as news. Written to news.md.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    rules: list[Annotated[str, StringConstraints(min_length=1)]]
    counted: list[Annotated[str, StringConstraints(min_length=1)]] | None = None
    """
    Examples that count as news.
    """
    not_counted: list[Annotated[str, StringConstraints(min_length=1)]] | None = None
    """
    Examples that do not.
    """


class XWatchlistItem(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    handle: Annotated[str, Field(pattern="^@[A-Za-z0-9_]{1,15}$")]
    trust: Literal["high", "medium", "low"]
    confirmed_by: Annotated[str | None, Field(min_length=1)] = None
    """
    The ref of the user's own answer that set this source's trust. A source is high trust only with one (docs/beat-probe.md: trust is never raised without the user saying so).
    """
    unverified: bool | None = None
    """
    Proposed by the probe and not seen yet: confirmed by the first sweep.
    """


class RssItem(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    url: Annotated[str, Field(pattern="^https?://\\S+$")]
    trust: Literal["high", "medium", "low"]
    confirmed_by: Annotated[str | None, Field(min_length=1)] = None
    """
    The ref of the user's own answer that set this source's trust. A source is high trust only with one (docs/beat-probe.md: trust is never raised without the user saying so).
    """
    unverified: bool | None = None
    """
    Proposed by the probe and not seen yet: confirmed by the first sweep.
    """


class ProfileSources(BaseModel):
    """
    Slot 7: sources and trust. Written to sources.yaml.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    x_watchlist: list[XWatchlistItem] | None = None
    rss: list[RssItem] | None = None
    search_seeds: list[Annotated[str, StringConstraints(min_length=1)]] | None = None


class AudienceVoice(BaseModel):
    """
    Slot 8: who reads the beat and how it sounds. Written to style.md.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    audience: Annotated[str, Field(min_length=1)]
    voice: list[Annotated[str, StringConstraints(min_length=1)]]
    """
    Voice notes, one each.
    """


class VolumeCadence(BaseModel):
    """
    Slot 10: volume and cadence. Written to beat.yaml.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    max_stories_per_day: Annotated[int, Field(ge=1)]
    schedule: Annotated[str, Field(pattern="^\\S+( \\S+){4}$")]
    """
    Cron expression for full sweeps (five fields).
    """
    fast_lane: bool


class ThinSourcing(BaseModel):
    """
    Slot 11: thin-sourcing tolerance. Written to beat.yaml.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    single_source_briefs: bool


class FactSource(BaseModel):
    """
    Slot 12: a suggested fact source. Suggested only; the probe never connects one.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    suggestion: Annotated[str, Field(min_length=1)]


class NamePitchSlot(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    value: NamePitch | None = None
    state: Literal["empty", "inferred", "asked", "confirmed"]
    """
    empty: nothing known. inferred: drafted from the description or a reaction. asked: answered in a question. confirmed: the user confirmed it.
    """
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    evidence: Annotated[list[Evidence] | None, Field(validate_default=True)] = []


class ScopeInSlot(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    value: list[Annotated[str, StringConstraints(min_length=1)]] | None = None
    state: Literal["empty", "inferred", "asked", "confirmed"]
    """
    empty: nothing known. inferred: drafted from the description or a reaction. asked: answered in a question. confirmed: the user confirmed it.
    """
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    evidence: Annotated[list[Evidence] | None, Field(validate_default=True)] = []


class ScopeOutSlot(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    value: list[Annotated[str, StringConstraints(min_length=1)]] | None = None
    state: Literal["empty", "inferred", "asked", "confirmed"]
    """
    empty: nothing known. inferred: drafted from the description or a reaction. asked: answered in a question. confirmed: the user confirmed it.
    """
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    evidence: Annotated[list[Evidence] | None, Field(validate_default=True)] = []


class EntitiesSlot(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    value: list[ProfileEntity] | None = None
    state: Literal["empty", "inferred", "asked", "confirmed"]
    """
    empty: nothing known. inferred: drafted from the description or a reaction. asked: answered in a question. confirmed: the user confirmed it.
    """
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    evidence: Annotated[list[Evidence] | None, Field(validate_default=True)] = []


class NewsJudgmentSlot(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    value: NewsJudgment | None = None
    state: Literal["empty", "inferred", "asked", "confirmed"]
    """
    empty: nothing known. inferred: drafted from the description or a reaction. asked: answered in a question. confirmed: the user confirmed it.
    """
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    evidence: Annotated[list[Evidence] | None, Field(validate_default=True)] = []


class StoryTypesSlot(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    value: list[StoryTypeWeight] | None = None
    state: Literal["empty", "inferred", "asked", "confirmed"]
    """
    empty: nothing known. inferred: drafted from the description or a reaction. asked: answered in a question. confirmed: the user confirmed it.
    """
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    evidence: Annotated[list[Evidence] | None, Field(validate_default=True)] = []


class SourcesSlot(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    value: ProfileSources | None = None
    state: Literal["empty", "inferred", "asked", "confirmed"]
    """
    empty: nothing known. inferred: drafted from the description or a reaction. asked: answered in a question. confirmed: the user confirmed it.
    """
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    evidence: Annotated[list[Evidence] | None, Field(validate_default=True)] = []


class AudienceVoiceSlot(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    value: AudienceVoice | None = None
    state: Literal["empty", "inferred", "asked", "confirmed"]
    """
    empty: nothing known. inferred: drafted from the description or a reaction. asked: answered in a question. confirmed: the user confirmed it.
    """
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    evidence: Annotated[list[Evidence] | None, Field(validate_default=True)] = []


class EditorialLineSlot(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    value: Annotated[str, StringConstraints(min_length=1)] | None = None
    state: Literal["empty", "inferred", "asked", "confirmed"]
    """
    empty: nothing known. inferred: drafted from the description or a reaction. asked: answered in a question. confirmed: the user confirmed it.
    """
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    evidence: Annotated[list[Evidence] | None, Field(validate_default=True)] = []


class VolumeCadenceSlot(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    value: VolumeCadence | None = None
    state: Literal["empty", "inferred", "asked", "confirmed"]
    """
    empty: nothing known. inferred: drafted from the description or a reaction. asked: answered in a question. confirmed: the user confirmed it.
    """
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    evidence: Annotated[list[Evidence] | None, Field(validate_default=True)] = []


class ThinSourcingSlot(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    value: ThinSourcing | None = None
    state: Literal["empty", "inferred", "asked", "confirmed"]
    """
    empty: nothing known. inferred: drafted from the description or a reaction. asked: answered in a question. confirmed: the user confirmed it.
    """
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    evidence: Annotated[list[Evidence] | None, Field(validate_default=True)] = []


class FactSourceSlot(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    value: FactSource | None = None
    state: Literal["empty", "inferred", "asked", "confirmed"]
    """
    empty: nothing known. inferred: drafted from the description or a reaction. asked: answered in a question. confirmed: the user confirmed it.
    """
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    evidence: Annotated[list[Evidence] | None, Field(validate_default=True)] = []


class BeatProfile(BaseModel):
    """
    The beat probe's target (docs/beat-probe.md): twelve slots, each with its value, state, confidence and the evidence behind it. Stored as a pack's profile.yaml; the engine never reads it.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    name_pitch: NamePitchSlot
    scope_in: ScopeInSlot
    scope_out: ScopeOutSlot
    entities: EntitiesSlot
    news_judgment: NewsJudgmentSlot
    story_types: StoryTypesSlot
    sources: SourcesSlot
    audience_voice: AudienceVoiceSlot
    editorial_line: EditorialLineSlot
    volume_cadence: VolumeCadenceSlot
    thin_sourcing: ThinSourcingSlot
    fact_source: FactSourceSlot
    unverified: list[str] | None = None
    """
    Handles and feeds the probe proposed that the first sweep hasn't confirmed yet (kept here: the pack files have no field for them).
    """
    settings: Settings | None = None
    """
    What the owner chose on step 1 of Add a beat (docs/beat-settings.md; ADR 0052). Each key present is the owner's; the beat is made from it over anything the probe inferred. Approval, publishing, auto-write and humanize are never inferred: absent, they take their safe defaults.
    """
    custom_voice: CustomVoice | None = None
    """
    The custom voice drafted from `settings.voice_samples` (ADR 0057): the style sections it adds to style.md, its fingerprint (voice_fingerprint.schema.json, checked in code), and the fields its samples left open, asked about first.
    """
    fact_source_suggestion: str | None = None
    """
    The fact source the probe suggested: shown to the owner, never connected.
    """
