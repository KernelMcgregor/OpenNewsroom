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
