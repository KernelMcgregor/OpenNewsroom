# 3. Story file schema, version 1

Date: 2026-11-25

## Status
Accepted. Since ADR 0033 the story's database row is the source of truth, and this file format is its export. ADR 0038 removes `ai_disclosure` (`schema_version: 2`).

## Context
The story markdown file is the source of truth, and other people's tools (static sites, webhooks, CMS plug-ins) will read it. The spec's example frontmatter left a few things open: nothing records the date that decides the file's `stories/YYYY/MM/DD/` folder, there's no way to evolve the format, the allowed values of several fields aren't listed, and a claim's `via` is a single string in one place and a list in another.

## Decision
- The contract is `packages/schema/src/newsroom_schema/schemas/story.schema.json` (JSON Schema 2020-12). Pydantic models are generated from it by `packages/schema/scripts/generate.py`, and a test fails if they drift.
- New required fields: `schema_version: 1` (bumped on any breaking change) and `created`.
- Closed value lists: claim `verdict` is `pass | fail | needs_review`; source `kind` is `x_post | article | document | video | other` (`search_result` added by ADR 0015); source `trust` is `high | medium | low`; channel `status` is `pending | published | failed`.
- `via` is always a non-empty list of fact-source rows (`data:<table>/<key>`) and/or evidence ids (`ev_…`). One claim can cite both kinds.
- Timestamps (`created`, a channel's `published_at`) are UTC, whole seconds, with a `Z` suffix: `2026-11-24T14:05:00Z`. One canonical form keeps files byte-stable.
- Ids: stories are `st_` plus a ULID (time-sortable); evidence is `ev_…`; entities are `kind/slug`, which fits any topic.
- URLs must start with `http://` or `https://`, and are stored exactly as written (no normalising), so files round-trip byte for byte.
- Unknown fields are rejected, so typos fail loudly.

## Consequences
- Every story file can be validated by any JSON Schema tool, in any language.
- Pydantic can't enforce `uniqueItems` or a pattern on datetimes, so the file loader and writer validate against the JSON Schema as well as the models.
- The schema checks shape, not meaning. The story file loader also checks that every `ev_…` id in a claim's `via` appears in `sources`. Empty `sources` and `claims` are valid (a fresh draft has none); refusing to publish a story with nothing verified is the verifier gate's job.
- Adding an optional field is a schema change plus regeneration; removing or renaming one means `schema_version: 2` and a migration note.
