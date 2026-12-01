"""A beat's step-1 settings, read back from its row and changed later (ADR 0067): the same
mapping the probe writes with, every check before anything is stored, and nothing else in the
beat touched."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from newsroom_agents.style import style_section
from newsroom_agents.voices import load_voice
from newsroom_core.beat_settings import change, overlay, view
from newsroom_core.beats import BeatLibrary, StaleBeat
from newsroom_core.home import Home, open_home
from newsroom_core.probe.settings import SettingsError
from newsroom_memory.beats import BeatRecords
from newsroom_schema.beat_profile import Settings

REPO = Path(__file__).parents[3]
CITY_HALL = REPO / "beats" / "examples" / "city-hall"
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
LATER = NOW + timedelta(hours=1)


@pytest.fixture
def home(tmp_path: Path) -> Home:
    return open_home(tmp_path / "home")


@pytest.fixture
def library(home: Home) -> BeatLibrary:
    library = BeatLibrary(home)
    library.import_folder(CITY_HALL, NOW)
    return library


def _with(settings: Settings, **changes: Any) -> Settings:
    return Settings.model_validate(
        {**settings.model_dump(mode="json", exclude_none=True), **changes}
    )


def test_an_imported_beats_settings_are_read_with_their_defaults(library: BeatLibrary) -> None:
    shown = view(library, "city-hall")
    s = shown.settings
    assert (s.approval, s.schedule, s.max_stories_per_day) == ("queue", "0 */3 * * *", 6)
    assert (s.fast_lane, s.fast_lane_minutes, s.timezone, s.quiet_hours) == (True, 15, "UTC", None)
    assert (s.auto_write, s.humanize, s.single_source_briefs) == (True, True, False)
    assert (s.research_depth, s.research_perspectives) == ("standard", None)
    assert (s.breaking_approval, s.publish) == ("queue", ["site_markdown", "x_thread"])
    assert s.editorial_line == "" and s.audience is None  # its style.md states neither
    assert (shown.voice.kind, shown.voice.preset) == ("own", None)
    assert shown.updated == NOW


def test_saving_the_settings_as_read_changes_nothing(library: BeatLibrary) -> None:
    before = library.get("city-hall")
    change(library, "city-hall", view(library, "city-hall").settings, LATER)
    after = library.get("city-hall")
    assert after.style == before.style and after.sources == before.sources
    assert after.beat.model_dump(exclude_none=True) == {
        **before.beat.model_dump(exclude_none=True),
        # Defaults the beat left out are now written down, with the same meaning.
        "timezone": "UTC",
        "fast_lane_minutes": 15,
        "single_source_briefs": False,
        "writing": {"auto_write": True, "humanize": True},
        "research": {"depth": "standard", "perspectives": "full_picture"},
        "breaking": {"approval": "queue"},
    }


def test_a_change_is_stored_and_read_back(library: BeatLibrary) -> None:
    current = view(library, "city-hall").settings
    chosen = _with(current, approval="auto_after_checks", breaking_approval="follow_beat",
                   research_depth="deep", research_perspectives="lean_to_line",
                   timezone="Europe/London", quiet_hours={"start": "23:00", "end": "07:00"},
                   fast_lane_minutes=5, auto_write=False)  # fmt: skip
    shown = change(library, "city-hall", chosen, LATER)
    assert shown.settings == chosen
    assert shown.updated == LATER
    beat = library.get("city-hall").beat
    assert beat.approval == "auto_after_checks" and beat.breaking is not None
    assert beat.research is not None and beat.research.perspectives == "lean_to_line"
    assert beat.quiet_hours is not None and beat.quiet_hours.start == "23:00"


def test_clearing_a_setting_puts_its_default_back(library: BeatLibrary) -> None:
    current = view(library, "city-hall").settings
    quiet = _with(current, quiet_hours={"start": "23:00", "end": "07:00"}, research_depth="deep",
                  research_perspectives="mostly_our_side")  # fmt: skip
    change(library, "city-hall", quiet, LATER)
    cleared = quiet.model_copy(update={"quiet_hours": None, "research_depth": "standard",
                                       "research_perspectives": None})  # fmt: skip
    shown = change(library, "city-hall", cleared, LATER + timedelta(hours=1))
    assert shown.settings.quiet_hours is None and shown.settings.research_perspectives is None
    beat = library.get("city-hall").beat
    assert beat.quiet_hours is None
    assert beat.research is not None and beat.research.depth == "standard"
    assert "perspectives" not in beat.research.model_dump(exclude_unset=True)


def test_a_change_that_fails_a_check_stores_nothing(library: BeatLibrary, home: Home) -> None:
    before = BeatRecords(home.engine).get("city-hall")
    current = view(library, "city-hall").settings
    with pytest.raises(SettingsError, match="research_perspectives"):
        change(library, "city-hall", _with(current, research_perspectives="lean_to_line"), LATER)
    with pytest.raises(SettingsError, match="follow_beat"):
        change(library, "city-hall", _with(current, breaking_approval="follow_beat"), LATER)
    with pytest.raises(SettingsError, match="schedule"):
        change(library, "city-hall", _with(current, schedule="every day at 9"), LATER)
    after = BeatRecords(home.engine).get("city-hall")
    assert after == before and after is not None and after.updated == NOW


def test_a_change_made_on_an_old_read_is_refused(library: BeatLibrary) -> None:
    first = view(library, "city-hall")
    change(library, "city-hall", _with(first.settings, max_stories_per_day=3), LATER,
           updated=first.updated)  # fmt: skip
    with pytest.raises(StaleBeat):  # someone saved since `first` was read
        change(library, "city-hall", _with(first.settings, max_stories_per_day=9),
               LATER + timedelta(hours=1), updated=first.updated)  # fmt: skip
    assert library.get("city-hall").beat.max_stories_per_day == 3


def test_an_unknown_beat_is_refused(library: BeatLibrary) -> None:
    from newsroom_core.beatpack import BeatPackError

    with pytest.raises(BeatPackError, match="no beat"):
        view(library, "nope")


def test_a_preset_voice_replaces_only_the_voice_sections(library: BeatLibrary) -> None:
    current = view(library, "city-hall").settings
    lined = change(
        library,
        "city-hall",
        _with(current, audience="Residents", editorial_line="Riders first"),
        LATER,
    )
    shown = change(library, "city-hall", _with(lined.settings, voice="columnist"),
                   LATER + timedelta(hours=1))  # fmt: skip
    assert (shown.voice.kind, shown.voice.preset, shown.settings.voice) == (
        "preset",
        "columnist",
        "columnist",
    )
    style, preset = library.get("city-hall").style, load_voice("columnist").style
    for name in ("Voice", "Rules", "Banned phrasings", "Example articles"):
        assert style_section(style, name) == style_section(preset, name)
    assert style_section(style, "Audience") == "- Residents"  # the beat's own, kept
    assert style_section(style, "Editorial line") == "- Riders first"
    assert style.startswith("# House style: city-hall desk (example)")


def test_a_preset_edited_by_hand_reads_as_edited(library: BeatLibrary, home: Home) -> None:
    current = view(library, "city-hall").settings
    change(library, "city-hall", _with(current, voice="columnist"), LATER)
    row = BeatRecords(home.engine).get("city-hall")
    assert row is not None and row.profile is None  # an imported beat: no profile to keep it
    library.save(
        replace(
            library.source("city-hall"),
            style=row.style.replace("## Rules\n", "## Rules\n- Mine.\n"),
        ),
        LATER + timedelta(hours=1),
        profile={"settings": {"voice": "columnist"}},
    )
    shown = view(library, "city-hall")
    assert (shown.voice.kind, shown.voice.preset, shown.settings.voice) == (
        "edited",
        "columnist",
        None,
    )


def test_audience_and_line_are_written_as_the_probe_writes_them(library: BeatLibrary) -> None:
    current = view(library, "city-hall").settings
    shown = change(library, "city-hall", _with(current, audience="  Riders \n and residents ",
                                               editorial_line="Transit first"), LATER)  # fmt: skip
    style = library.get("city-hall").style
    assert style_section(style, "Audience") == "- Riders and residents"
    assert style_section(style, "Editorial line") == "- Transit first"
    assert (shown.settings.audience, shown.settings.editorial_line) == (
        "Riders and residents",
        "Transit first",
    )
    neutral = change(library, "city-hall", _with(shown.settings, editorial_line=" "),
                     LATER + timedelta(hours=1))  # fmt: skip
    assert style_section(library.get("city-hall").style, "Editorial line").startswith("- Neutral:")
    assert neutral.settings.editorial_line == ""  # neutral reads back as no line


def test_a_custom_voice_from_samples_isnt_changed_here(library: BeatLibrary) -> None:
    current = view(library, "city-hall").settings
    with pytest.raises(SettingsError, match="voice_samples"):
        change(library, "city-hall", _with(current, voice_samples=["One.", "Two."]), LATER)


def test_switching_a_custom_voice_to_a_preset_drops_its_fingerprint(
    library: BeatLibrary, home: Home
) -> None:
    profile = {"settings": {"voice_samples": ["a", "b"], "humanize": True},
               "custom_voice": {"style": "x"}}  # fmt: skip
    library.save(library.source("city-hall"), LATER, profile=profile, imported_from="/somewhere")
    custom = BeatRecords(home.engine).get("city-hall")
    assert custom is not None
    current = view(library, "city-hall")
    assert current.voice.kind == "own"  # no fingerprint in this row: written by hand
    change(library, "city-hall", _with(current.settings, voice="wire"), LATER + timedelta(hours=1))
    row = BeatRecords(home.engine).get("city-hall")
    assert row is not None and row.voice is None
    assert row.imported_from == "/somewhere"  # kept
    assert row.profile is not None and "custom_voice" not in row.profile
    assert row.profile["settings"]["voice"] == "wire"
    assert "voice_samples" not in row.profile["settings"]


def test_a_change_keeps_the_profile_and_records_the_new_settings(
    library: BeatLibrary, home: Home
) -> None:
    profile = {"name_pitch": {"state": "confirmed"}, "settings": {"voice": "columnist"}}
    library.save(library.source("city-hall"), LATER, profile=profile, imported_from="/packs/ch")
    current = view(library, "city-hall")
    change(
        library, "city-hall", _with(current.settings, auto_write=False), LATER + timedelta(hours=1)
    )
    row = BeatRecords(home.engine).get("city-hall")
    assert row is not None and row.imported_from == "/packs/ch"
    assert row.profile is not None and row.profile["name_pitch"] == {"state": "confirmed"}
    assert row.profile["settings"]["auto_write"] is False
    assert row.profile["settings"]["voice"] == "columnist"  # the voice wasn't changed


def test_channels_the_settings_cant_show_are_kept(library: BeatLibrary) -> None:
    source = library.source("city-hall")
    beat = {**source.beat, "publish": ["site_markdown", "ghost"]}
    library.save(replace(source, beat=beat), LATER)
    current = view(library, "city-hall").settings
    assert current.publish == ["site_markdown"]
    change(library, "city-hall", _with(current, publish=["x_thread"]), LATER + timedelta(hours=1))
    assert library.get("city-hall").beat.publish == ["x_thread", "ghost"]


def test_overlay_drops_what_the_change_makes_meaningless(library: BeatLibrary) -> None:
    current = view(library, "city-hall").settings
    deep = _with(current, research_depth="deep", research_perspectives="lean_to_line",
                 approval="auto_after_checks", breaking_approval="follow_beat")  # fmt: skip
    after = overlay(deep, {"research_depth": "quick", "approval": "queue", "fast_lane": False,
                           "quiet_hours": None})  # fmt: skip
    assert after.research_perspectives is None and after.breaking_approval == "queue"
    assert after.fast_lane is False and after.fast_lane_minutes is None
    assert after.max_stories_per_day == current.max_stories_per_day  # the rest kept


def test_values_the_settings_cant_hold_are_kept_as_written(library: BeatLibrary) -> None:
    source = library.source("city-hall")
    long_line = "Transit first. " * 60  # longer than the setting holds: written by hand
    style = source.style + f"\n## Editorial line\n- {long_line}\n"
    library.save(replace(source, beat={**source.beat, "max_stories_per_day": 80}, style=style),
                 LATER)  # fmt: skip
    shown = view(library, "city-hall")
    assert shown.settings.max_stories_per_day is None and shown.settings.editorial_line is None
    assert set(shown.kept) == {"max_stories_per_day", "editorial_line"}
    # Changing something else leaves them exactly as they were.
    change(
        library, "city-hall", _with(shown.settings, auto_write=False), LATER + timedelta(hours=1)
    )
    pack = library.get("city-hall")
    assert pack.beat.max_stories_per_day == 80
    assert style_section(pack.style, "Editorial line") == style_section(style, "Editorial line")


def test_a_save_racing_another_is_refused_at_the_database(library: BeatLibrary) -> None:
    """The check and the write are one statement, so two saves can't both pass the check."""
    first = view(library, "city-hall")
    library.save(library.source("city-hall"), LATER)  # another process saves in between
    with pytest.raises(StaleBeat):
        library.replace("city-hall", library.source("city-hall"), LATER + timedelta(hours=1),
                        expected=first.updated)  # fmt: skip


