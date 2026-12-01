# Generated from schemas/ by scripts/generate.py. Do not edit.
# ruff: noqa

from __future__ import annotations

from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class QuietHours(BaseModel):
    """
    A daily window with no sweeps, in the beat's time zone (ADR 0065); a sweep due inside it waits for its end. It may cross midnight.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    start: Annotated[str, Field(pattern="^([01][0-9]|2[0-3]):[0-5][0-9]$")]
    end: Annotated[str, Field(pattern="^([01][0-9]|2[0-3]):[0-5][0-9]$")]


class TargetWords(BaseModel):
    """
    Target length per story type, in words (the writer aims for it when the material supports it, and never pads). Unset types use the defaults: breaking 120, follow_up 200, preview 250, recap 300, stat_feature 300, brief 60 (also the length of any single-source story).
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    breaking: Annotated[int | None, Field(ge=40, le=2000)] = None
    follow_up: Annotated[int | None, Field(ge=40, le=2000)] = None
    preview: Annotated[int | None, Field(ge=40, le=2000)] = None
    recap: Annotated[int | None, Field(ge=40, le=2000)] = None
    stat_feature: Annotated[int | None, Field(ge=40, le=2000)] = None
    brief: Annotated[int | None, Field(ge=20, le=400)] = None


class Writing(BaseModel):
    """
    How stories are written (docs/beat-settings.md). Optional; each setting has a safe default.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    auto_write: bool | None = True
    """
    On (the default): a story is researched, outlined and written in one go. Off: it stops after the research notes and outline, as ready_to_write, until a person says Write article (ADR 0044). Never inferred by the beat probe.
    """
    humanize: bool | None = True
    """
    On (the default): a draft the tells detector flags gets a line edit that takes the AI tells out, in the beat's voice, before the verifier checks it; quotes and claims are held to the draft in code (ADR 0049). Off: drafts go to the verifier as written. Never inferred by the beat probe.
    """


class Research(BaseModel):
    """
    How much research a story gets before it's written (docs/beat-settings.md, research depth; ADR 0060). Optional; each setting has a safe default.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    depth: Literal["quick", "standard", "deep"] | None = "standard"
    """
    quick: corroboration reads stored articles only, with no web search of its own (the scout's search seeds still run). standard (the default): corroboration with up to one search on the angle (ADR 0030). deep: also the perspective step, ported from STORM, and up to one search per perspective's question, inside searches_per_day, only when corroboration would search.
    """
    perspectives: Literal["full_picture", "lean_to_line", "mostly_our_side"] | None = "full_picture"
    """
    Which sides the perspective step looks from: full_picture (the default), lean_to_line or mostly_our_side. Whatever it says, someone the news makes a claim against gets a question for their response.
    """


class Breaking(BaseModel):
    """
    Breaking news (docs/beat-settings.md; ADR 0064). Optional.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    approval: Literal["queue", "follow_beat"] | None = "queue"
    """
    queue (the default): a breaking story always waits for a person, even when the beat's approval lets clean stories publish on their own, because breaking stories are the likeliest to rest on one early report. follow_beat: a breaking story follows the beat's approval like any other. Never inferred by the beat probe.
    """


class Budget(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    x_reads_per_day: Annotated[int, Field(ge=0)]
    llm_usd_per_day: Annotated[float, Field(ge=0.0)]
    searches_per_day: Annotated[int | None, Field(ge=0)] = None
    """
    Web searches a day (full sweeps run each search seed). Unset or 0: no web search.
    """


class DataConnector(BaseModel):
    """
    A built-in, read-only fact source. csv: each <table>.csv in dir is a table with an id column; an entity's row is its data_key in the table for its kind.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    kind: Literal["csv"]
    dir: Annotated[str, Field(pattern="^[A-Za-z0-9_.][A-Za-z0-9_./-]*$")]
    """
    A path relative to the pack folder. The loader refuses paths that leave the pack.
    """
    tables: (
        dict[
            Annotated[str, StringConstraints(pattern=r"^[a-z]+$")],
            Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]+$")],
        ]
        | None
    ) = None
    """
    Table for each entity kind, e.g. {event: votes}. A kind not listed uses the table named after it.
    """
    events: Annotated[str | None, Field(pattern="^[a-z0-9_]+$")] = None
    """
    Table of dated events (id, date, ...) for recent_events.
    """


