"""Quiet hours (ADR 0065): no sweep inside the owner's window, in the beat's time zone; one due
inside it waits for the window's end."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from newsroom_core.cadence import CadenceError, QuietHours

LONDON = ZoneInfo("Europe/London")


def test_a_time_outside_the_window_stands() -> None:
    quiet = QuietHours.parse("23:00", "07:00")
    noon = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)
    assert quiet.after(noon, LONDON) == noon


def test_a_time_inside_a_window_across_midnight_waits_for_its_end() -> None:
    quiet = QuietHours.parse("23:00", "07:00")
    late = datetime(2026, 1, 10, 23, 30, tzinfo=UTC)  # 23:30 GMT
    assert quiet.after(late, LONDON) == datetime(2026, 1, 11, 7, 0, tzinfo=UTC)
    early = datetime(2026, 1, 11, 3, 0, tzinfo=UTC)  # 03:00 GMT, the same night
    assert quiet.after(early, LONDON) == datetime(2026, 1, 11, 7, 0, tzinfo=UTC)
    summer = datetime(2026, 7, 11, 1, 0, tzinfo=UTC)  # 02:00 BST
    assert quiet.after(summer, LONDON) == datetime(2026, 7, 11, 6, 0, tzinfo=UTC)  # 07:00 BST


def test_a_window_within_one_day() -> None:
    lunch = QuietHours.parse("12:00", "13:30")
    assert lunch.after(datetime(2026, 1, 10, 12, 45, tzinfo=UTC), UTC) == datetime(
        2026, 1, 10, 13, 30, tzinfo=UTC
    )
    assert lunch.after(datetime(2026, 1, 10, 13, 30, tzinfo=UTC), UTC) == datetime(
        2026, 1, 10, 13, 30, tzinfo=UTC
    )  # the end itself is outside


@pytest.mark.parametrize(
    ("start", "end", "problem"),
    [("25:00", "07:00", "HH:MM"), ("7", "08:00", "HH:MM"), ("08:00", "08:00", "same")],
)
def test_a_bad_window_is_refused(start: str, end: str, problem: str) -> None:
    with pytest.raises(CadenceError, match=problem):
        QuietHours.parse(start, end)


NEW_YORK = ZoneInfo("America/New_York")


def test_a_window_ending_in_the_repeated_hour_ends_after_the_due_time() -> None:
    """Adversarial: clocks go back on 1 November 2026 in New York (01:00-02:00 twice). A sweep
    due at 01:10 on the second pass waits for 01:45 on the second pass, not the first one."""
    quiet = QuietHours.parse("01:00", "01:45")
    second_pass = datetime(2026, 11, 1, 6, 10, tzinfo=UTC)  # 01:10 EST
    assert quiet.after(second_pass, NEW_YORK) == datetime(2026, 11, 1, 6, 45, tzinfo=UTC)
    first_pass = datetime(2026, 11, 1, 5, 10, tzinfo=UTC)  # 01:10 EDT
    assert quiet.after(first_pass, NEW_YORK) == datetime(2026, 11, 1, 5, 45, tzinfo=UTC)


def test_a_window_whose_end_is_skipped_ends_when_the_clock_jumps() -> None:
    """Adversarial: clocks go forward on 8 March 2026 in New York (02:00 becomes 03:00). A
    window ending at 02:30 ends at the jump, 03:00 EDT, not an hour later."""
    quiet = QuietHours.parse("23:00", "02:30")
    late = datetime(2026, 3, 8, 5, 0, tzinfo=UTC)  # 00:00 EST
    assert quiet.after(late, NEW_YORK) == datetime(2026, 3, 8, 7, 0, tzinfo=UTC)  # 03:00 EDT


@pytest.mark.parametrize("name", ["utc", "europe/london", "America", "../etc", "posixrules "])
def test_a_time_zone_must_be_an_iana_name_exactly(name: str) -> None:
    from newsroom_core.cadence import zone

    with pytest.raises(CadenceError, match="not a time zone"):
        zone(name)