def test_only_the_changed_settings_become_the_owners_and_the_slots_follow(
    library: BeatLibrary, home: Home
) -> None:
    """ADR 0052: a profile's settings are the owner's word, never asked about again, and its
    slots have the final word on regeneration. So a change records only what changed, and puts
    it in the slots too, the way the probe does."""
    from newsroom_schema import BeatProfile

    empty = {"state": "empty", "confidence": 0, "evidence": []}
    slots = ("name_pitch", "scope_in", "scope_out", "entities", "news_judgment", "story_types",
             "sources", "audience_voice", "editorial_line", "volume_cadence", "thin_sourcing",
             "fact_source")  # fmt: skip
    profile = {**{name: dict(empty) for name in slots}, "settings": {"voice": "columnist"},
               "unverified": ["@someone"]}  # fmt: skip
    library.save(library.source("city-hall"), LATER, profile=profile)
    current = view(library, "city-hall").settings
    change(library, "city-hall", _with(current, max_stories_per_day=3, single_source_briefs=True),
           LATER + timedelta(hours=1))  # fmt: skip
    row = BeatRecords(home.engine).get("city-hall")
    assert row is not None and row.profile is not None
    assert row.profile["settings"] == {
        "voice": "columnist",  # as it was
        "max_stories_per_day": 3,
        "single_source_briefs": True,
    }  # no defaults recorded as the owner's choices
    stored = BeatProfile.model_validate(row.profile)
    assert stored.volume_cadence.value is not None
    assert stored.volume_cadence.value.max_stories_per_day == 3
    assert stored.thin_sourcing.state == "confirmed"
    assert stored.unverified == ["@someone"]


