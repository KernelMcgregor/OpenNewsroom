"""The scheduler (spec: Architecture): a full sweep on the beat's cron `schedule`, read in its
`timezone`, and, when the beat turns on `fast_lane`, a watchlist sweep `fast_lane_minutes`
(15 by default) after the last one ended. Nothing runs in the beat's `quiet_hours`: a sweep due
inside them waits for their end (ADR 0065). Sweeps run
one after another in this one process, and a lock per beat keeps a second scheduler or a
`newsroom run --once` from sweeping the same beat at the same time, so the daily budgets'
check-then-record holds (ADR 0011, ADR 0012).

What each sweep reads, and from when, is run_once's job (the X cursor and the inbox). Both lanes
run the same layer-1 sweep for now; the full sweep is where agentic expansion (layer 2) will go.
Sleeps are at most a minute long, so a machine waking from sleep runs what's due straight away.
"""

import contextlib
import sys
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import IO

from newsroom_agents.models import Models
from newsroom_core.beatpack import BeatPack
from newsroom_core.cadence import QuietHours, zone
from newsroom_core.cron import Cron
from newsroom_core.home import Home
from newsroom_core.run import RunReport, run_once

FAST_LANE_EVERY = timedelta(minutes=15)  # unless the beat sets fast_lane_minutes
MAX_SLEEP = timedelta(minutes=1)


class BeatLocked(RuntimeError):
    pass


@contextlib.contextmanager
def beat_lock(home: Home, beat: str) -> Iterator[None]:
    """Held while a beat is being swept. Released when the process ends, however it ends."""
    folder = home.root / "locks"
    folder.mkdir(exist_ok=True)
    with (folder / f"{beat}.lock").open("a+") as handle:
        if not _try_lock(handle):
            raise BeatLocked(f"{beat} is already being swept by another newsroom process")
        try:
            yield
        finally:
            _unlock(handle)


def _try_lock(handle: IO[str]) -> bool:
    if sys.platform == "win32":  # pragma: no cover - Windows
        import msvcrt

        handle.seek(0)  # lock and unlock the same byte
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True
    import fcntl

    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _unlock(handle: IO[str]) -> None:
    if sys.platform == "win32":  # pragma: no cover - Windows
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        return
    import fcntl

    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


class Scheduler:
    def __init__(
        self,
        pack: BeatPack,
        home: Home,
        models: Models,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], None] | None = None,
        sweep: Callable[..., RunReport] = run_once,
        log: Callable[[str], None] = print,
    ) -> None:
        import time

        self.pack, self.home, self.models = pack, home, models
        self._clock, self._sleep = clock, sleep or time.sleep
        self._sweep, self._log = sweep, log
        self._cron = Cron.parse(pack.beat.schedule)
        self._zone = zone(pack.beat.timezone)
        q = pack.beat.quiet_hours
        self._quiet = QuietHours.parse(q.start, q.end) if q is not None else None
        minutes = pack.beat.fast_lane_minutes
        self._every = timedelta(minutes=minutes) if minutes else FAST_LANE_EVERY

    def _full_after(self, now: datetime) -> datetime:
        return self._outside_quiet(self._cron.next_after(now, self._zone))

    def _outside_quiet(self, at: datetime) -> datetime:
        return self._quiet.after(at, self._zone) if self._quiet is not None else at

    def run(self, until: datetime | None = None) -> None:
        """Sweep on the timetable until `until` (forever by default; stop it with Ctrl-C)."""
        beat = self.pack.beat.beat
        with beat_lock(self.home, beat):
            now = self._clock()
            next_full = self._full_after(now)
            next_fast = self._outside_quiet(now + self._every)
            first = min(next_full, next_fast) if self.pack.beat.fast_lane else next_full
            self._log(f"{_stamp(now)} {beat}: first sweep {_stamp(first)}, "
                      f"next full sweep {_stamp(next_full)}")  # fmt: skip
            while until is None or now < until:
                fast = bool(self.pack.beat.fast_lane)
                due = min(next_full, next_fast) if fast else next_full
                if due > now:
                    wake = min(due, until, now + MAX_SLEEP) if until else min(due, now + MAX_SLEEP)
                    self._sleep((wake - now).total_seconds())
                    now = self._clock()
                    continue
                lane = "full" if now >= next_full else "fast"
                self._run_sweep(lane, now)
                now = self._clock()
                if lane == "full":
                    next_full = self._full_after(now)
                next_fast = self._outside_quiet(now + self._every)

    def _run_sweep(self, lane: str, now: datetime) -> None:
        try:
            report = self._sweep(self.pack, self.home, self.models, now, lane=lane)
        except Exception as exc:  # keep the timetable going; the next sweep tries again
            self._log(f"{_stamp(now)} {lane} sweep failed: {exc}")
            return
        ready = f"{report.ready} ready to write, " if report.ready else ""
        self._log(f"{_stamp(now)} {lane}: {report.candidates} candidate(s), {report.queued} "
                  f"queued, {ready}{report.published} published alone, {report.blocked} blocked, "
                  f"{report.skipped} skipped")  # fmt: skip
        for line in [*report.lines, *(f"error: {e}" for e in report.errors)]:
            self._log(f"  {line}")


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%d %H:%MZ")
