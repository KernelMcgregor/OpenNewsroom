"""A confirmed beat profile written out as beat pack files (docs/beat-probe.md, Generating the
pack). Fixed templates fill in the profile's own values, never free generation, so the output
always validates; settings the probe never asks about start at their safe defaults."""

from dataclasses import dataclass, field
from typing import Any

from jsonschema import Draft202012Validator

from newsroom_core.cron import Cron, CronError
from newsroom_core.probe.profile import REQUIRED_SLOTS, slot
from newsroom_memory.entities import collisions
from newsroom_schema import load_schema
from newsroom_schema.beat_profile import BeatProfile
from newsroom_schema.entities import Entity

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
DISCLOSURE = "Researched and drafted with AI agents; facts verified against the beat's sources."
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
    templates: dict[str, str] = field(default_factory=dict)  # story_types/<type>.md
    # X handles the probe proposed and nobody has seen yet. entities.yaml has no field for this,
    # so they are listed here until the first sweep confirms them.
    unverified_handles: tuple[str, ...] = ()
    fact_source_suggestion: str | None = None  # suggested only; never connected


def pack_from_profile(profile: BeatProfile) -> PackContent:
    """The pack a profile describes. Raises ProfileError if a required slot is empty or the
    result would not pass the pack checks."""
    missing = [
        name
        for name in REQUIRED_SLOTS
        if slot(profile, name).state == "empty" or getattr(profile, name).value is None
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
    beat: dict[str, Any] = {
        "beat": name_pitch.slug,
        "schedule": cadence.schedule,
        "fast_lane": cadence.fast_lane,
        "max_stories_per_day": cadence.max_stories_per_day,
        "thread_kinds": [k for k in THREAD_KINDS if k in kinds],
        "single_source_briefs": thin.single_source_briefs if thin else False,
        "approval": APPROVAL,
        "sources": "sources.yaml",
        "entities": "entities.yaml",
        "style": "style.md",
        "budget": dict(DEFAULT_BUDGET),
        "publish": list(PUBLISH),
    }

    # Trust feeds corroboration, so high trust needs the user's own say-so: a confirmed slot with
    # an explicit answer behind it. Anything else (inference, reactions) tops out at medium.
    said_so = profile.sources.state == "confirmed" and any(
        e.kind == "answer" for e in profile.sources.evidence or []
    )

    def trust(level: str) -> str:
        return "medium" if level == "high" and not said_so else level

    sources_out: dict[str, Any] = {}
    if sources.x_watchlist:
        sources_out["x_watchlist"] = [
            {"handle": w.handle, "trust": trust(w.trust)} for w in sources.x_watchlist
        ]
    if sources.rss:
        sources_out["rss"] = [{"url": r.url, "trust": trust(r.trust)} for r in sources.rss]
    if sources.search_seeds:
        sources_out["search_seeds"] = [_line(s) for s in sources.search_seeds]

    entities_out: list[dict[str, Any]] = []
    unverified: list[str] = []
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
    line = profile.editorial_line.value if profile.editorial_line.state != "empty" else None
    style = _sections(
        f"# House style: {_line(name_pitch.display_name)}",
        ("## Audience", _bullets([audience_voice.audience])),
        ("## Voice", _bullets(audience_voice.voice)),
        ("## Editorial line", _bullets([line or NEUTRAL_LINE])),
        ("## Disclosure line", [DISCLOSURE]),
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
        unverified_handles=tuple(unverified),
        fact_source_suggestion=_line(fact.suggestion) if fact else None,
    )
    problems = validate_pack_content(content)
    if problems:
        raise ProfileError(problems)
    return content


def validate_pack_content(content: PackContent) -> list[str]:
    """The checks load_beat makes on beat.yaml, sources.yaml and entities.yaml: their schemas,
    the schedule, and entity ids and names that must not clash. Every problem, one line each."""
    problems: list[str] = []
    for name, schema, data in (
        ("beat.yaml", "beat", content.beat),
        ("sources.yaml", "sources", content.sources),
        ("entities.yaml", "entities", content.entities),
    ):
        for e in sorted(
            Draft202012Validator(load_schema(schema)).iter_errors(data),
            key=lambda e: list(map(str, e.absolute_path)),
        ):
            path = ".".join(map(str, e.absolute_path)) or "<root>"
            problems.append(f"{name}: {path}: {e.message}")
    if problems:
        return problems
    try:
        Cron.parse(content.beat["schedule"])
    except CronError as exc:
        problems.append(f"beat.yaml: schedule: {exc}")
    entities = [Entity.model_validate(e) for e in content.entities]
    seen: set[str] = set()
    for entity in entities:
        if entity.id in seen:
            problems.append(f"entities.yaml: duplicate id {entity.id}")
        seen.add(entity.id)
    problems.extend(f"entities.yaml: {p}" for p in collisions(entities))
    if not content.style.strip():
        problems.append("style.md: is empty")
    if not content.news.strip():
        problems.append("news.md: is empty")
    return problems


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
