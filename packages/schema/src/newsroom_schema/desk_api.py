# Generated from schemas/ by scripts/generate.py. Do not edit.
# ruff: noqa

from __future__ import annotations

from typing import Annotated, Any, Literal
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, RootModel, StringConstraints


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
    author: Literal["agent", "human"]
    """
    human: a person wrote it, not fact-checked (ADR 0046)
    """
    writing: bool
    """
    A ready_to_write story being written now, after Write article (ADR 0045)
    """
    id: str
    beat: str
    type: str
    status: Literal["draft", "ready_to_write", "queued", "approved", "published", "rejected"]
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


class RestsOnItem(RootModel[int]):
    root: Annotated[int, Field(ge=1)]


class DataMeaning(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    column: str
    """
    table.column
    """
    meaning: str
    """
    The meaning in plain words; empty when there's none. Plain text
    """
    state: Literal["confirmed", "inferred", "none"]
    """
    confirmed: the owner's; inferred: drafted, shown dotted; none: no meaning yet
    """


class NotedQuestion(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    question: str
    """
    Model output about scraped text: show as plain text only
    """
    answered: bool


class Takeaway(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    fact: str
    quotes: list[str]
    """
    Exact words from the source, checked against its stored text
    """


class OutlinePoint(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    text: str
    via: list[str]
    needs: list[str] | None = None
    """
    What the point still lacks that the beat's own data could state, as questions (ADR 0071); asked of the database, never written
    """


class HandDraft(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    headline: Annotated[str, Field(max_length=300, min_length=1)]
    dek: Annotated[str | None, Field(max_length=500)] = None
    body: Annotated[str, Field(max_length=50000, min_length=1)]
    """
    Markdown, saved exactly as written
    """


class QuoteCheck(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    warnings: list[str]
    """
    Quotes that don't match the story's stored evidence; warnings, never blocks (ADR 0046)
    """


class HandWritten(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    summary: StorySummary
    warnings: list[str]
    claims: Annotated[int, Field(ge=0)]
    """
    Listed as needs_review
    """
    claims_listed: bool
    """
    false: the extractor couldn't list them, so the ledger has none
    """


class Voice(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    slug: str
    name: str
    summary: str
    """
    One line: what it sounds like
    """
    point_of_view: Literal["first", "third"] | None
    opinion: Literal["none", "analysis", "opinion"] | None
    """
    analysis or opinion labels the beat's stories (ADR 0050)
    """
    example: str
    """
    Its first example paragraph: made up, for showing the voice
    """
    version: str


class Writing(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    status: Literal["writing"]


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
    mode: Literal["open", "confirm", "edge_case", "choice"]
    """
    choice: pick one of the chips (a custom voice's question, ADR 0057)
    """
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


class ProbeExample(BaseModel):
    """
    One example story the beat probe shows for a reaction (docs/beat-probe.md, Example stories to react to; ADR 0036). A real one is scraped text from a dry-run sweep; a hypothetical one was written by a model from the profile and is never news. Show every field as plain text.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    id: str
    kind: Literal["real", "hypothetical"]
    """
    A hypothetical example is labelled as one, never presented as news
    """
    headline: str
    source: str | None
    """
    Who published it (an X handle, a feed's title, a site); null for a hypothetical
    """
    url: str | None
    published_at: str | None
    """
    ISO 8601, UTC
    """
    excerpt: str | None
    """
    Plain text, at most about 400 characters
    """
    reaction: Literal["cover", "maybe", "skip"] | None
    """
    The owner's reaction, once given
    """
    reasons: list[str]
    """
    The reason chips the owner picked, from the reaction's fixed list
    """


class ProbeAnswered(BaseModel):
    """
    A question the probe asked and the owner's answer. Plain text.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    question: str
    answer: str


class ProbeSetting(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    name: Literal["voice", "auto_write", "humanize", "research", "cadence", "approval", "publish"]
    sentence: str
    chosen: bool
    """
    The owner's choice; false: the safe default
    """


class SettingOption(BaseModel):
    """
    One choice for a setting of kind choice.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    value: str
    label: str


class SettingField(BaseModel):
    """
    One setting on the Settings page (ADR 0037). A secret's value is never sent: at most a hint of its last four characters, and where it comes from.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    key: str
    """
    The environment variable, e.g. TAVILY_API_KEY
    """
    label: str
    help: str
    """
    One plain line on what it's for
    """
    secret: bool
    kind: Literal["text", "secret", "choice", "url"]
    options: list[SettingOption] | None
    """
    The choices, for kind choice; null otherwise
    """
    value: str | None
    """
    The effective value; always null for a secret
    """
    hint: str | None
    """
    For a secret that's set: four dots and its last four characters, or null when it's too short to show any
    """
    source: Literal["saved", "environment"] | None
    """
    Where the effective value comes from: the home's settings.env, or the environment, which wins; null when unset
    """


class SettingGroup(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    id: Literal["model", "sources", "publishing", "memory"]
    label: str
    fields: list[SettingField]


class ClaudeCodeStatus(BaseModel):
    """
    Whether the Claude Code CLI (the claude_code backend runs `claude -p`) is on this machine's PATH.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    installed: bool
    path: str | None


class Settings(BaseModel):
    """
    GET and POST /api/settings: every known setting, grouped, and the Claude Code status.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    groups: list[SettingGroup]
    claude_code: ClaudeCodeStatus


class ConnectionCheck(BaseModel):
    """
    POST /api/settings/test-model: one tiny task on the configured small model.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    ok: bool
    message: str
    """
    Plain words for the page
    """


class QuietHours(BaseModel):
    """
    beat.yaml quiet_hours (ADR 0065, ADR 0066). Never inferred.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    start: Annotated[str, Field(pattern="^([01][0-9]|2[0-3]):[0-5][0-9]$")]
    end: Annotated[str, Field(pattern="^([01][0-9]|2[0-3]):[0-5][0-9]$")]


class StepSettings(BaseModel):
    """
    A beat's step-1 settings (ADR 0052, ADR 0067): beat_profile.schema.json's Settings, copied so the web app's types come from this contract. A test fails if the two drift.
    """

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


class BeatVoice(BaseModel):
    """
    How a beat's voice came about (ADR 0067): a preset as it is, a preset edited by hand, a custom voice from samples, or one written by hand.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    kind: Literal["preset", "edited", "custom", "own"]
    preset: str | None
    """
    The preset, for preset and edited
    """


class BeatSettingsPage(BaseModel):
    """
    GET and POST /api/beats/{slug}/settings (ADR 0067): every step-1 setting, defaults filled in.
    """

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
    settings: StepSettings
    voice: BeatVoice
    kept: list[str]
    """
    Settings the beat holds in a form these can't show (written by hand): unset in settings, kept as written
    """
    updated: str
    """
    When the beat was last saved: send it back unchanged with a change, so the change never overwrites a save you haven't seen
    """


class BeatSettingsChange(BaseModel):
    """
    POST /api/beats/{slug}/settings (ADR 0067): every step-1 setting to save; one left out means its default.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    settings: StepSettings
    updated: str
    """
    BeatSettingsPage.updated, as read
    """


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


class BeatSources(BaseModel):
    """
    The parts of a beat's sources.yaml the beat settings page edits (ADR 0067), copied from sources.schema.json; a test fails if they drift. Recorded posts and document folders are files, kept by the engine.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    x_watchlist: list[XWatchlistItem] | None = None
    rss: list[RssItem] | None = None
    search_seeds: list[Annotated[str, StringConstraints(min_length=1)]] | None = None


class BeatEntity(BaseModel):
    """
    An entity as the beat settings page edits it (ADR 0067): entities.schema.json's Entity, copied; a test fails if they drift. data_key, its link to a fact row, travels with it, so renaming an entity keeps the link.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    id: Annotated[str, Field(pattern="^[a-z]+/[a-z0-9][a-z0-9-]*$")]
    """
    kind/slug, e.g. person/maria-alvarez.
    """
    name: Annotated[str, Field(min_length=1)]
    aliases: list[Annotated[str, StringConstraints(min_length=1)]] | None = None
    x_handles: list[Annotated[str, StringConstraints(pattern=r"^@[A-Za-z0-9_]{1,15}$")]] | None = (
        None
    )
    data_key: int | str | None = None
    """
    Row id of this entity in the fact source.
    """


class BeatBudget(BaseModel):
    """
    A beat's daily budgets (beat.schema.json's budget, copied; a test fails if they drift).
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    x_reads_per_day: Annotated[int, Field(ge=0)]
    llm_usd_per_day: Annotated[float, Field(ge=0.0)]
    searches_per_day: Annotated[int | None, Field(ge=0)] = None
    """
    Web searches a day (full sweeps run each search seed). Unset or 0: no web search.
    """


class BeatDetailsPage(BaseModel):
    """
    GET and POST /api/beats/{slug}/details (ADR 0067): the rest of a beat, as its files hold it.
    """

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
    news: str
    """
    news.md: scope, out of scope, what counts as news, story types
    """
    sources: BeatSources
    entities: list[BeatEntity]
    budget: BeatBudget
    updated: str
    """
    When the beat was last saved: send it back unchanged with a change
    """
    news_changed: bool
    """
    After a save: news.md changed, so the desk's evals are worth a run. Always false on a read.
    """


class BeatDetailsChange(BaseModel):
    """
    POST /api/beats/{slug}/details (ADR 0067): the rest of a beat, whole.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    name: Annotated[str, Field(min_length=1)]
    """
    Checked as beat.yaml's name, only when it changed
    """
    description: str
    news: str
    sources: BeatSources
    entities: list[BeatEntity]
    budget: BeatBudget
    updated: str
    """
    BeatDetailsPage.updated, as read
    """


class DatabaseConnectionSettings(BaseModel):
    """
    A database connection's settings (ADR 0068): connection.schema.json, copied so the web app's types come from this contract; a test fails if the two drift. Never the secret.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    name: Annotated[str, Field(pattern="^[a-z][a-z0-9_]{0,39}$")]
    """
    How the newsroom names it: a-z, 0-9 and _, starting with a letter.
    """
    kind: Literal["sqlite", "postgres"]
    path: Annotated[str | None, Field(min_length=1)] = None
    """
    sqlite: the database file, an absolute path. Opened read-only; never created.
    """
    host: Annotated[str | None, Field(min_length=1)] = None
    """
    postgres
    """
    port: Annotated[int | None, Field(ge=1, le=65535)] = None
    """
    postgres; 5432 if unset
    """
    database: Annotated[str | None, Field(min_length=1)] = None
    """
    postgres
    """
    user: Annotated[str | None, Field(min_length=1)] = None
    """
    postgres: a read-only user, asked for and checked (Test)
    """
    sslmode: Literal["disable", "allow", "prefer", "require", "verify-ca", "verify-full"] | None = (
        None
    )
    """
    postgres: libpq's sslmode; prefer if unset
    """
    secret: Literal["password", "url"] | None = None
    """
    postgres: what settings.env holds for it: a password beside these fields, or the whole connection URL instead of them.
    """
    recheck: bool | None = None
    """
    Each night, re-run the database answers recent published stories rest on, and suggest a correction or follow-up for a person where one changed (ADR 0072). Off unless set (owner's decision, 2026-12-03).
    """


class DatabaseConnection(BaseModel):
    """
    GET /api/connections: one of the newsroom's database connections. Its secret is never sent, only whether one is saved.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    settings: DatabaseConnectionSettings
    where: str
    """
    Plain words: the file, or user@host:port/database, or 'a connection URL'
    """
    secret_saved: bool
    """
    Postgres: a password or URL is there to use, saved or from the environment (never its value; stricter than showing its last four characters)
    """
    beats: list[str]
    """
    The beats attached to it (ADR 0069)
    """
    to_review: Annotated[int | None, Field(ge=0)] = None
    """
    Changes found in its structure that the owner hasn't reviewed (ADR 0072): until then, claims on what they touched go to a person
    """


class StructureChange(BaseModel):
    """
    A change found in a connection's structure (ADR 0072)
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    id: int
    """
    Send the newest one shown when marking changes reviewed
    """
    found: AwareDatetime
    changes: list[str]
    """
    In plain words: 'retyped column members.ward'
    """
    reviewed: AwareDatetime | None = None
    """
    When the owner reviewed it; null while it's open
    """


class ChangesReviewed(BaseModel):
    """
    POST /api/connections/{name}/reviewed: the owner has reviewed the open changes up to `through`, the newest id they were shown; one found since stays open (ADR 0072)
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    through: Annotated[int, Field(ge=1)]


class Need(BaseModel):
    """
    GET /api/desk/needs: something waiting for the owner that isn't a story, shown in Needs you (ADR 0072): a connection whose structure changed, unreviewed, or a correction or follow-up the nightly re-check suggests for a published story; or a follow-up lead memory found (ADR 0079). A lead's title and detail are our copy or scraped text: show as plain text.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    kind: Literal["schema_changed", "suggestion", "lead"]
    title: str
    detail: str
    href: str
    """
    A path on the desk where it's settled; empty for a lead with no story to open
    """
    at: AwareDatetime
    """
    Since when it has waited
    """
    connection: str | None = None
    suggestion: int | None = None
    """
    A suggestion's id, to settle it
    """
    lead: int | None = None
    """
    A lead's id, to settle it (ADR 0079)
    """
    lead_kind: Literal["change", "answer"] | None = None
    """
    change: new evidence says other than what we published; answer: it answers a question a story left open
    """
    evidence: str | None = None
    """
    The evidence a lead rests on
    """
    beat: str | None = None
    """
    A lead's beat
    """


class LeadSettled(BaseModel):
    """
    POST /api/leads/{id}/settle: done (used) or dismissed (ADR 0079); dismissing an answer reopens its question
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    how: Literal["done", "dismissed"]


class Suggestion(BaseModel):
    """
    What the nightly re-check suggests for a published story (ADR 0072): an answer it rests on changed since. Names the answer and its tables, never the owner's values.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    id: int
    kind: Literal["correction", "follow_up"]
    connection: str
    query: str
    """
    q_<16 hex>
    """
    found: AwareDatetime
    detail: str


class UnrecordedClaim(BaseModel):
    """
    A claim the facts ledger couldn't keep when its story went out (#263)
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    position: Annotated[int, Field(ge=0)]
    """
    The claim's place in the story's claims, from 0
    """
    at: AwareDatetime
    """
    When it last failed
    """
    error: str
    """
    What went wrong, as logged: show as plain text
    """


class FactsRecorded(BaseModel):
    """
    POST /api/stories/{id}/facts/record: the story's claims recorded again (#263); what's still unrecorded
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    unrecorded: list[UnrecordedClaim]


class FactRef(BaseModel):
    """
    Another fact on the same entity and attribute
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    story_id: str
    position: Annotated[int, Field(ge=0)]
    kind: Literal["fact", "attributed", "opinion"]
    """
    An attributed statement or opinion on the same key never closes a fact
    """
    text: str
    """
    Model output: show as plain text
    """
    value: str | None
    valid_at: AwareDatetime
    state: Literal["current", "superseded", "retracted"]


class FactRetraction(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    at: AwareDatetime
    by: str
    reason: str


class RetractRequest(BaseModel):
    """
    POST /api/stories/{id}/claims/{position}/retract: why (ADR 0074). The story's copy isn't changed
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    reason: Annotated[str, Field(max_length=500, min_length=1)]


class MemoryPassage(BaseModel):
    """
    GET /api/memory/search: one passage from memory with its labels (ADR 0075). title and snippet are stored text, model output or scraped: show as plain text
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    kind: Literal["story", "notes", "outline", "question", "evidence", "fact", "imported"]
    """
    imported: past coverage brought in from a feed or folder, never checked by the verifier (ADR 0078)
    """
    ref: str
    """
    The kept thing's own id: a story, an evidence item, a fact, an imported item
    """
    beat: str | None
    """
    Beat of origin
    """
    title: str
    snippet: str
    as_of: AwareDatetime | None
    """
    When it was said or true
    """
    stored_at: AwareDatetime
    source: str | None
    trust: str | None
    """
    The asking beat's own rating when it has one, else its beat of origin's
    """
    sourcing: int | None
    """
    Sources behind it when kept
    """
    claim_kind: str | None
    cited: bool
    story_id: str | None
    entities: list[str]
    found_by: list[Literal["keyword", "entities", "keyword+entity", "meaning"]]
    """
    Which searches found it; meaning only when an embedding model is set (ADR 0076)
    """
    informs_only: bool
    """
    Never counts as corroboration for the asking beat (ADR 0073)
    """
    history: bool
    """
    A fact a newer one replaced
    """


class CoverageImport(BaseModel):
    """
    POST /api/beats/{beat}/memory/import: past coverage from a feed (an http(s) URL or a local feed file) or a folder of Markdown, text and HTML files (ADR 0078)
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    source: Annotated[str, Field(max_length=2000, min_length=1)]


class CoverageImported(BaseModel):
    """
    What an import kept, and anything it skipped and why
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    imported: Annotated[int, Field(ge=0)]
    problems: list[str]


class SuggestionSettled(BaseModel):
    """
    POST /api/suggestions/{id}/settle: done (the person wrote the correction or follow-up) or dismissed
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    how: Literal["done", "dismissed"]


class RecheckSwitch(BaseModel):
    """
    POST /api/connections/{name}/recheck: the nightly re-check on or off (ADR 0072)
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    on: bool


class DatabaseCheck(BaseModel):
    """
    POST /api/connections/{name}/test, and after an add: whether the connection is safe to use, why not, and what it can see. Never the secret.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    ok: bool
    problems: list[str]
    """
    Why it isn't safe to use yet
    """
    tables: list[str]
    notes: list[str]
    """
    Worth knowing, never a reason to refuse
    """


class DatabaseConnectionAdd(BaseModel):
    """
    POST /api/connections: a connection to keep, with its Postgres password or URL. The secret is saved in settings.env and never sent back, not even in a refusal.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    settings: DatabaseConnectionSettings
    secret: Annotated[str | None, Field(max_length=2000)] = None


class DatabaseConnectionAdded(BaseModel):
    """
    POST /api/connections: the connection as kept, its test, and for Postgres the SQL that makes a read-only user.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    connection: DatabaseConnection
    check: DatabaseCheck
    role_sql: str | None = None
    """
    Postgres with a password: the SQL that makes a read-only user
    """


class ConnectionColumn(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    name: str
    type: str
    nullable: bool
    primary_key: bool
    generated: bool
    comment: str | None = None
    state: Literal["usable", "off", "excluded", "pending", "hidden"]
    """
    A column is off, never excluded
    """


class ConnectionForeignKey(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    columns: list[str]
    table: str
    """
    The table it points at, by its full name (schema.table on Postgres)
    """
    references: list[str]


class ConnectionTable(BaseModel):
    """
    A table or view of a connection, as last read: structure only, never a value, with what the owner's policy makes of it.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    name: str
    """
    Its full name as the catalog gives it: schema.table on Postgres. What the owner's choices and a beat's are made by
    """
    schema_: Annotated[str | None, Field(alias="schema")] = None
    kind: Literal["table", "view"]
    rows: int | None = None
    """
    The database's own estimate, if it has one
    """
    comment: str | None = None
    reads: list[str] | None = None
    """
    A view: the tables it reads; ["?"] if they can't be known
    """
    columns: list[ConnectionColumn]
    foreign_keys: list[ConnectionForeignKey]
    state: Literal["usable", "off", "excluded", "pending", "hidden"]
    """
    Under the owner's usage policy (ADR 0069): usable; off (a column switched off) or excluded (a table); waiting for review; or hidden (a view over something hidden, a table with every column off, or a column of a hidden table)
    """


class ConnectionSample(BaseModel):
    """
    Values from the owner's database: untrusted text, shown as text only, and passed to a model only as delimited data.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    table: str
    column: str
    values: list[str]
    more: bool
    """
    It has more distinct values than these
    """
    min: str | None = None
    max: str | None = None
    failed: str | None = None


class ConnectionSamples(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    taken: AwareDatetime
    columns: list[ConnectionSample]


class BeatConnectionAccess(BaseModel):
    """
    A beat's access to a connection (ADR 0069): what it chose (both null: everything usable) and what it can read now, never more than the policy.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    beat: str
    connection: str
    tables: list[str] | None = None
    schemas: list[str] | None = None
    usable: list[str]
    """
    The tables it can read now
    """
    notes: list[str] | None = None
    """
    What its choice leaves out, and why (after attaching)
    """


class ConnectionDetail(BaseModel):
    """
    GET /api/connections/{name}/detail, and the answer to every change on it: its structure as last read, the owner's usage policy over it, its latest samples of what's usable, and the beats that use it.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    connection: DatabaseConnection
    read: AwareDatetime | None = None
    """
    When its structure was last read; null before the first read
    """
    sampling: bool
    tables: list[ConnectionTable]
    broken_joins: list[str]
    notes: list[str]
    samples: ConnectionSamples | None = None
    beats: list[BeatConnectionAccess]
    changes: list[str] | None = None
    """
    After a check: what changed since the last one, in plain words; left out on a first read, with nothing to compare
    """
    history: list[StructureChange] | None = None
    """
    Every change found in its structure, newest first, open ones unreviewed (ADR 0072)
    """


class ConnectionSampling(BaseModel):
    """
    POST /api/connections/{name}/sampling
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    on: bool


class ConnectionTableChoice(BaseModel):
    """
    POST /api/connections/{name}/table: include or exclude a table
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    table: Annotated[str, Field(min_length=1)]
    included: bool


class ConnectionColumnChoice(BaseModel):
    """
    POST /api/connections/{name}/column: switch a column's sampling on or off
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    column: Annotated[str, Field(min_length=1)]
    """
    The table's full name and the column: table.column, or schema.table.column on Postgres
    """
    on: bool


class ConnectionAttach(BaseModel):
    """
    POST /api/connections/{name}/attach: let a beat use it, all of what's usable or only these
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    beat: Annotated[str, Field(min_length=1)]
    tables: list[str] | None = None
    schemas: list[str] | None = None


class ConnectionDetach(BaseModel):
    """
    POST /api/connections/{name}/detach
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    beat: Annotated[str, Field(min_length=1)]


class DatabaseConnectionRemoved(BaseModel):
    """
    POST /api/connections/{name}/remove: the connection and its secret are gone.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    removed: Literal[True]


class SuggestedMeaning(BaseModel):
    """
    A redraft of a confirmed meaning, kept beside it for the owner to accept or dismiss: a confirmed meaning is never overwritten
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    meaning: str | None = None
    unit: str | None = None
    null_means: str | None = None
    description: str | None = None
    kind: Literal["records", "log", "state", "model_output"] | None = None


class ColumnMeaning(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    name: Annotated[str, Field(min_length=1)]
    meaning: Annotated[str | None, Field(max_length=500)] = None
    """
    Plain words: 'date of birth', 'date of the fighter's most recent bout'
    """
    unit: Annotated[str | None, Field(max_length=80)] = None
    """
    kg, USD, minutes, or a code list's name
    """
    null_means: Annotated[str | None, Field(max_length=200)] = None
    """
    What an empty value means: 'still active', 'not recorded'
    """
    state: Literal["inferred", "confirmed"]
    """
    inferred: drafted, or dropped back after a schema change (shown dotted); confirmed: the owner's. Only confirmed meanings back a published verdict.
    """
    flag: Annotated[str | None, Field(max_length=300)] = None
    """
    Why it's ambiguous, shown first for review: 'two date columns, not sure which is which'
    """
    suggested: SuggestedMeaning | None = None


class TableMeaning(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    name: Annotated[str, Field(min_length=1)]
    """
    Its full name, as the catalog gives it: schema.table on Postgres
    """
    description: Annotated[str | None, Field(max_length=500)] = None
    kind: Literal["records", "log", "state", "model_output"] | None = None
    state: Literal["inferred", "confirmed"]
    """
    The description's and kind's
    """
    flag: Annotated[str | None, Field(max_length=300)] = None
    suggested: SuggestedMeaning | None = None
    columns: list[ColumnMeaning]


class ExampleClaim(BaseModel):
    """
    An example claim and the one plain SELECT that checks it, approved by the owner
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    claim: Annotated[str, Field(max_length=500, min_length=1)]
    sql: Annotated[str, Field(max_length=4000, min_length=1)]
    tables: list[str]
    """
    The tables it reads, as the checker named them: a beat is given it only when it can see all of them
    """
    reads: list[str]
    """
    Every column it reads, table.column
    """
    flag: Annotated[str | None, Field(max_length=300)] = None
    """
    Why it no longer holds (a column it reads was removed, say): a flagged example is never given to write-sql
    """


class ExampleChange(BaseModel):
    """
    POST /api/connections/{name}/examples: add an example claim with the SQL that checks it (kept only once the SQL checker passes it), or remove one by its number as listed (counted from 1), from the version read (ADR 0071).
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    action: Literal["add", "remove"]
    version: Annotated[int, Field(ge=0)]
    claim: Annotated[str | None, Field(max_length=500)] = None
    sql: Annotated[str | None, Field(max_length=4000)] = None
    number: Annotated[int | None, Field(ge=1)] = None


class MeaningChange(BaseModel):
    """
    POST /api/connections/{name}/meaning: one change to one table's or column's meaning, made from the version read. edit: the owner's words, confirmed (a drafted entry's every drafted field restated); confirm: agree with what's there; accept or dismiss: a suggested change to a confirmed meaning.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    target: Annotated[str, Field(min_length=1)]
    """
    table or table.column (schema.table.column on Postgres)
    """
    version: Annotated[int, Field(ge=0)]
    action: Literal["edit", "confirm", "accept", "dismiss"]
    meaning: Annotated[str | None, Field(max_length=500)] = None
    unit: Annotated[str | None, Field(max_length=80)] = None
    null_means: Annotated[str | None, Field(max_length=200)] = None
    description: Annotated[str | None, Field(max_length=500)] = None
    kind: Literal["records", "log", "state", "model_output"] | None = None


class DataAnswer(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    id: str
    """
    q_<16 hex>
    """
    connection: str
    sql: str
    first_ran: str
    last_ran: str
    runs: int
    """
    Logged runs: one more each time its rows changed
    """
    columns: list[str]
    """
    Each labelled by the table and column it comes from
    """
    rows: list[list[str]]
    """
    The newest rows logged, at most 20: the owner's data, show as plain text
    """
    more: int
    """
    Rows not shown
    """
    truncated: bool
    """
    The runner cut the answer at its row limit
    """
    scope: str
    """
    Which rows the answer covers; empty for all
    """
    as_checked: bool
    """
    These are the rows the story was last checked against; false: the newest logged
    """
    changed_since: bool
    """
    A later run logged different rows
    """
    meanings: list[DataMeaning]
    """
    Each column the answer read, with its meaning as the connection's dictionary holds it now
    """


class NotedSource(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    id: str
    takeaways: list[Takeaway]


class Outline(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    lede: str
    points: list[OutlinePoint]


class WriteRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    outline: Outline | None = None
    """
    A person's edit of the stored outline; the stored one when absent
    """


class Probe(BaseModel):
    """
    A beat probe session (ADR 0035, ADR 0036): asking questions, reacting to example stories, then the playback, then confirmed into a beat.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    id: str
    name: str
    description: str
    status: Literal["asking", "reacting", "playback", "confirmed"]
    asked: Annotated[int, Field(ge=0)]
    """
    Questions answered so far
    """
    max_questions: Annotated[int, Field(ge=0)]
    question: ProbeQuestion | None
    """
    The question waiting for an answer; null outside asking
    """
    answered: list[ProbeAnswered]
    """
    The questions answered so far, oldest first, with the owner's answers
    """
    examples: list[ProbeExample]
    """
    The example stories to react to; empty outside reacting
    """
    slots: list[ProbeSlot]
    settings: list[ProbeSetting]
    """
    The step-1 settings no slot holds (ADR 0052), in plain words
    """
    publishes_alone: bool
    """
    The owner chose to let clean, checked stories publish without them (approval auto_after_checks); false: every story waits (ADR 0053)
    """
    beat: str | None
    """
    The beat's slug, once confirmed
    """
    problems: list[str]
    """
    Why the last step fell short: a confirm that didn't save the beat, or no example stories to show
    """


class ClaimFactState(BaseModel):
    """
    A claim of a story as the facts ledger holds it (ADR 0074)
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    position: Annotated[int, Field(ge=0)]
    """
    The claim's place in the story's claims, from 0
    """
    kind: Literal["fact", "attributed", "opinion"]
    entity: str | None
    attribute: str | None
    value: str | None
    """
    Model output in the claim's own words: show as plain text
    """
    valid_at: AwareDatetime
    """
    When it was true from
    """
    state: Literal["current", "superseded", "retracted"]
    superseded_by: FactRef | None
    """
    The newer fact that replaced it
    """
    retracted: FactRetraction | None
    history: list[FactRef]
    """
    The other facts on its entity and attribute, oldest first
    """


class Dictionary(BaseModel):
    """
    A connection's data dictionary (ADR 0070): a copy of dictionary.schema.json, so the web app's types come from this contract; a test fails if the two drift.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    connection: Annotated[str, Field(pattern="^[a-z][a-z0-9_]{0,39}$")]
    version: Annotated[int, Field(ge=0)]
    """
    Bumped on every save; a save from an older one is refused
    """
    tables: list[TableMeaning]
    examples: Annotated[list[ExampleClaim] | None, Field(max_length=200)] = None
    """
    The owner's example claims with the SQL that checks each (ADR 0071, Vanna's third kind of context): each checked by the SQL checker before it's kept, and given to write-sql for a claim that shares its words
    """


class DictionaryPage(BaseModel):
    """
    GET /api/connections/{name}/dictionary, and the answer to every change of a meaning: the dictionary, and what waits for the owner's review, flagged first.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    dictionary: Dictionary
    review: list[str]
    """
    table or table.column, flagged first, then suggestions, then inferred
    """
    notes: list[str] | None = None
    """
    After a draft: what the model left out, described without being shown, or quoted from the data
    """


class DataStep(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    kind: Literal["checked", "researched", "verified"]
    """
    verified: the verifier's claim judge reading an answer the claim cites, as the story was last verified
    """
    text: str
    """
    The claim checked, or the need asked: model output, show as plain text only
    """
    label: Literal[
        "supported", "contradicted", "not_enough_info", "not_checked", "found", "open", "unasked"
    ]
    at: str
    sql: str | None
    """
    What ran, or was last tried
    """
    tries: list[str]
    """
    Each failed try's error
    """
    why: str
    """
    Why a claim wasn't checked
    """
    answer: DataAnswer | None
    span: str
    """
    The claim judge's reasoning: the exact span its verdict quotes from the answer; empty when it rests on nothing. The owner's data: show as plain text
    """
    rests_on: list[RestsOnItem]
    """
    The answer's rows (counted from 1) the span covers, given only when the rows shown are the ones the verdict read
    """
    read_rows: bool
    """
    The answer's rows shown are the ones this step read (a step recorded before the rows it read were kept shows the story's)
    """


class ResearchNotes(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    sources: list[NotedSource]
    summary: str
    """
    Model output about scraped text: show as plain text only
    """
    dropped_quotes: list[str]
    """
    Quotes the model gave that its source doesn't hold: unchecked, never shown as quotes
    """
    corroborated: list[str]
    """
    Evidence ids corroboration added
    """
    corroboration_tried: bool | None
    """
    Whether corroboration looked for another outlet; null for notes kept before this was recorded
    """
    questions: list[NotedQuestion]
    """
    The perspective step's questions at research depth Deep, and whether the sources answer each (ADRs 0060, 0061); empty otherwise
    """


class Research(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    notes: ResearchNotes | None
    outline: Outline | None
    labels: dict[str, str]
    """
    How to name each source id the notes and outline cite: an outlet for evidence, the table and key for a record
    """


class StoryDetail(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    suggestions: list[Suggestion] | None = None
    """
    What the nightly re-check suggests for it, waiting for a person (ADR 0072)
    """
    facts: list[ClaimFactState] | None = None
    """
    Each claim kept in the facts ledger once the story went out (ADR 0074), by its position: current, superseded or retracted, with the other facts on its key. A claim never recorded is left out
    """
    unrecorded: list[UnrecordedClaim] | None = None
    """
    Claims of a story that went out that the facts ledger couldn't keep (#263): no fact, so they can't close an older one or be retracted until recorded again
    """
    data: list[DataStep]
    """
    Showing the work (ADR 0071): each claim checked against the beat's databases, each outline need asked of them, and the verifier's own reading of each answer a claim cites, in order, with what ran, the rows logged for its answer and what each verdict rests on
    """
    research: Research | None
    """
    What the story's research found and the outline it was written from (ADRs 0041, 0042); null for a story written before they were kept
    """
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
