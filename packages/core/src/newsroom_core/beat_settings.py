"""A beat's step-1 settings, read back from its row and changed later (docs/memory.md, Beat
settings; ADR 0067).

The same mapping the probe writes a new beat with (`beat_with_settings`, used by generate.py),
so a setting means the same thing wherever it's set. A change gets the probe's checks
(`check_settings`) and the pack's (`build_pack`, in `BeatLibrary.save`) before anything is
stored, and touches nothing else: in style.md only the sections a setting owns, in beat.yaml
only its keys. A setting left unset (None) means its default, so clearing one writes the beat
as the probe would have.
"""

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Literal

from pydantic import ValidationError

from newsroom_agents.style import style_section, with_style_section
from newsroom_agents.voices import list_voices, load_voice
from newsroom_core.beatpack import BeatPackError, build_pack
from newsroom_core.beats import BeatLibrary, StaleBeat, check_data
from newsroom_core.probe.settings import NEUTRAL, SettingsError, apply_settings, check_settings
from newsroom_schema import BeatProfile
from newsroom_schema.beat import Beat, Breaking, Research, Writing
from newsroom_schema.beat_profile import Settings

# What a voice preset is made of (ADR 0051); the beat's Audience and Editorial line are its own.
VOICE_SECTIONS = ("Voice", "Rules", "Banned phrasings", "Example articles")
# The channels step 1 offers. A beat may publish to others too, set in its beat.yaml: the
# settings never show them, and never drop them.
CHANNELS = ("site_markdown", "x_thread", "webhook")


@dataclass(frozen=True)
class VoiceChoice:
    """How the beat's voice came about: a preset as it is, a preset since edited by hand
    (`preset` names it), a custom voice drafted from samples (ADR 0057), or one written by hand."""

    kind: Literal["preset", "edited", "custom", "own"]
    preset: str | None = None


@dataclass(frozen=True)
class BeatSettings:
    slug: str
    settings: Settings  # every setting, its default filled in where the beat leaves it out
    voice: VoiceChoice
    updated: datetime | None  # pass back to `change`, so it never overwrites an unseen save
    # Settings the beat holds in a form these can't show (a section written by hand that's
    # too long, a value beyond step 1's range): unset in `settings`, and kept as written.
    kept: tuple[str, ...] = ()


def view(library: BeatLibrary, slug: str) -> BeatSettings:
    """The beat's settings as they are now."""
    row, pack = library.row(slug), library.get(slug)
    voice = voice_choice(pack.style, row.profile, custom=row.voice is not None)
    settings, kept = settings_of(pack.beat, pack.style, voice)
    return BeatSettings(slug, settings, voice, row.updated, kept)


def change(
    library: BeatLibrary,
    slug: str,
    chosen: Settings,
    now: datetime,
    updated: datetime | None = None,
) -> BeatSettings:
    """Save `chosen`, every setting of the beat, over what it has. Raises SettingsError or
    BeatPackError, storing nothing, if a check fails; StaleBeat if the beat was saved after
    `updated`, the time its settings were read, or while this change was being made.

    Pass `updated` from the `view` the change was made on: without it, only a save landing
    during this call is caught, not one since the settings were shown."""
    if chosen.voice_samples is not None:
        raise SettingsError(["voice_samples: a custom voice from samples can't be changed here "
                             "yet; pick a preset, or edit the beat's style.md"])  # fmt: skip
    check_settings(chosen)
    current = view(library, slug)
    if updated is not None and current.updated != updated:
        raise StaleBeat(slug)
    source = library.source(slug)
    preset = chosen.voice is not None and chosen.voice != current.settings.voice
    changed = replace(
        source,
        beat=beat_with_settings(source.beat, chosen),
        style=_with_style(source.style, chosen, current.settings),
        voice=None if preset else source.voice,  # a preset replaces a custom voice whole
    )
    # `newsroom beat validate`'s data check too (docs/memory.md, Beat settings).
    problems = check_data(build_pack(library.files(slug), changed))
    if problems:
        raise BeatPackError(problems)

    def profile(old: dict[str, Any]) -> dict[str, Any]:
        if preset:  # the custom voice it described is gone
            old = {k: v for k, v in old.items() if k != "custom_voice"}
        return _profile_after(old, chosen, current.settings)

    library.replace(slug, changed, now, profile=profile, expected=current.updated)
    return view(library, slug)


