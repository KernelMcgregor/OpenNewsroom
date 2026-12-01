# 65. Time zone, quiet hours and the fast-lane interval

Date: 2026-11-30

## Status
Accepted. Step 11 of `docs/beat-settings.md`, second part: the cadence in the scheduler. The settings on step 1 follow in their own change.

## Context
A beat's cron schedule was read in UTC (ADR 0012), the fast lane ran every 15 minutes, and sweeps ran at any hour. The spec adds a time zone (so "9 a.m." means the owner's 9 a.m.), quiet hours (no sweeps overnight, say), and a fast-lane interval of 5, 15 or 30 minutes.

## Decision
- **`beat.yaml`:** `timezone` (an IANA name, UTC by default), `quiet_hours` (`start` and `end`, `HH:MM`, in the beat's time zone, may cross midnight), and `fast_lane_minutes` (5, 15 by default, or 30). The pack checks reject an unknown time zone, a bad or empty window, and any other interval.
- **The time zone.** `Cron.next_after` takes the beat's zone: run times are wall-clock times there, returned in UTC. On a clock change, a time that doesn't exist that day is skipped (01:30 on the spring-forward night doesn't run), and a time that happens twice runs once, the first time. Standard library only (`zoneinfo`).
- **Quiet hours.** `newsroom_core.cadence.QuietHours`: a time inside the window becomes the window's end, the next morning if the window crosses midnight. The end is the first instant after the due time when the beat's clock reads it: on the night clocks go back, the second pass of a repeated hour if the first has gone; on the night they go forward, the jump itself if the end time is skipped. The scheduler applies it to every next full and fast-lane sweep, so nothing runs inside the window and one that fell due there runs at its end. A manual `newsroom run --once` is the owner's own choice and isn't held.
- **The fast-lane interval.** The scheduler waits `fast_lane_minutes` after a sweep ends before the next fast-lane sweep (15 when unset, as before).

## Consequences
- A beat with none of these set runs exactly as before.
- "Runs once" and "skipped" are literal. A schedule every 15 minutes runs no full sweep in the repeated hour the night clocks go back (its times there have already run once), and a daily 02:30 sweep in a zone that skips 02:00-03:00 doesn't run that night (cron implementations that run it right after the jump differ).
- Time zone names must be IANA names exactly, case and all: "utc" or "europe/london" are refused, so a pack that checks on one machine checks on every machine.
- A shorter interval spends more X reads, inside the beat's daily budget; the budget still decides.