class Beat(BaseModel):
    """
    A beat pack's beat.yaml: schedule, caps, budgets, publish targets and approval mode.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    beat: Annotated[str, Field(pattern="^[a-z0-9][a-z0-9-]*$")]
    """
    Beat name (its slug); a pack folder must have this name.
    """
    name: Annotated[str | None, Field(max_length=80, min_length=1)] = None
    """
    How the desk shows the beat (e.g. "UFC"); defaults to the beat name in title case.
    """
    description: Annotated[str | None, Field(max_length=500)] = None
    """
    One line on what the beat covers, in the owner's words.
    """
    schedule: Annotated[str, Field(pattern="^\\S+( \\S+){4}$")]
    """
    Cron expression for full sweeps (five fields).
    """
    fast_lane: bool | None = None
    """
    Poll the watchlist between full sweeps, every fast_lane_minutes.
    """
    fast_lane_minutes: Literal[5, 15, 30] | None = 15
    """
    How often the fast lane polls, in minutes (ADR 0065): 5, 15 (the default) or 30. Shorter costs more X reads.
    """
    timezone: Annotated[str | None, Field(max_length=64, min_length=1)] = "UTC"
    """
    The time zone the schedule and quiet hours are read in, an IANA name such as Europe/London (ADR 0065). UTC by default.
    """
    quiet_hours: QuietHours | None = None
    """
    A daily window with no sweeps, in the beat's time zone (ADR 0065); a sweep due inside it waits for its end. It may cross midnight.
    """
    thread_kinds: list[Annotated[str, StringConstraints(pattern=r"^[a-z]+$")]] | None = None
    """
    Entity kinds that anchor story threads (default [event]). A candidate naming one joins that entity's thread; once the thread has a story, new stories on it are follow-ups. [] turns threads off.
    """
    target_words: TargetWords | None = None
    """
    Target length per story type, in words (the writer aims for it when the material supports it, and never pads). Unset types use the defaults: breaking 120, follow_up 200, preview 250, recap 300, stat_feature 300, brief 60 (also the length of any single-source story).
    """
    single_source_briefs: bool | None = False
    """
    One medium-trust outlet, with no second source and no data on the subject, makes a short story (breaking news becomes a brief) instead of being skipped as a lead (ADR 0026). Off by default. Such a brief is thin: it always waits for a person, whatever the approval setting. Low-trust posts and web search results are still never enough.
    """
    writing: Writing | None = None
    """
    How stories are written (docs/beat-settings.md). Optional; each setting has a safe default.
    """
    research: Research | None = None
    """
    How much research a story gets before it's written (docs/beat-settings.md, research depth; ADR 0060). Optional; each setting has a safe default.
    """
    breaking: Breaking | None = None
    """
    Breaking news (docs/beat-settings.md; ADR 0064). Optional.
    """
    max_stories_per_day: Annotated[int, Field(ge=1)]
    approval: Literal["queue", "auto", "auto_after_checks"]
    """
    The publish gate (ADR 0022). queue (off): every story waits for a person. auto and auto_after_checks (on, the same): a story that passes every verifier v2 check with no doubt publishes on its own; anything flagged waits for a person.
    """
    sources: Annotated[str, Field(pattern="^[A-Za-z0-9_.][A-Za-z0-9_./-]*$")]
    """
    A path relative to the pack folder. The loader refuses paths that leave the pack.
    """
    entities: Annotated[str, Field(pattern="^[A-Za-z0-9_.][A-Za-z0-9_./-]*$")]
    """
    A path relative to the pack folder. The loader refuses paths that leave the pack.
    """
    style: Annotated[str, Field(pattern="^[A-Za-z0-9_.][A-Za-z0-9_./-]*$")]
    """
    A path relative to the pack folder. The loader refuses paths that leave the pack.
    """
    data_connector: DataConnector | None = None
    budget: Budget
    publish: Annotated[
        list[Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$")]], Field(min_length=1)
    ]
    """
    Publisher plug-in names.
    """
