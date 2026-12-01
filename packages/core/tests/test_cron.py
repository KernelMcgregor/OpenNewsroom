"""The beat's `schedule`: standard five-field cron, evaluated in UTC."""

from datetime import UTC, datetime

import pytest

from newsroom_core.cron import Cron, CronError

T = datetime(2026, 11, 24, 18, 7, 30, tzinfo=UTC)  # a Tuesday


@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        ("0 */3 * * *", datetime(2026, 11, 24, 21, 0, tzinfo=UTC)),
        ("* * * * *", datetime(2026, 11, 24, 18, 8, tzinfo=UTC)),
        ("*/15 * * * *", datetime(2026, 11, 24, 18, 15, tzinfo=UTC)),
        ("30 6 * * *", datetime(2026, 11, 25, 6, 30, tzinfo=UTC)),
        ("0 9 * * 1-5", datetime(2026, 11, 25, 9, 0, tzinfo=UTC)),
        ("0 9 * * 0", datetime(2026, 11, 29, 9, 0, tzinfo=UTC)),
        ("0 9 * * 7", datetime(2026, 11, 29, 9, 0, tzinfo=UTC)),  # 7 is Sunday too
        ("0 0 1 * *", datetime(2026, 12, 1, 0, 0, tzinfo=UTC)),
        ("0 0 29 2 *", datetime(2028, 2, 29, 0, 0, tzinfo=UTC)),
        ("5,35 18 * * *", datetime(2026, 11, 24, 18, 35, tzinfo=UTC)),
        ("0 8-20/4 * * *", datetime(2026, 11, 24, 20, 0, tzinfo=UTC)),
        # Both day fields restricted: either one matching is enough (cron's rule).
        ("0 0 1 * 3", datetime(2026, 11, 25, 0, 0, tzinfo=UTC)),
        # A day field starting with * counts as unrestricted: both must match (Vixie cron).
        ("0 0 */2 * 3", datetime(2026, 11, 25, 0, 0, tzinfo=UTC)),
        ("0 0 */2 * 4", datetime(2026, 12, 3, 0, 0, tzinfo=UTC)),
        ("0 0 1 1 *", datetime(2027, 1, 1, 0, 0, tzinfo=UTC)),  # across the year
    ],
)
def test_next_run(expr: str, expected: datetime) -> None:
    assert Cron.parse(expr).next_after(T) == expected


def test_next_run_is_strictly_after() -> None:
    at = datetime(2026, 11, 24, 21, 0, tzinfo=UTC)
    assert Cron.parse("0 */3 * * *").next_after(at) == datetime(2026, 11, 25, 0, 0, tzinfo=UTC)


def test_other_time_zones_are_read_as_utc() -> None:
    from datetime import timedelta, timezone

    local = T.astimezone(timezone(timedelta(hours=-5)))
    assert Cron.parse("0 */3 * * *").next_after(local) == datetime(2026, 11, 24, 21, tzinfo=UTC)


@pytest.mark.parametrize(
    "expr",
    ["", "* * * *", "* * * * * *", "60 * * * *", "* 24 * * *", "* * 0 * *", "* * * 13 *",
     "* * * * 8", "*/0 * * * *", "5-1 * * * *", "a * * * *", "@daily", "0 0 31 2 *",
     "0 0 * JAN *"],
)  # fmt: skip
def test_bad_expressions_are_refused(expr: str) -> None:
    with pytest.raises(CronError):
        Cron.parse(expr)


def test_a_naive_time_is_refused() -> None:
    with pytest.raises(ValueError, match="time zone"):
        Cron.parse("* * * * *").next_after(datetime(2026, 11, 24, 18, 0))


# --- the beat's time zone (ADR 0065) ---

from zoneinfo import ZoneInfo  # noqa: E402

LONDON = ZoneInfo("Europe/London")
NEW_YORK = ZoneInfo("America/New_York")


def test_a_schedule_is_read_in_the_beats_time_zone() -> None:
    nine = Cron.parse("0 9 * * *")
    # 9:00 in New York is 14:00 UTC in winter (EST, UTC-5)...
    winter = nine.next_after(datetime(2026, 1, 10, 12, 0, tzinfo=UTC), NEW_YORK)
    assert winter == datetime(2026, 1, 10, 14, 0, tzinfo=UTC)
    # ...and 13:00 UTC in summer (EDT, UTC-4).
    summer = nine.next_after(datetime(2026, 7, 10, 12, 0, tzinfo=UTC), NEW_YORK)
    assert summer == datetime(2026, 7, 10, 13, 0, tzinfo=UTC)


def test_a_time_that_doesnt_exist_on_a_clock_change_is_skipped() -> None:
    # London skips 01:00-02:00 on 29 March 2026: a 01:30 run that day doesn't happen.
    half_one = Cron.parse("30 1 * * *")
    after = half_one.next_after(datetime(2026, 3, 28, 12, 0, tzinfo=UTC), LONDON)
    assert after == datetime(2026, 3, 30, 0, 30, tzinfo=UTC)  # 01:30 BST the next day


def test_a_time_that_happens_twice_runs_once() -> None:
    # London repeats 01:00-02:00 on 25 October 2026: a 01:30 run runs at the first one.
    half_one = Cron.parse("30 1 * * *")
    first = half_one.next_after(datetime(2026, 10, 24, 12, 0, tzinfo=UTC), LONDON)
    assert first == datetime(2026, 10, 25, 0, 30, tzinfo=UTC)  # 01:30 BST
    second = half_one.next_after(first, LONDON)
    assert second == datetime(2026, 10, 26, 1, 30, tzinfo=UTC)  # not 01:30 GMT the same night
