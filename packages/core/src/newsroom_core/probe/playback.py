"""The playback, "Here's what I understood" (docs/beat-probe.md): the profile as plain sentences,
slot by slot, written by code from the values, never by a model, so the owner confirms exactly
what will be saved. The sentences hold the owner's and the model's words: show them as plain
text only."""

import re
from dataclasses import dataclass
from typing import Literal

from newsroom_agents.probe import LABELS
from newsroom_agents.style import voice_fields
from newsroom_agents.voices import load_voice
from newsroom_core.probe.profile import FUNNEL, OPTIONAL_SLOTS, SlotName, State, slot
from newsroom_schema.beat_profile import BeatProfile, Settings

MAX_NAMES = 8  # entities named in a sentence before "and N more"
TYPE_NAMES = {
    "breaking": "breaking news",
    "follow_up": "follow-ups",
    "preview": "previews",
    "recap": "recaps",
    "stat_feature": "stat features",
    "brief": "briefs",
}


@dataclass(frozen=True)
class SlotLine:
    slot: SlotName
    label: str
    required: bool
    state: State
    confidence: float
    sentences: tuple[str, ...]


def describe(profile: BeatProfile) -> list[SlotLine]:
    """Every slot, broad to narrow, with its state, confidence and plain sentences."""
    lines = []
    for name in FUNNEL:
        current = slot(profile, name)
        lines.append(
            SlotLine(
                name,
                LABELS[name],
                name not in OPTIONAL_SLOTS,
                current.state,
                current.confidence,
                tuple(_sentences(profile, name)),
            )
        )
    return lines


def _sentences(p: BeatProfile, name: SlotName) -> list[str]:
    if name == "editorial_line":
        line = p.editorial_line.value
        return (
            [f"Editorial line: {_end(line)}"]
            if line and line.strip()
            else ["No editorial line: stories stay neutral."]
        )
    if name == "thin_sourcing":
        thin = p.thin_sourcing.value
        if thin and thin.single_source_briefs:
            return [
                "A story from one trusted source may run as a short brief; "
                "every brief still goes to a person."
            ]
        return ["Single-source briefs are off: a story needs more than one source."]
    if name == "fact_source":
        fact = p.fact_source.value
        if fact is None:
            return ["No fact source suggested."]
        return [f"Suggested fact source: {_end(fact.suggestion)} You connect it yourself."]
    if getattr(p, name).value is None:
        return ["Nothing yet."]
    return _value_sentences(p, name)


def _value_sentences(p: BeatProfile, name: SlotName) -> list[str]:
    if name == "name_pitch":
        value = p.name_pitch.value
        assert value is not None
        return [f"{_line(value.display_name)}: {_end(value.pitch)}"]
    if name == "scope_in":
        return _listed("It covers", p.scope_in.value)
    if name == "scope_out":
        return _listed("It leaves out", p.scope_out.value)
    if name == "entities":
        entities = p.entities.value or []
        names = [_line(e.name) for e in entities]
        shown = names[:MAX_NAMES] + (
            [f"{len(names) - MAX_NAMES} more"] if len(names) > MAX_NAMES else []
        )
        out = [f"It follows {_join(shown)}."] if shown else ["Nothing yet."]
        if any(e.unverified for e in entities):
            out.append("X handles the probe suggested are unverified until the first sweep.")
        return out
    if name == "news_judgment":
        judgment = p.news_judgment.value
        assert judgment is not None
        out = [_end(rule) for rule in judgment.rules if rule.strip()]
        out += _listed("Counts as news:", judgment.counted)
        out += _listed("Not news:", judgment.not_counted)
        return out or ["Nothing yet."]
    if name == "story_types":
        weights = [(t.type, t.weight) for t in p.story_types.value or [] if t.weight > 0]
        total = sum(w for _, w in weights)
        if not weights:
            return ["Nothing yet."]
        mix = [
            f"{TYPE_NAMES[t]} {round(100 * w / total)}%"
            for t, w in sorted(weights, key=lambda tw: -tw[1])
        ]
        return [f"The mix: {_join(mix)}."]
    if name == "sources":
        return _sources(p)
    if name == "audience_voice":
        voice = p.audience_voice.value
        assert voice is not None
        out = [f"Written for {_end(_lower_first(voice.audience))}"]
        if p.settings is not None and p.settings.voice:
            out.append(f"Voice: the {load_voice(p.settings.voice).name} preset.")
        elif voice.voice:
            out.append(f"Voice: {_end('; '.join(_line(v) for v in voice.voice))}")
        return out
    cadence = p.volume_cadence.value
    assert cadence is not None
    out = [
        f"Up to {cadence.max_stories_per_day} "
        f"{'story' if cadence.max_stories_per_day == 1 else 'stories'} a day, "
        f"with a full sweep {_schedule(cadence.schedule)}."
    ]
    out.append(
        "A fast lane checks for breaking news between sweeps."
        if cadence.fast_lane
        else "No fast lane between sweeps."
    )
    return out