def overlay(current: Settings, given: dict[str, Any]) -> Settings:
    """`current` with the settings in `given` changed (None clears one), dropping what the
    change leaves meaningless: the sides below Deep, the fast-lane interval with the lane off,
    and breaking news following an approval that holds every story anyway."""
    data = {**current.model_dump(mode="json", exclude_none=True), **given}
    data = {k: v for k, v in data.items() if v is not None}
    # Only what the change left behind: a setting given here is the owner's, and checked.
    if data.get("research_depth") != "deep" and "research_perspectives" not in given:
        data.pop("research_perspectives", None)
    if data.get("fast_lane") is not True and "fast_lane_minutes" not in given:
        data.pop("fast_lane_minutes", None)
    if data.get("approval") != "auto_after_checks" and "breaking_approval" not in given:
        data["breaking_approval"] = "queue"
    return Settings.model_validate(data)


def beat_with_settings(beat: dict[str, Any], chosen: Settings) -> dict[str, Any]:
    """beat.yaml with the step-1 settings in `chosen` put in. Settings it leaves unset keep
    beat.yaml's value where the beat must have one (approval, schedule) and go back to their
    default where it needn't (time zone, quiet hours, writing, research, breaking)."""
    given = chosen.model_dump(mode="json", exclude_none=True)
    out = dict(beat)
    for key in ("approval", "schedule", "max_stories_per_day", "fast_lane",
                "single_source_briefs"):  # fmt: skip
        if key in given:
            out[key] = given[key]
    if "publish" in given:
        others = [c for c in out.get("publish") or [] if c not in CHANNELS]
        out["publish"] = [*given["publish"], *others]
    _nested(out, "writing", {"auto_write": given.get("auto_write"),
                             "humanize": given.get("humanize")})  # fmt: skip
    _nested(out, "research", {"depth": given.get("research_depth"),  # ADR 0063
                              "perspectives": given.get("research_perspectives")})  # fmt: skip
    _nested(out, "breaking", {"approval": given.get("breaking_approval")})  # ADR 0064
    # The owner's cadence beyond the schedule (ADR 0065, ADR 0066); an interval only for a
    # lane that runs.
    _put(out, "timezone", given.get("timezone"))
    _put(out, "quiet_hours", given.get("quiet_hours"))
    _put(out, "fast_lane_minutes", given.get("fast_lane_minutes") if out.get("fast_lane") else None)
    return out


def settings_of(beat: Beat, style: str, voice: VoiceChoice) -> tuple[Settings, tuple[str, ...]]:
    """Every step-1 setting of a beat, read from its beat.yaml and style.md, with the defaults
    the engine uses where it leaves one out; and the names of those it holds in a form a
    setting can't (BeatSettings.kept), left unset so a change keeps them as written."""
    writing = beat.writing or Writing()
    research = beat.research or Research()
    breaking = beat.breaking or Breaking()
    deep = research.depth == "deep"
    line, audience = _said(style, "Editorial line", 600), _said(style, "Audience", 300)
    values: dict[str, Any] = {
        "voice": voice.preset if voice.kind == "preset" else None,
        "audience": audience or None,  # "" is none stated
        "editorial_line": "" if line == NEUTRAL else line,
        "single_source_briefs": bool(beat.single_source_briefs),
        "auto_write": writing.auto_write is not False,
        "humanize": writing.humanize is not False,
        "research_depth": research.depth or "standard",
        "research_perspectives": (research.perspectives or "full_picture") if deep else None,
        "schedule": beat.schedule,
        "max_stories_per_day": beat.max_stories_per_day,
        "fast_lane": bool(beat.fast_lane),
        "fast_lane_minutes": (beat.fast_lane_minutes or 15) if beat.fast_lane else None,
        "timezone": beat.timezone or "UTC",
        "quiet_hours": beat.quiet_hours.model_dump() if beat.quiet_hours else None,
        # "auto" is the older name for auto_after_checks: the same gate (ADR 0022).
        "approval": "queue" if beat.approval == "queue" else "auto_after_checks",
        "breaking_approval": breaking.approval or "queue",
        "publish": [c for c in beat.publish if c in CHANNELS] or None,
    }
    kept = [name for name, said in (("editorial_line", line), ("audience", audience))
            if said is None]  # fmt: skip
    if values["publish"] is None:  # only channels step 1 doesn't offer: kept, never a default
        kept.append("publish")
    values = {k: v for k, v in values.items() if v is not None}
    try:
        return Settings.model_validate(values), tuple(kept)
    except ValidationError as exc:
        # Only values that can be kept as written fail here (stories per day, schedule): the
        # pack's own checks hold the rest to step 1's choices.
        bad = {str(error["loc"][0]) for error in exc.errors() if error["loc"]}
        kept += sorted(bad)
        rest = {k: v for k, v in values.items() if k not in bad}
        return Settings.model_validate(rest), tuple(kept)


