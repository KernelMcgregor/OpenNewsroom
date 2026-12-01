"""The beat's `schedule` (beat.yaml): a standard five-field cron expression, read in the beat's
time zone (`timezone`, UTC by default; ADR 0065). On a clock change, a time that doesn't exist
that day is skipped, and one that happens twice runs once, the first time.

    minute hour day-of-month month day-of-week

Each field is `*`, a number, a range `a-b`, a step `*/n` or `a-b/n`, or a comma list of those.
Day of week is 0-7 (0 and 7 are Sunday). When both day fields are restricted (neither starts
with `*`), a day matching either one runs, as in Vixie cron. Names (JAN, MON) and macros
(@daily) aren't supported.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo

_FIELDS = (("minute", 0, 59), ("hour", 0, 23), ("day of month", 1, 31), ("month", 1, 12),
           ("day of week", 0, 7))  # fmt: skip
_SEARCH_YEARS = 5  # long enough for 29 February


class CronError(ValueError):
    pass


@dataclass(frozen=True)
class Cron:
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]  # 0 = Sunday
    any_day: bool  # day of month is `*`
    any_weekday: bool  # day of week is `*`

    @classmethod
    def parse(cls, expr: str) -> "Cron":
        parts = expr.split()
        if len(parts) != 5:
            raise CronError(
                f"{expr!r}: a schedule needs five fields (minute hour day month weekday)"
            )
        sets = [_field(part, *spec, expr) for part, spec in zip(parts, _FIELDS, strict=True)]
        weekdays = frozenset(d % 7 for d in sets[4])
        cron = cls(
            sets[0],
            sets[1],
            sets[2],
            sets[3],
            weekdays,
            parts[2].startswith("*"),
            parts[4].startswith("*"),
        )
        if cron._next_day(date(2000, 1, 1)) is None:
            raise CronError(f"{expr!r}: never runs")
        return cron

    def next_after(self, moment: datetime, zone: tzinfo = UTC) -> datetime:
        """The first run strictly after `moment`, read in `zone`, returned in UTC."""
        if moment.tzinfo is None:
            raise ValueError("pass a time with a time zone (UTC), not a naive datetime")
        local = moment.astimezone(zone).replace(tzinfo=None, second=0, microsecond=0)
        start = local + timedelta(minutes=1)
        day: date | None = start.date()
        while day is not None:
            if self._runs_on(day):
                for hour in sorted(self.hours):
                    for minute in sorted(self.minutes):
                        wall = datetime(day.year, day.month, day.day, hour, minute)
                        if wall < start:
                            continue
                        at = wall.replace(tzinfo=zone, fold=0).astimezone(UTC)
                        if at.astimezone(zone).replace(tzinfo=None) != wall:
                            continue  # skipped by a clock change: not a time that day
                        if at > moment:  # a wall time that happens twice runs the first time
                            return at
            day = self._next_day(day + timedelta(days=1))
        raise CronError("no run found")  # parse() guarantees one exists

    def _runs_on(self, day: date) -> bool:
        if day.month not in self.months:
            return False
        by_date = day.day in self.days
        by_weekday = (day.weekday() + 1) % 7 in self.weekdays
        if self.any_day or self.any_weekday:
            return by_date and by_weekday
        return by_date or by_weekday

    def _next_day(self, start: date) -> date | None:
        day = start
        while day.year < start.year + _SEARCH_YEARS:
            if self._runs_on(day):
                return day
            day += timedelta(days=1)
        return None


def _field(part: str, name: str, low: int, high: int, expr: str) -> frozenset[int]:
    values: set[int] = set()
    for item in part.split(","):
        body, _, step_text = item.partition("/")
        step = _number(step_text, name, expr) if step_text else 1
        if step < 1:
            raise CronError(f"{expr!r}: {name}: a step must be 1 or more")
        if body == "*":
            first, last = low, high
        elif "-" in body:
            a, b = body.split("-", 1)
            first, last = _number(a, name, expr), _number(b, name, expr)
        else:
            first = _number(body, name, expr)
            last = high if step_text else first
        if not low <= first <= last <= high:
            raise CronError(f"{expr!r}: {name}: {item!r} is outside {low}-{high}")
        values.update(range(first, last + 1, step))
    return frozenset(values)


def _number(text: str, name: str, expr: str) -> int:
    if not text.isascii() or not text.isdigit():
        raise CronError(f"{expr!r}: {name}: {text!r} is not a number")
    return int(text)
