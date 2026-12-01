"""The owner's choices on step 1 of Add a beat (docs/beat-settings.md; ADR 0052).

A setting is the owner's word, so it's never asked about or overwritten:
- A setting that covers a whole slot (the editorial line, single-source briefs, or all of the
  volume and cadence fields; the audience together with a preset voice) confirms that slot,
  with `setting` evidence, so the probe never asks about it.
- A setting that covers part of a slot (say, stories per day but not the schedule) sets those
  fields, and the probe may still ask about the rest; the owner's fields are put back after
  every model update (`apply_settings` again), so they always win.
- Approval, publishing, auto-write and humanize belong to no slot. They're never inferred:
  only a setting changes them from their safe defaults (generate.py).
"""

from typing import Any

from newsroom_agents.fingerprint import FingerprintError, build_fingerprint
from newsroom_agents.voice_draft import VoiceDraftError, check_samples
from newsroom_agents.voices import load_voice
from newsroom_core.cadence import CadenceError, QuietHours, zone
from newsroom_core.cron import Cron, CronError
from newsroom_schema import BeatProfile
from newsroom_schema.beat_profile import Settings

# The volume and cadence fields a setting may hold, and their defaults while the slot is empty:
# the example pack's values, not a model's guess, marked inferred at 0.5 so the probe asks.
CADENCE_DEFAULTS: dict[str, Any] = {"max_stories_per_day": 6, "schedule": "0 */3 * * *",
                                    "fast_lane": False}  # fmt: skip
NEUTRAL = "Neutral: report what happened and who said it, and take no side."
EVIDENCE = {"kind": "setting", "ref": "step-1", "text": "chosen on step 1 of Add a beat"}


class SettingsError(ValueError):
    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("; ".join(problems))


def check_settings(settings: Settings) -> None:
    """The checks a schema can't make: the voice exists, the schedule parses."""
    problems = []
    if settings.audience is not None and not settings.audience.strip():
        problems.append("audience: say who the stories are for, or leave it to the probe")
    if settings.voice is not None:
        try:
            load_voice(settings.voice)
        except FileNotFoundError:
            problems.append(f"voice: no preset {settings.voice!r}")
    if settings.voice_samples is not None:
        if settings.voice is not None:
            problems.append("voice: a preset or samples, not both")
        try:  # what voice-draft would refuse, refused before any model call (ADR 0057)
            build_fingerprint(check_samples(settings.voice_samples))
        except (VoiceDraftError, FingerprintError) as exc:
            problems.append(f"voice_samples: {exc}")
    if settings.research_perspectives is not None and settings.research_depth != "deep":
        # The sides shape only the perspective step, which runs only at Deep (ADR 0063).
        problems.append("research_perspectives: the sides apply only with research depth deep")
    if settings.breaking_approval == "follow_beat" and settings.approval != "auto_after_checks":
        # It only lifts breaking news's own wait: with every story waiting, it would do nothing.
        problems.append("breaking_approval: follow_beat applies only with approval "
                        "auto_after_checks")  # fmt: skip
    if settings.timezone is not None:
        try:
            zone(settings.timezone)
        except CadenceError as exc:
            problems.append(f"timezone: {exc}")
    if settings.quiet_hours is not None:
        try:
            QuietHours.parse(settings.quiet_hours.start, settings.quiet_hours.end)
        except CadenceError as exc:
            problems.append(f"quiet_hours: {exc}")
    if settings.fast_lane_minutes is not None and settings.fast_lane is not True:
        # Only with the fast lane turned on here: never an interval for a lane that may not run.
        problems.append("fast_lane_minutes: turn the fast lane on (fast_lane) to set how often")
    if settings.schedule is not None:
        try:
            Cron.parse(settings.schedule)
        except CronError as exc:
            problems.append(f"schedule: {exc}")
    if problems:
        raise SettingsError(problems)


def apply_settings(profile: BeatProfile, settings: Settings | None = None) -> BeatProfile:
    """The profile with the owner's settings put over it (module docstring). With no
    `settings`, the profile's own are put back, as after a model update."""
    chosen = settings if settings is not None else profile.settings
    if chosen is None:
        return profile
    check_settings(chosen)
    data = profile.model_dump(mode="json", exclude_none=True)
    data["settings"] = chosen.model_dump(mode="json", exclude_none=True)
    given = data["settings"]

    def partly(name: str, value: Any) -> None:
        """Some of the slot's fields are the owner's: kept, with setting evidence; the probe may
        still ask about the rest."""
        data[name]["value"] = value
        data[name]["evidence"] = _with_setting(data[name].get("evidence", []))
        if data[name]["state"] == "empty":
            data[name] |= {"state": "inferred", "confidence": 0.5}

    def confirm(name: str, value: Any) -> None:
        data[name] = {"state": "confirmed", "confidence": 1.0, "value": value,
                      "evidence": _with_setting(data[name].get("evidence", []))}  # fmt: skip

    if "editorial_line" in given:
        confirm("editorial_line", given["editorial_line"].strip() or NEUTRAL)
    if "single_source_briefs" in given:
        confirm("thin_sourcing", {"single_source_briefs": given["single_source_briefs"]})
    cadence = {k: given[k] for k in CADENCE_DEFAULTS if k in given}
    if cadence:
        current = data["volume_cadence"].get("value") or dict(CADENCE_DEFAULTS)
        value = {**current, **cadence}
        if len(cadence) == len(CADENCE_DEFAULTS):
            confirm("volume_cadence", value)
        else:
            partly("volume_cadence", value)
    current = data["audience_voice"].get("value")
    # A preset, or a custom voice from samples, is the whole voice (its own sentence in the
    # playback), so the model's guessed voice lines are dropped rather than kept beside it.
    whole = "voice" in given or "voice_samples" in given
    if "audience" in given or (whole and current):
        voice = [] if whole else (current or {}).get("voice", [])
        audience = given["audience"].strip() if "audience" in given else current["audience"]
        value = {"audience": audience, "voice": voice}
        if "audience" in given and whole:
            confirm("audience_voice", value)
        else:
            partly("audience_voice", value)
    return BeatProfile.model_validate(data)


def _with_setting(evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [*[e for e in evidence if e.get("kind") != "setting"], dict(EVIDENCE)]
