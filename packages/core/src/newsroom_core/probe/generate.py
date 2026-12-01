"""A confirmed beat profile written out as beat pack files (docs/beat-probe.md, Generating the
pack). Fixed templates fill in the profile's own values, never free generation, so the output
always validates; settings the probe never asks about start at their safe defaults."""

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from newsroom_agents.style import style_section
from newsroom_agents.voices import load_voice
from newsroom_core.beatpack import BeatPack, BeatPackError, PackSource, build_pack
from newsroom_core.beats import BeatLibrary
from newsroom_core.probe.profile import REQUIRED_SLOTS, has_value, slot
from newsroom_schema.beat_profile import BeatProfile, Settings

# Never inferred (docs/beat-probe.md): every story waits for a person until the owner says so.
APPROVAL = "queue"
# The example pack's budgets (beats/examples/city-hall/beat.yaml); the owner changes them on the
# review screen.
DEFAULT_BUDGET: dict[str, int | float] = {
    "x_reads_per_day": 1500,
    "llm_usd_per_day": 5,
    "searches_per_day": 20,
}
PUBLISH = ["site_markdown"]
# Entity kinds that anchor story threads, when the beat has any of them.
THREAD_KINDS = ("event",)
NEUTRAL_LINE = "Neutral: report what happened and who said it, and take no side."


class ProfileError(ValueError):
    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("\n".join(problems))


@dataclass(frozen=True)
class PackContent:
    """The pack files' contents, ready to write: beat.yaml, sources.yaml and entities.yaml as
    data, news.md and style.md as text."""

    beat: dict[str, Any]
    sources: dict[str, Any]
    entities: list[dict[str, Any]]
    style: str
    news: str
    description: str
    display_name: str
    # story_types/<type>.md: none yet; the writer uses its built-in structure for each type.
    templates: dict[str, str] = field(default_factory=dict)
    # Handles and feeds the probe proposed that nobody has seen yet. The pack files have no field
    # for this, so they're kept in the beat's profile until the first sweep confirms them.
    unverified: tuple[str, ...] = ()
    fact_source_suggestion: str | None = None  # suggested only; never connected
    voice: dict[str, Any] | None = None  # a custom voice's fingerprint: voice.json (ADR 0057)

    def source(self) -> PackSource:
        """The beat's configuration, as a beat row stores it (ADR 0034)."""
        return PackSource(self.beat, self.sources, self.entities, self.style, self.news,
                          dict(self.templates), self.voice)  # fmt: skip