def _sources(p: BeatProfile) -> list[str]:
    sources = p.sources.value
    assert sources is not None
    out = []
    for level in ("high", "medium", "low"):
        handles = [
            _mark(w.handle, w.unverified) for w in sources.x_watchlist or [] if w.trust == level
        ]
        if handles:
            out.append(f"On X, {level} trust: {_join(handles)}.")
        feeds = [_mark(r.url, r.unverified) for r in sources.rss or [] if r.trust == level]
        if feeds:
            out.append(f"Feeds, {level} trust: {_join(feeds)}.")
    if sources.search_seeds:
        out.append(f"Searches for {_join([_quote(s) for s in sources.search_seeds])}.")
    return out or ["Nothing yet."]


def _schedule(cron: str) -> str:
    """The common sweep schedules in words; anything else as its cron expression."""
    minute, hour, *rest = cron.split()
    if rest == ["*", "*", "*"]:
        if hour == "*" and (m := re.fullmatch(r"\*/(\d+)", minute)):
            return f"every {m[1]} minutes"
        if minute.isdigit() and hour == "*":
            return "every hour"
        if minute.isdigit() and (h := re.fullmatch(r"\*/(\d+)", hour)):
            return "every hour" if h[1] == "1" else f"every {h[1]} hours"
        if minute.isdigit() and hour.isdigit():
            return f"once a day at {int(hour):02d}:{int(minute):02d} UTC"
    return f"on the schedule {cron}"


def _listed(lead: str, items: list[str] | None) -> list[str]:
    cleaned = [_line(i) for i in items or [] if i.strip()]
    return [f"{lead} {_join(cleaned)}."] if cleaned else []


def _join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} and {items[-1]}"


def _mark(source: str, unverified: bool | None) -> str:
    return f"{source} (unverified)" if unverified else source


def _quote(text: str) -> str:
    return f"“{_line(text)}”"


def _line(text: str) -> str:
    return " ".join(text.split())


def _end(text: str) -> str:
    """One line, ending as a sentence."""
    line = _line(text)
    return line if line.endswith((".", "!", "?")) else f"{line}."


def _lower_first(text: str) -> str:
    line = _line(text)
    # "Knowledgeable fans" reads "Written for knowledgeable fans"; "UFC fans" keeps its case.
    if len(line) > 1 and line[0].isupper() and line[1].islower():
        return line[0].lower() + line[1:]
    return line


@dataclass(frozen=True)
class SettingLine:
    """A step-1 setting that belongs to no slot (ADR 0052), as the playback says it."""

    name: Literal["voice", "auto_write", "humanize", "research", "cadence", "approval", "publish"]
    sentence: str
    chosen: bool  # the owner's, or the safe default


CHANNELS = {"site_markdown": "the site", "x_thread": "an X thread", "webhook": "the webhook"}