def test_a_change_runs_the_beats_data_check(library: BeatLibrary) -> None:
    """docs/memory.md: every change goes through `newsroom beat validate` before saving."""
    (library.files("city-hall") / "data" / "votes.csv").write_text("no id column\n1\n")
    current = view(library, "city-hall").settings
    from newsroom_core.beatpack import BeatPackError

    with pytest.raises(BeatPackError, match="votes"):
        change(library, "city-hall", _with(current, auto_write=False), LATER)


def test_overlay_clearing_nothing_is_a_no_op_and_a_given_interval_is_checked(
    library: BeatLibrary,
) -> None:
    current = view(library, "city-hall").settings
    assert current.quiet_hours is None
    assert overlay(current, {"quiet_hours": None}) == current  # `--quiet off` with none set
    off = overlay(current, {"fast_lane": False})
    # An interval given with the lane off is the owner's word: refused, never dropped silently.
    chosen = overlay(off, {"fast_lane_minutes": 5, "schedule": "0 */6 * * *"})
    assert chosen.fast_lane_minutes == 5
    with pytest.raises(SettingsError, match="turn the fast lane on"):
        change(library, "city-hall", chosen, LATER)


def test_channels_none_of_which_the_settings_offer_are_kept(library: BeatLibrary) -> None:
    source = library.source("city-hall")
    library.save(replace(source, beat={**source.beat, "publish": ["ghost"]}), LATER)
    shown = view(library, "city-hall")
    assert shown.settings.publish is None and "publish" in shown.kept
    change(
        library, "city-hall", _with(shown.settings, auto_write=False), LATER + timedelta(hours=1)
    )
    assert library.get("city-hall").beat.publish == ["ghost"]
