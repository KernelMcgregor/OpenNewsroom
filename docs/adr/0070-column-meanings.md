# 70. Column meanings: a connection's data dictionary

Date: 2026-12-02

## Status
Accepted. Step 4 of `docs/memory.md`'s build order. Built so far: the dictionary itself, its rules, storage, export and import, and the CLI. Drafting meanings with a model (`newsroom connect describe`, with its prompt and eval), and editing them on the connection's page, come in later PRs that amend this ADR.

## Context
A database answers a claim only as well as the agent understands its columns: two unnamed date columns, a code with no legend, a table of predictions read as facts. ClaimDB found most models below 55% with a bare SQL tool; the spec's answer is a semantic layer the owner reviews (docs/memory.md, "Column meanings" and "Table kinds"), and only confirmed meanings back a published verdict.

## Decision
- **The contract** is `dictionary.schema.json`: per table a description, a kind (records, log, changing state, model output) and a state; per column a meaning, unit, what an empty value means, and a state. A flag says why an entry is ambiguous ("two date columns, not sure which"), and a suggestion holds a redraft of a confirmed entry. Meanings only: never a value from the database.
- **Two states, like the probe's slots.** *Inferred* (drafted, or dropped back after a schema change; shown dotted) and *confirmed* (the owner's). Only confirmed meanings back a published verdict; a claim resting on an inferred one goes to a person (step 5).
- **The rules** (`newsroom_connectors.dictionary`, pure functions):
  - The owner's edit is confirmed, and clears the flag and any suggestion. Confirming needs something to confirm: an empty meaning confirmed would read as reviewed.
  - A draft fills and replaces inferred meanings, flags and all. **A confirmed meaning is never overwritten**: a different draft of it is kept beside it as a suggestion, which the owner accepts (confirmed) or dismisses.
  - **A schema change** drops the meanings of retyped or changed columns, and of changed tables, back to inferred, flagged "the schema changed: check this still holds", keeping the text as a starting point. Meanings of columns and tables that are gone are forgotten: a rename is a removal and an addition (ADR 0069), so nothing carries over to the new name unasked.
  - What waits for review is listed flagged first, then suggestions, then inferred meanings.
  - Names match as the database matches them: without case on SQLite.
- **The database row is the working copy; a file is its export** (table `connection_dictionaries`, migration 0019). Every save is a new version and names the version it was made from: a save from an older read is refused, never overwritten (the check and the write are one statement). Each save is exported atomically to `<home>/connections/<name>/dictionary.yaml`, YAML to match beat packs, to review in git; `newsroom connect meanings NAME --import FILE` reads one back, states as it says, every name checked against the structure. The file lives with the connection in the home, not in a beat pack: a connection belongs to the newsroom and is shared by beats from any pack (this settles the spec's open question). Removing a connection forgets its dictionary; its file stays, and is read only if asked.
- **The CLI**: `newsroom connect meanings NAME` (each meaning, `·` inferred or `✓` confirmed, with flags, suggestions and what waits for review), `connect meaning NAME TARGET --meaning … [--unit …] [--null-means …]` for a column or `--description … --kind …` for a table, `connect confirm NAME TARGET`, and `connect suggestion NAME TARGET accept|dismiss`. A target is `table` or `table.column` (`schema.table.column` on Postgres).

## Consequences
- Meanings can be written by hand now; drafting them comes with `connect describe`, which only sends usable columns and their samples to the owner's own model, as delimited untrusted data (ADR 0069).
- Step 5 reads a column's state to decide whether a database answer can back a verdict alone.
