# 12. An in-process scheduler, an X cursor and a per-beat inbox

Date: 2026-11-26

## Status
Accepted; partly superseded by ADR 0065 (time zone, quiet hours, fast-lane interval).

## Context
The spec runs a full sweep on the beat's cron `schedule` plus a 15-minute fast lane on the watchlist, and named APScheduler for it. The daily budgets (ADR 0011) check today's spend and then record it, which is only safe if one process sweeps a beat at a time. X bills every post read, so a sweep should not re-read what an earlier sweep already read. And a candidate should go to the desk once, not once per sweep that happens to read its posts.

## Decision
- `newsroom run <beat>` (without `--once`) runs `newsroom_core.scheduler.Scheduler`: a plain loop in one process. A full sweep runs at each cron time; with `fast_lane: true` a sweep also runs 15 minutes after the last one ended. Sweeps never overlap, and a full sweep due at the same time as the fast lane wins.
- No APScheduler: a single sequential loop is all this needs, and owning it keeps it testable with a fake clock. `newsroom_core.cron` reads standard five-field cron (numbers, ranges, steps, lists; day of week 0-7; either day field matching when both are set), in UTC. `beat validate` reports a bad schedule.
- A lock file per beat (`<home>/locks/<beat>.lock`, an OS file lock released when the process ends) stops a second scheduler or a `newsroom run --once` from sweeping the same beat at once.
- **What to write about: the inbox.** Each beat has an inbox (`inbox` table, keyed by beat and evidence id, since the evidence store is shared by every beat in a home). The scout adds what it reads, and builds candidates from everything in the inbox the desk hasn't decided on, added in the last day. Evidence leaves the inbox once a candidate built from it has been through the pipeline (queued, blocked or skipped), or after it has failed three times, so one bad candidate can't spend the model budget sweep after sweep. A backend outage (`ModelUnavailable`: a timeout, the CLI missing, the provider down) isn't the candidate's fault: it ends the sweep like a spent budget and counts against nothing. Evidence the desk has decided on in the last day comes back as context in a new candidate about the same entities, so a later post can corroborate one the desk skipped; on its own it never makes a candidate. Candidates left over by the daily cap or a model budget that ran out mid-sweep stay in the inbox for the next sweep. Evidence still undecided after a day is dropped from the inbox, and the sweep reports how much. Reading a source twice never makes a second candidate.
- **What to read: the X cursor.** X costs money per post; feeds are free. X is read from the start of the last sweep that read live X in full (no error, no budget warning), less a minute for posts X indexes late, and never more than a day back (the run says so when it cuts an older cursor short). Only such a sweep moves the cursor, and only when it read from at or before it, so `newsroom run --once --hours 1` or an `--offline` run can't skip posts the scheduler hasn't read. A failing feed doesn't hold the cursor. Feeds are read over the last day every time.
- The daily story cap counts only the beat's own stories. When the model budget or the cap is already spent, a sweep reads nothing, so no X reads are paid for.
- Every sweep is logged in a `sweeps` table (migration 0005, which also adds `inbox`).

## Consequences
- Both lanes run the same layer-1 sweep for now. The full sweep is where agentic expansion (web search, layer 2) will go.
- The schedule is in UTC; a beat time zone can come later. (Partly superseded by ADR 0065: the schedule is read in the beat's `timezone`, the fast lane runs every `fast_lane_minutes`, and quiet hours hold sweeps.)
- Hosting more than one beat means one `newsroom run` process per beat.
- GitHub Actions cron (spec: an option for zero-infra users) can call `newsroom run <beat> --once` (without `--hours` it reads from the cursor), as long as the home folder persists between runs.
- X recent search has no end time set, so a post made during a sweep can be read (and paid for) again by the next one, together with the one-minute overlap. The inbox keeps it from becoming a second candidate.
- A desk-skipped candidate isn't reconsidered when new evidence about the same entities arrives; the new evidence makes its own candidate, and the desk sees the ledger's coverage.
