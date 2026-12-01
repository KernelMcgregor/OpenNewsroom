# 5. Beat packs configure fact sources; they don't ship code

Date: 2026-11-25

## Status
Accepted. A beat without a `data_connector` gets an empty fact source (2026-11-27): no claim can cite data, so every claim rests on its sources.

## Note
Since ADR 0034 a beat is a database row; its data files are copied into `<home>/beats/<slug>/` on import, and the paths below are kept inside that folder.

Since ADR 0068, database connections (SQLite, Postgres) are built into the engine as this ADR expected, but belong to the newsroom: made once and attached to beats, never named in a beat pack. The CSV kind stays as it is (issue #117).

## Context
The spec had each beat pack ship a `connector.py`, with `beat.yaml` naming a class in it (`data_connector: connector.CouncilRecordsConnector`). The engine would import and run that code. Sharing beat packs is how the project is meant to grow, so installing someone's pack would mean running their Python with the newsroom's credentials and data.

## Decision
- `beat.yaml` names a built-in fact source and its settings: `data_connector: {kind: csv, dir: data}`. The engine owns the connector code, and every connector is read-only.
- The first kind is `csv`: each `<table>.csv` in the folder is a table with an `id` column. More kinds (SQLite file, Postgres, HTTP APIs) are added to the engine, not to packs.
- Pack paths (`sources`, `entities`, `style`, `data_connector.dir`) must stay inside the pack folder. The loader refuses anything that resolves outside it.
- If custom Python connectors are ever needed, they come as an explicit opt-in `kind: python` with a warning, decided in a new ADR.

## Consequences
- A beat pack is pure configuration and data, safe to install from anyone.
- Users whose data doesn't fit a built-in kind need a new built-in connector, contributed to `packages/connectors`.
