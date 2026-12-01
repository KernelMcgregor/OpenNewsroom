"""The scheduler: cron sweeps plus the 15-minute fast lane, one after another in one process,
each reading from where the last clean sweep started."""

import itertools
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from newsroom_agents.models import Models, ScriptedModel
from newsroom_core.beatpack import load_beat
from newsroom_core.home import open_home
from newsroom_core.run import RunReport
from newsroom_core.scheduler import BeatLocked, Scheduler, beat_lock

CITY_HALL = Path(__file__).parents[3] / "beats" / "examples" / "city-hall"
START = datetime(2026, 11, 24, 17, 50, tzinfo=UTC)


class Clock:
    def __init__(self, at: datetime) -> None:
        self.at = at

    def __call__(self) -> datetime:
        return self.at

    def sleep(self, seconds: float) -> None:
        assert seconds > 0
        self.at += timedelta(seconds=seconds)


def scheduler(
    tmp_path: Path, clock: Clock, sweep: Callable[..., RunReport], **kw: Any
) -> Scheduler:
    model = ScriptedModel({})
    return Scheduler(load_beat(CITY_HALL), open_home(tmp_path / "home"), Models(model, model),
                     clock=clock, sleep=clock.sleep, sweep=sweep, **kw)  # fmt: skip


def test_full_sweeps_on_the_cron_and_the_fast_lane_between(tmp_path: Path) -> None:
    clock = Clock(START)
    runs: list[tuple[str, datetime]] = []

    def sweep(pack: Any, home: Any, models: Any, now: datetime, **kw: Any) -> RunReport:
        runs.append((kw["lane"], now))
        clock.at += timedelta(minutes=1)  # sweeps take time
        return RunReport()

    scheduler(tmp_path, clock, sweep).run(until=datetime(2026, 11, 24, 21, 5, tzinfo=UTC))
    full = [t for lane, t in runs if lane == "full"]
    fast = [t for lane, t in runs if lane == "fast"]
    assert full == [
        datetime(2026, 11, 24, 18, 0, tzinfo=UTC),
        datetime(2026, 11, 24, 21, 0, tzinfo=UTC),
    ]
    assert fast[0] == datetime(
        2026, 11, 24, 18, 16, tzinfo=UTC
    )  # 15 min after the last sweep ended
    gaps = [b - a for a, b in itertools.pairwise(fast)]
    assert all(gap >= timedelta(minutes=15) for gap in gaps)
    assert len(fast) >= 8
    starts = [t for _, t in runs]
    assert starts == sorted(starts)  # one at a time


def test_no_fast_lane_when_the_beat_turns_it_off(tmp_path: Path) -> None:
    from dataclasses import replace

    clock = Clock(START)
    lanes: list[str] = []

    def sweep(pack: Any, home: Any, models: Any, now: datetime, **kw: Any) -> RunReport:
        lanes.append(kw["lane"])
        return RunReport()

    s = scheduler(tmp_path, clock, sweep)
    s.pack = replace(s.pack, beat=s.pack.beat.model_copy(update={"fast_lane": False}))
    s.run(until=datetime(2026, 11, 24, 21, 5, tzinfo=UTC))
    assert lanes == ["full", "full"]


def test_it_never_sleeps_more_than_a_minute_at_a_time(tmp_path: Path) -> None:
    clock = Clock(START)
    naps: list[float] = []

    def sleep(seconds: float) -> None:
        naps.append(seconds)
        clock.sleep(seconds)

    s = scheduler(tmp_path, clock, lambda *a, **kw: RunReport())
    s._sleep = sleep
    s.run(until=datetime(2026, 11, 24, 18, 40, tzinfo=UTC))
    assert naps and max(naps) <= 60 and min(naps) > 0


def test_a_crashing_sweep_is_logged_and_the_scheduler_carries_on(tmp_path: Path) -> None:
    clock = Clock(START)
    calls: list[str] = []

    def sweep(pack: Any, home: Any, models: Any, now: datetime, **kw: Any) -> RunReport:
        calls.append(kw["lane"])
        if len(calls) == 1:
            raise RuntimeError("database locked")
        return RunReport()

    lines: list[str] = []
    scheduler(tmp_path, clock, sweep, log=lines.append).run(
        until=datetime(2026, 11, 24, 18, 40, tzinfo=UTC)
    )
    assert len(calls) >= 2
    assert any("database locked" in line for line in lines)


def test_a_beat_runs_in_one_process_at_a_time(tmp_path: Path) -> None:
    home = open_home(tmp_path / "home")
    with beat_lock(home, "city-hall"):
        with pytest.raises(BeatLocked, match="city-hall"), beat_lock(home, "city-hall"):
            pass
        with beat_lock(home, "parks"):
            pass
    with beat_lock(home, "city-hall"):  # released
        pass


# --- cadence (ADR 0065): time zone, quiet hours, fast-lane interval ---


def _with(tmp_path: Path, clock: Clock, sweep: Callable[..., RunReport], **beat: Any) -> Scheduler:
    from dataclasses import replace

    model = ScriptedModel({})
    pack = load_beat(CITY_HALL)
    pack = replace(pack, beat=pack.beat.model_copy(update=beat))
    return Scheduler(pack, open_home(tmp_path / "home"), Models(model, model),
                     clock=clock, sleep=clock.sleep, sweep=sweep)  # fmt: skip


