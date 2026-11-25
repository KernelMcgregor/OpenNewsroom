# 6. Evidence store, offline scout and where the entity index lives

Date: 2026-11-25

## Status
Accepted

## Context
Slice 4 adds the scout and the evidence store the verifier's quote check will read. The spec says evidence is cached by URL and is untrusted, and that the scout starts from a fixture of X posts before the live X API. Separately, the per-story pipeline in `packages/core` will call the agents, so the agents can't import from core.

## Decision
- **Evidence identity and immutability.** An evidence id is `ev_` plus 16 hex characters of the URL's SHA-256. The first fetched version of a URL is the record: later fetches don't rewrite it, so a story's citation always points at what was checked. A row a story created before anything was fetched (no text) is filled in by the first fetch. Text is stripped of control characters and capped at 100k characters.
- **Offline scout.** `sources.yaml` gains `x_fixture`, a pack-relative JSON file of recorded posts (`x_posts.schema.json`). The scout reads it through the same `XSource` interface the live client will implement in slice 5.
- **Candidate grouping.** The scout groups items that share any beat entity (connected components). The desk editor splits candidates a common entity joined.
- **Entity index in memory.** `EntityIndex` moves from `packages/core` to `packages/memory`, matching the spec's "entity index" under newsroom memory, so agents use it without depending on core.
- **SQLite migrations.** Migrations run with SQLite foreign keys off (SQLite rebuilds a table to alter it) and run `PRAGMA foreign_key_check` before committing, so a migration can't leave broken references.

## Consequences
- The quote check can rely on stored text never changing under it.
- A live X client only has to implement `XSource`.
- Package dependencies are meant to run one way, core → agents → memory → schema; core starts depending on agents when the pipeline lands.