def pack_from_profile(profile: BeatProfile) -> PackContent:
    """The pack a profile describes. Raises ProfileError if a required slot is empty or the
    result would not pass the pack checks."""
    missing = [
        name
        for name in REQUIRED_SLOTS
        if slot(profile, name).state == "empty" or not has_value(profile, name)
    ]
    if missing:
        raise ProfileError([f"{name}: required slot is empty" for name in missing])
    name_pitch = profile.name_pitch.value
    scope_in, scope_out = profile.scope_in.value, profile.scope_out.value
    entities, news_judgment = profile.entities.value, profile.news_judgment.value
    story_types, sources = profile.story_types.value, profile.sources.value
    audience_voice, cadence = profile.audience_voice.value, profile.volume_cadence.value
    assert name_pitch and scope_in is not None and scope_out is not None and entities is not None
    assert news_judgment and story_types is not None and sources and audience_voice and cadence

    problems = [
        f"entities: {e.id}: kind {e.kind!r} does not match the id"
        for e in entities
        if e.id.split("/", 1)[0] != e.kind
    ]
    if problems:
        raise ProfileError(problems)

    kinds = {e.kind for e in entities}
    thin = profile.thin_sourcing.value
    # The owner's step-1 choices (ADR 0052). Approval, publishing, auto-write and humanize are
    # never inferred: without a setting they keep their safe defaults.
    chosen = profile.settings or Settings()
    beat: dict[str, Any] = {
        "beat": name_pitch.slug,
        "name": _line(name_pitch.display_name),
        "description": _line(name_pitch.pitch)[:500],
        "schedule": cadence.schedule,
        "fast_lane": cadence.fast_lane,
        "max_stories_per_day": cadence.max_stories_per_day,
        "thread_kinds": [k for k in THREAD_KINDS if k in kinds],
        "single_source_briefs": thin.single_source_briefs if thin else False,
        "approval": chosen.approval or APPROVAL,
        "sources": "sources.yaml",
        "entities": "entities.yaml",
        "style": "style.md",
        "budget": dict(DEFAULT_BUDGET),
        "publish": list(chosen.publish or PUBLISH),
    }
    writing = {k: v for k, v in (("auto_write", chosen.auto_write),
                                 ("humanize", chosen.humanize)) if v is not None}  # fmt: skip
    if writing:
        beat["writing"] = writing
    research = {k: v for k, v in (("depth", chosen.research_depth),
                                  ("perspectives", chosen.research_perspectives))
                if v is not None}  # fmt: skip
    if research:  # ADR 0063
        beat["research"] = research
    if chosen.breaking_approval is not None:  # ADR 0064
        beat["breaking"] = {"approval": chosen.breaking_approval}
    # The owner's cadence beyond the schedule (ADR 0065, ADR 0066); never inferred.
    if chosen.timezone is not None:
        beat["timezone"] = chosen.timezone
    if chosen.quiet_hours is not None:
        beat["quiet_hours"] = chosen.quiet_hours.model_dump()
    if chosen.fast_lane_minutes is not None and cadence.fast_lane:  # only for a lane that runs
        beat["fast_lane_minutes"] = chosen.fast_lane_minutes

    # Trust feeds corroboration, so high trust needs the user's own say-so about that source: it
    # names one of the user's answers in this slot. The caller builds answer evidence from the
    # recorded transcript, never from model output, so a model can't vouch for a source.
    # Anything else (inference, reactions, another source's answer) tops out at medium.
    answers = {e.ref for e in profile.sources.evidence or [] if e.kind == "answer"}

    def trust(level: str, confirmed_by: str | None) -> str:
        return "medium" if level == "high" and confirmed_by not in answers else level

    sources_out: dict[str, Any] = {}
    unverified: list[str] = []
    if sources.x_watchlist:
        sources_out["x_watchlist"] = [
            {"handle": w.handle, "trust": trust(w.trust, w.confirmed_by)}
            for w in sources.x_watchlist
        ]
        unverified += [w.handle for w in sources.x_watchlist if w.unverified]
    if sources.rss:
        sources_out["rss"] = [
            {"url": r.url, "trust": trust(r.trust, r.confirmed_by)} for r in sources.rss
        ]
        unverified += [r.url for r in sources.rss if r.unverified]
    if sources.search_seeds:
        sources_out["search_seeds"] = [_line(s) for s in sources.search_seeds]

    entities_out: list[dict[str, Any]] = []
    for e in entities:
        entity: dict[str, Any] = {"id": e.id, "name": e.name}
        if e.aliases:
            entity["aliases"] = list(dict.fromkeys(e.aliases))
        if e.x_handles:
            entity["x_handles"] = list(dict.fromkeys(e.x_handles))
            if e.unverified:
                unverified.extend(h for h in entity["x_handles"] if h not in unverified)
        entities_out.append(entity)

    news = _sections(
        "# What counts as news on this beat",
        ("## Scope", _bullets(scope_in)),
        ("## Out of scope", _bullets(scope_out)),
        (
            "## What counts as news",
            [
                *_bullets(news_judgment.rules),
                *(
                    ["Counts as news:", *_bullets(news_judgment.counted)]
                    if news_judgment.counted
                    else []
                ),
                *(
                    ["Does not count:", *_bullets(news_judgment.not_counted)]
                    if news_judgment.not_counted
                    else []
                ),
            ],
        ),
        ("## Story types", _story_types([(t.type, t.weight) for t in story_types])),
    )
    stated = profile.editorial_line.value if profile.editorial_line.state != "empty" else None
    line = _line(stated or "") or NEUTRAL_LINE  # a blank line is no line: neutral
    custom = profile.custom_voice
    if custom is not None or chosen.voice:
        # A preset is the whole voice (ADR 0051): its sections, the beat's audience and line. A
        # custom voice drafted from the owner's samples is one too (ADR 0057), with no banned
        # phrasings of its own.
        preset = custom.style if custom is not None else load_voice(chosen.voice or "").style
        style = _sections(
            f"# House style: {_line(name_pitch.display_name)}",
            ("## Audience", _bullets([audience_voice.audience])),
            *((f"## {name}", style_section(preset, name).splitlines())
              for name in ("Voice", "Rules", "Banned phrasings", "Example articles")),
            ("## Editorial line", _bullets([line])),
        )  # fmt: skip
    else:
        style = _sections(
            f"# House style: {_line(name_pitch.display_name)}",
            ("## Audience", _bullets([audience_voice.audience])),
            ("## Voice", _bullets(audience_voice.voice)),
            ("## Editorial line", _bullets([line])),
        )
    fact = profile.fact_source.value if profile.fact_source.state != "empty" else None
    content = PackContent(
        beat=beat,
        sources=sources_out,
        entities=entities_out,
        style=style,
        news=news,
        description=_line(name_pitch.pitch),
        display_name=_line(name_pitch.display_name),
        unverified=tuple(dict.fromkeys(unverified)),
        fact_source_suggestion=_line(fact.suggestion) if fact else None,
        voice=dict(custom.fingerprint) if custom is not None else None,
    )
    try:
        # The checks every beat gets (ADR 0034). The probe never sets data files, so any root does.
        build_pack(Path("/"), content.source())
    except BeatPackError as exc:
        raise ProfileError(exc.problems) from exc
    return content


def save_profile(library: BeatLibrary, profile: BeatProfile, now: datetime) -> BeatPack:
    """Store the beat a confirmed profile describes, with the profile itself, as the beat's row.
    The handles and feeds nobody has seen yet are kept in the stored profile."""
    content = pack_from_profile(profile)
    stored = profile.model_dump(mode="json", exclude_none=True)
    stored["unverified"] = list(content.unverified)
    if content.fact_source_suggestion:
        stored["fact_source_suggestion"] = content.fact_source_suggestion
    return library.save(content.source(), now, profile=stored)


def _line(text: str) -> str:
    """One line, so a value can never start a heading or section of its own."""
    return " ".join(text.split())


def _bullets(items: list[str] | None) -> list[str]:
    return [f"- {_line(item)}" for item in items or [] if _line(item)]


def _story_types(weights: list[tuple[str, float]]) -> list[str]:
    """Each wanted type's share of stories, biggest first."""
    total = sum(w for _, w in weights if w > 0)
    if total <= 0:
        return []
    wanted = sorted((t for t in weights if t[1] > 0), key=lambda t: -t[1])
    return [f"- {name}: {round(100 * w / total)}% of stories" for name, w in wanted]


def _sections(title: str, *sections: tuple[str, list[str]]) -> str:
    """A markdown file from a title and its non-empty sections."""
    parts = [title]
    parts.extend("\n".join([heading, *lines]) for heading, lines in sections if lines)
    return "\n\n".join(parts) + "\n"
