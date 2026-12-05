# 34. Beats live in the database

Date: 2026-11-28

## Status
Accepted. Amends ADR 0005 (where a pack's files live once imported) and the spec's Beat packs section.

## Context
A beat was a folder of YAML and markdown under `beats/`, found by name and read on every run. The owner wants the newsroom used from its web desk, where a beat is made with "Add a beat" (the beat probe, `docs/beat-probe.md`) and changed in settings, with the database as the one source of truth, as stories became in ADR 0033. Packs are still how beats are shared on GitHub.

## Decision
- **A beat is a row in the `beats` table**: its slug, and each part of its configuration in its pack file's shape: `beat` (beat.yaml), `sources`, `entities`, `style`, `news`, `templates` (story_types, by type), plus the probe's confirmed `profile` when a probe made it and the folder it was imported from.
- **Rows and folders are held to the same rules.** The loader is split: `read_pack` reads a folder's files; `build_pack` checks any configuration (the JSON Schemas, the cron, duplicate ids and alias collisions, story-type names, paths kept inside the root) and builds the `BeatPack` the agents read. `BeatLibrary.save` stores nothing that fails.
- **Data files stay files**, in the home: `<home>/beats/<slug>/` holds the fact source's folder, recorded posts and documents, copied there on import. It is the pack's root, so the fact source and `--offline` runs read them as before.
- **Folders are import and export.** `newsroom beat import <folder> [--replace]`, `newsroom beat export <slug> <folder>`, `newsroom beat list` and `newsroom beat remove <slug>` (which keeps the beat's stories, memory and files: importing it again brings them back; #294). A newsroom starts with no beats: a folder becomes a beat only when a person imports it (the owner's decision, 2026-11-28; at first, folders in `beats/` were imported on their own). After import the folder is never read again, so a change made in the desk is never overwritten by a file.
- **A beat name resolves through the newsroom**, in the CLI (`run`, `assign`, `queue approve`) and the desk API (`/api/beats`, approve). A folder path still runs a pack folder directly, so an author can try a pack before importing it, and `newsroom beat validate` checks a folder by name or path, else the newsroom's own beat.
- **`beat.yaml` gains optional `name` and `description`**: how the desk shows the beat ("UFC", not "Ufc") and one line on what it covers. `/api/beats` returns both.

## Consequences
- The probe, and later beat settings in the desk, write rows; nothing writes YAML to the user's disk.
- The agents and the engine see the same `BeatPack` as before; only where it comes from changed.
- A pack shared on GitHub is still a folder, exported from any newsroom and imported into another.
- Evals still read the example packs as folders.