def _recorder(clock: Clock, runs: list[tuple[str, datetime]]) -> Callable[..., RunReport]:
    def sweep(pack: Any, home: Any, models: Any, now: datetime, **kw: Any) -> RunReport:
        runs.append((kw["lane"], now))
        clock.at += timedelta(minutes=1)
        return RunReport()

    return sweep


def test_the_fast_lane_runs_at_the_beats_interval(tmp_path: Path) -> None:
    clock = Clock(START)
    runs: list[tuple[str, datetime]] = []
    _with(tmp_path, clock, _recorder(clock, runs), fast_lane=True,
          fast_lane_minutes=5).run(until=datetime(2026, 11, 24, 18, 20, tzinfo=UTC))  # fmt: skip
    fast = [t for lane, t in runs if lane == "fast"]
    # Five minutes after the start, then five after each sweep ends (each takes a minute).
    assert fast[:3] == [datetime(2026, 11, 24, 17, 55, tzinfo=UTC),
                        datetime(2026, 11, 24, 18, 6, tzinfo=UTC),
                        datetime(2026, 11, 24, 18, 12, tzinfo=UTC)]  # fmt: skip


def test_nothing_runs_in_quiet_hours_and_a_due_sweep_waits_for_their_end(tmp_path: Path) -> None:
    from newsroom_schema.beat import QuietHours

    clock = Clock(datetime(2026, 11, 24, 22, 50, tzinfo=UTC))
    runs: list[tuple[str, datetime]] = []
    quiet = QuietHours(start="23:00", end="07:00")
    _with(tmp_path, clock, _recorder(clock, runs), fast_lane=True, quiet_hours=quiet,
          timezone="UTC").run(until=datetime(2026, 11, 25, 7, 30, tzinfo=UTC))  # fmt: skip
    inside = [t for _, t in runs if t.hour >= 23 or t.hour < 7]
    assert inside == []
    assert ("full", datetime(2026, 11, 25, 7, 0, tzinfo=UTC)) in runs  # the 0:00 one, at 07:00


def test_the_schedule_follows_the_beats_time_zone(tmp_path: Path) -> None:
    clock = Clock(datetime(2026, 11, 24, 12, 0, tzinfo=UTC))
    runs: list[tuple[str, datetime]] = []
    until = datetime(2026, 11, 24, 15, 0, tzinfo=UTC)
    _with(tmp_path, clock, _recorder(clock, runs), schedule="0 9 * * *", fast_lane=False,
          timezone="America/New_York").run(until=until)  # fmt: skip
    assert runs == [("full", datetime(2026, 11, 24, 14, 0, tzinfo=UTC))]  # 9:00 EST


def test_no_sweep_runs_in_quiet_hours_through_the_repeated_hour(tmp_path: Path) -> None:
    """Adversarial (ADR 0065): London's clocks go back on 25 October 2026; a window ending in
    the repeated hour must still hold every sweep, on both passes, with no burst at its end."""
    from zoneinfo import ZoneInfo

    from newsroom_schema.beat import QuietHours

    london = ZoneInfo("Europe/London")
    clock = Clock(datetime(2026, 10, 24, 21, 0, tzinfo=UTC))
    runs: list[tuple[str, datetime]] = []

    def sweep(pack: Any, home: Any, models: Any, now: datetime, **kw: Any) -> RunReport:
        runs.append((kw["lane"], now))
        clock.at += timedelta(seconds=30)
        return RunReport()

    _with(tmp_path, clock, sweep, fast_lane=True, quiet_hours=QuietHours(start="23:00",
          end="01:30"), timezone="Europe/London").run(
        until=datetime(2026, 10, 25, 3, 0, tzinfo=UTC))  # fmt: skip
    for _, at in runs:
        wall = at.astimezone(london).time()
        assert not (wall.hour >= 23 or (wall.hour, wall.minute) < (1, 30)), at
    assert len(runs) < 15  # no burst: before the fix it was dozens


def test_a_full_and_a_fast_sweep_due_at_a_window_end_run_once_each(tmp_path: Path) -> None:
    from newsroom_schema.beat import QuietHours

    clock = Clock(datetime(2026, 11, 24, 22, 50, tzinfo=UTC))
    runs: list[tuple[str, datetime]] = []
    _with(tmp_path, clock, _recorder(clock, runs), schedule="0 7 * * *", fast_lane=True,
          quiet_hours=QuietHours(start="23:00", end="07:00"), timezone="UTC").run(
        until=datetime(2026, 11, 25, 7, 40, tzinfo=UTC))  # fmt: skip
    after = [(lane, t) for lane, t in runs if t >= datetime(2026, 11, 25, 7, 0, tzinfo=UTC)]
    assert after[0] == ("full", datetime(2026, 11, 25, 7, 0, tzinfo=UTC))
    assert after[1][0] == "fast" and after[1][1] >= datetime(2026, 11, 25, 7, 15, tzinfo=UTC)
