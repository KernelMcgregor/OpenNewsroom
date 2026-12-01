"""A beat's cadence beyond its cron schedule (docs/beat-settings.md; ADR 0065): its time zone,
and quiet hours, a daily window with no sweeps, in that time zone. A sweep due inside the window
waits for its end. A window may cross midnight (23:00 to 07:00)."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


class CadenceError(ValueError):
    pass


def zone(name: str | None) -> tzinfo:
    """The beat's time zone, an IANA name ("Europe/London"); UTC when it has none."""
    if not name or name == "UTC":
        return UTC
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
        return datetime.combine(day, self.end, tzinfo=zone).astimezone(UTC)
