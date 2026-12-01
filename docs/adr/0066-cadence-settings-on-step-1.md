# 66. The cadence settings on step 1

Date: 2026-11-30

## Status
Accepted. Step 11 of `docs/beat-settings.md`, last part. With it, step 11, and the beat-settings build order (steps 1 to 11), is done; step 12 waits for v1.0.

## Context
ADR 0065 put a beat's time zone, quiet hours and fast-lane interval in the scheduler. They could only be set in `beat.yaml`.

## Decision
- **On the profile, never inferred.** `settings.timezone`, `settings.quiet_hours` and `settings.fast_lane_minutes` join the beat profile's settings. `docs/beat-settings.md` lets settings left at their defaults be inferred from the description; these three aren't. A time zone guessed from a beat's subject ("Chicago politics") could be wrong in a way that moves every sweep, and quiet hours guessed are worse. Only the owner sets them; absent, the beat runs as before (UTC, no quiet hours, 15 minutes).
- **Checked first.** `check_settings` holds them to the pack's own checks (ADR 0065): an exact IANA time zone, a real window, and an interval only with the fast lane turned on in the same settings. A playback edit to the cadence slot drops the interval with the fast lane, and the playback and `beat.yaml` give an interval only when the fast lane is on. `generate.py` writes them into `beat.yaml` only when set.
- **Said back.** The playback has a cadence line: "Sweeps follow Europe/London time; none run from 23:00 to 07:00; the fast lane checks every 5 minutes."
- **Step 1.** In Cadence: how often the fast lane checks (shown only with the fast lane on), the time zone as a name with a button for this computer's own, and quiet hours as a toggle opening two times (23:00 to 07:00 to start with).
- **Grouped under Cadence.** The spec's table puts the fast lane under Breaking; the form keeps it, and its interval, with the other timing settings under Cadence, where the fast lane already was (ADR 0052).
- **The CLI.** `--timezone`, `--quiet 23:00-07:00` and `--fast-lane-every {5,15,30}`.

## Consequences
- The probe never asks about the time zone. An owner who leaves it gets UTC, said plainly in the playback.