def setting_lines(profile: BeatProfile) -> list[SettingLine]:
    """The settings no slot holds, in plain words, chosen or at their safe default."""
    s = profile.settings or Settings()
    lines = []
    custom = profile.custom_voice
    if custom is not None:
        fields = voice_fields(custom.style)
        pov = {"first": "first person", "third": "third person"}.get(fields.point_of_view or "", "")
        label = {"opinion": "labelled Opinion", "analysis": "labelled Analysis"}.get(
            fields.opinion or "", ""
        )
        still = {"point_of_view": "the point of view", "opinion": "whether it argues"}
        open_ = " and ".join(still[f] for f in custom.open)
        detail = ", ".join(p for p in (pov, label, f"{open_} still open" if open_ else "") if p)
        count = len(s.voice_samples or [])
        lines.append(SettingLine("voice", f"Stories are written in your own voice, from your "
                                 f"{count} samples" + (f" ({detail})." if detail else "."),
                                 True))  # fmt: skip
    elif s.voice:
        voice = load_voice(s.voice)
        pov = {"first": "first person", "third": "third person"}.get(
            voice.fields.point_of_view or "", ""
        )
        label = {"opinion": "labelled Opinion", "analysis": "labelled Analysis"}.get(
            voice.fields.opinion or "", ""
        )
        detail = ", ".join(p for p in (pov, label) if p)
        lines.append(SettingLine("voice", f"Stories are written in the {voice.name} voice"
                                 + (f" ({detail})." if detail else "."), True))  # fmt: skip
    else:
        lines.append(SettingLine("voice", "The voice comes from the description and answers.",
                                 False))  # fmt: skip
    auto = s.auto_write is not False
    lines.append(SettingLine("auto_write", "Stories are written as soon as they're researched."
                             if auto else "Stories stop after their research and outline, and "
                             "wait for you to write them or say Write article.",
                             s.auto_write is not None))  # fmt: skip
    humanize = s.humanize is not False
    lines.append(SettingLine("humanize", "Drafts with AI tells get a line edit before checking."
                             if humanize else "Drafts go to the fact-check as written, with no "
                             "line edit.", s.humanize is not None))  # fmt: skip
    depth = s.research_depth or "standard"
    sides = {"full_picture": "every side with a stake",
             "lean_to_line": "the sides the editorial line cares about first",
             "mostly_our_side": "mostly the sides the editorial line cares about"}[
        s.research_perspectives or "full_picture"]  # fmt: skip
    researched = {
        "quick": "Stories are written from what the newsroom already has, with no extra searching.",
        "standard": "A story with only one outlet, none high trust, may get one search for a "
        "second.",
        "deep": f"Each story is looked at from {sides} first, with a question for each; when "
        "a story needs a second outlet, each question can get a search.",
    }[depth]
    lines.append(SettingLine("research", researched,
                             s.research_depth is not None
                             or s.research_perspectives is not None))  # fmt: skip
    parts = [f"Sweeps follow {s.timezone or 'UTC'} time"]
    if s.quiet_hours is not None:
        parts.append(f"none run from {s.quiet_hours.start} to {s.quiet_hours.end}")
    lane = profile.volume_cadence.value
    if s.fast_lane_minutes is not None and lane is not None and lane.fast_lane:
        parts.append(f"the fast lane checks every {s.fast_lane_minutes} minutes")
    chosen_cadence = any(v is not None for v in (s.timezone, s.quiet_hours, s.fast_lane_minutes))
    lines.append(SettingLine("cadence", "; ".join(parts) + ".", chosen_cadence))
    gate = s.approval == "auto_after_checks"
    follow = s.breaking_approval == "follow_beat"
    approved = ("Clean, well-sourced stories publish on their own" + (
        ", breaking ones too; you approve the rest." if follow
        else "; you approve the rest, and every breaking story.")) if gate \
        else "Every story waits for your approval."  # fmt: skip
    owners = s.approval is not None or s.breaking_approval is not None
    lines.append(SettingLine("approval", approved, owners))
    channels = [CHANNELS.get(c, c) for c in (s.publish or ["site_markdown"])]
    joined = (
        channels[0] if len(channels) == 1 else ", ".join(channels[:-1]) + " and " + channels[-1]
    )
    lines.append(SettingLine("publish", f"Approved stories go to {joined}.", s.publish is not None))
    return lines
