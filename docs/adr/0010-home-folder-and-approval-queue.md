# 10. The home folder and the approval queue

Date: 2026-11-25

## Status
Accepted. Where it says only a person approves, ADR 0022 adds the publish gate for beats that turn it on. Since ADR 0033 the story's row is the source of truth; `stories/` holds exports of live stories.

## Context
Every command needs the same database, story files and site output, and ADR 0004 left the default SQLite path relative to wherever a command started. ADR 0008 and 0009 say only a person moves a story past `queued`, so the queue is where approval happens, and the spec asks for freshness at publish time.

## Decision
- **Home folder.** A newsroom lives in one folder: `newsroom.db`, `stories/` and `site/`. It's `--home`, else `NEWSROOM_HOME`, else `./newsroom-data` (gitignored). `DATABASE_URL` still puts the database elsewhere.
- **Queue** (`newsroom_core.queue`, `newsroom queue list | show | approve | reject`):
  - `approve` re-runs the verifier with data read now and the evidence the story cites. If it no longer passes, approval is refused with the problems, unless the person passes `--despite-problems`, which is recorded with their name. Only then is the story `approved`, its `review` and claim verdicts refreshed, and it is published to each publisher the beat lists that exists; the story becomes `published` and its `channels` record where.
  - The evidence re-checked is the story's `sources`, and the pipeline always lists the evidence any quote comes from there, so approval checks exactly what the reader sees cited.
  - Each publish is logged the moment it succeeds, before the story file is updated, so a live page is never unrecorded; a failed final save is logged too. A story left `approved` with a failed channel can be approved again: it is re-checked and only the missing channels publish. The CLI exits 1 when a channel failed.
  - `reject` sets `rejected`, which frees the story's evidence for future candidates (ADR 0009).
  - Every decision is an event with who made it; an override is recorded only when it was needed. Story paths in events are relative to the home's `stories/`, so a home folder can move.
  - Two people approving the same story at once isn't guarded against yet; the API and worker will need a lock.
- **Publishers** render from the story file and never change it; `site_markdown` refuses anything not approved, leaves internal fields out of the public page, and never overwrites another story's page (a same-day, same-headline story gets a `-2` suffix). Channel URLs are absolute (`NEWSROOM_SITE_URL`), or omitted.

## Consequences
- The CLI, and later the API and worker, share one place for a newsroom's state.
- A story approved yesterday can't publish today's stale title: approval checks again.
