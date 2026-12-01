"""A beat's cadence beyond its cron schedule (docs/beat-settings.md; ADR 0065): its time zone,
and quiet hours, a daily window with no sweeps, in that time zone. A sweep due inside the window
waits for its end. A window may cross midnight (23:00 to 07:00)."""

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


class CadenceError(ValueError):
    pass


@lru_cache(maxsize=1)
def _names() -> frozenset[str]:
    return frozenset(available_timezones())


def zone(name: str | None) -> tzinfo:
    """The beat's time zone, an IANA name ("Europe/London"); UTC when it has none."""
    if not name or name == "UTC":
        return UTC
    if name not in _names():  # exactly, case and all: a case-insensitive disk would let "utc" by
        raise CadenceError(f"{name!r} is not a time zone (an IANA name, e.g. Europe/London)")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise CadenceError(
            f"{name!r} is not a time zone (an IANA name, e.g. Europe/London)"
        ) from exc


@dataclass(frozen=True)
class QuietHours:
    start: time
    end: time

    @classmethod
    def parse(cls, start: str, end: str) -> "QuietHours":
        times = []
        for text in (start, end):
            match = _HHMM.match(text)
            if match is None:
                raise CadenceError(f"{text!r}: quiet hours are HH:MM, 00:00 to 23:59")
            times.append(time(int(match.group(1)), int(match.group(2))))
        if times[0] == times[1]:
            raise CadenceError("quiet hours can't start and end at the same time")
        return cls(times[0], times[1])

    def after(self, moment: datetime, zone: tzinfo) -> datetime:
        """`moment`, or, if it falls inside the window, the window's end (in UTC)."""
        local = moment.astimezone(zone)
        now = local.time().replace(tzinfo=None)
        crosses = self.start > self.end
        inside = (now >= self.start or now < self.end) if crosses else self.start <= now < self.end
        if not inside:
            return moment
        day = local.date() + timedelta(days=1) if crosses and now >= self.start else local.date()
        return _first_reaching(day, self.end, zone, moment)


def _first_reaching(day: date, wall: time, zone: tzinfo, moment: datetime) -> datetime:
    """The first instant after `moment` when the clock in `zone` reads `wall` on `day`, or, if a
    clock change skips that time, when the clock jumps past it. A time a clock change repeats
    has two instants: the first one after `moment` counts."""
    for fold in (0, 1):
        at = datetime.combine(day, wall, tzinfo=zone).replace(fold=fold).astimezone(UTC)
        if at > moment and at.astimezone(zone).replace(tzinfo=None) == datetime.combine(day, wall):
            return at
    # Skipped by a clock change: step from just before the gap to the minute the clock passes it.
    at = datetime.combine(day, wall, tzinfo=zone).replace(fold=1).astimezone(UTC)
    for _ in range(24 * 60):
        local = at.astimezone(zone)
        if at > moment and (local.date(), local.time()) >= (day, wall):
            return at
        at += timedelta(minutes=1)
    return at
