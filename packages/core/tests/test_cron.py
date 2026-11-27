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
