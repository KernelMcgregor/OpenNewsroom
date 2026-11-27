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
