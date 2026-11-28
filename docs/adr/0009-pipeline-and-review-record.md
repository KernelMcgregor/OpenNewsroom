# 9. The pipeline queues every story, and the file records the verifier's report

Date: 2026-11-25

## Status
Accepted. Where it says only a person approves, ADR 0022 adds the publish gate for beats that turn it on. Where it says the story file is the source of truth, ADR 0033 makes it the story's row: the review is recorded there.

## Context
ADR 0008 says a person approves every story while the verifier is v1. The story file is the source of truth (CLAUDE.md), yet the verifier's story-wide findings (a fabricated quote in the body that no claim covers, say) had nowhere to live in it: claims could all read `pass` on a blocked story.

## Decision
- `newsroom_core.pipeline.Pipeline` takes one candidate from desk to queue and always writes `status: queued`. Only a human action moves a story to `approved` or `published`; the beat's `approval` mode isn't read while the verifier is v1.
- Story files gain an optional `review` block: `outcome` (`pass`, or `block` when the writer's two revisions didn't fix it), `problems`, and `needs_human` (why a person must approve). It is an optional, additive field, so `schema_version` stays 1 (ADR 0003).
- Every transition is logged in `story_events`, including sub-steps the spec's status list doesn't name (`fixable`, `revised`). A failure mid-run ends the chain with `rejected` and leaves no story file without its ledger row.
- A story a person rejects stops counting as coverage, so its evidence is free again (the queue's reject action sets `rejected`; until then a blocked story still counts, so the same bad candidate isn't retried every sweep). File, ledger row and `queued` event are written together: if one fails, the others are undone.

## Consequences
- A reviewer reading only the file sees why a story was blocked.
- Publishers must render from approved files only; the `review` block is for the newsroom, and publishers may leave it out of public output or show it as "How we verified this".