def voice_choice(style: str, profile: dict[str, Any] | None, custom: bool) -> VoiceChoice:
    """A preset when the beat's voice sections are exactly a preset's; otherwise how it came
    about, from the beat's row."""
    mine = [style_section(style, name) for name in VOICE_SECTIONS]
    for voice in list_voices():
        if [style_section(voice.style, name) for name in VOICE_SECTIONS] == mine:
            return VoiceChoice("preset", voice.slug)
    if custom:
        return VoiceChoice("custom")
    chosen = ((profile or {}).get("settings") or {}).get("voice")
    return VoiceChoice("edited", chosen) if isinstance(chosen, str) else VoiceChoice("own")


def _with_style(style: str, chosen: Settings, current: Settings) -> str:
    """style.md with the sections the changed settings own rewritten, the rest as it was."""
    if chosen.voice is not None and chosen.voice != current.voice:
        preset = load_voice(chosen.voice).style
        for name in VOICE_SECTIONS:
            style = with_style_section(style, name, style_section(preset, name))
    if chosen.audience is not None and chosen.audience != current.audience:
        style = with_style_section(style, "Audience", f"- {_line(chosen.audience)}")
    if chosen.editorial_line is not None and chosen.editorial_line != current.editorial_line:
        line = _line(chosen.editorial_line) or NEUTRAL  # a blank line is no line: neutral
        style = with_style_section(style, "Editorial line", f"- {line}")
    return style


def _profile_after(profile: dict[str, Any], chosen: Settings, before: Settings) -> dict[str, Any]:
    """A probe-made beat's profile after this change, so tuning the beat later starts from it.
    Only the settings changed here become the owner's (ADR 0052: a profile's settings are never
    asked about again, so defaults the page showed mustn't count as chosen), and they go into
    the slots too, as the probe puts them (`apply_settings`), since slots have the final word
    when a beat is generated again. A profile that doesn't read as one keeps its slots."""
    settings = dict(profile.get("settings") or {})
    new = chosen.model_dump(mode="json", exclude_none=True)
    old = before.model_dump(mode="json", exclude_none=True)
    for key in (set(new) | set(old)) - {"voice"}:
        if new.get(key) != old.get(key):
            if key in new:
                settings[key] = new[key]
            else:
                settings.pop(key, None)  # cleared: back to its default
    if "voice" in new and new["voice"] != old.get("voice"):
        settings["voice"] = new["voice"]
        settings.pop("voice_samples", None)
    try:
        stored = BeatProfile.model_validate(profile)
        updated = apply_settings(stored, Settings.model_validate(settings))
    except (ValidationError, SettingsError):
        return {**profile, "settings": settings}
    return updated.model_dump(mode="json", exclude_none=True)


def _said(style: str, heading: str, limit: int) -> str | None:
    """A section's words on one line, bullets taken off; "" if it says nothing, None if it's
    longer than a setting can hold (written by hand)."""
    lines = [line.strip() for line in style_section(style, heading).splitlines() if line.strip()]
    text = " ".join(line[2:].strip() if line[:2] in ("- ", "* ") else line for line in lines)
    return text if len(text) <= limit else None


def _line(text: str) -> str:
    """One line, so a value can never start a heading or section of its own."""
    return " ".join(text.split())


def _nested(beat: dict[str, Any], key: str, values: dict[str, Any]) -> None:
    """Set the step-1 keys of one of beat.yaml's sections, keeping any others it has."""
    part = {k: v for k, v in (beat.get(key) or {}).items() if k not in values}
    part |= {k: v for k, v in values.items() if v is not None}
    _put(beat, key, part or None)


def _put(beat: dict[str, Any], key: str, value: Any) -> None:
    if value is None:
        beat.pop(key, None)
    else:
        beat[key] = value
