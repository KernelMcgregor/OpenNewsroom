# 63. Research depth and sides on step 1

Date: 2026-11-30

## Status
Accepted. Step 10 of `docs/beat-settings.md`, last part. With it, step 10 is done.

## Context
`beat.yaml`'s `research.depth` and `research.perspectives` (ADR 0060) could only be set by editing the file. The spec puts every beat setting on step 1 of Add a beat (ADR 0052).

## Decision
- **Never inferred.** `settings.research_depth` (quick, standard or deep) and `settings.research_perspectives` (full_picture, lean_to_line or mostly_our_side) join the beat profile's settings, like approval and auto-write: only the owner sets them, and absent they keep their defaults (standard, full picture). `generate.py` writes them into `beat.yaml`'s `research` block only when set.
- **Said back.** The playback has a research line: what each depth does, and at Deep, which sides it looks from.
- **The desk.** Step 1 gains a Research group: how much research, as three choices with what each does; at Deep only, the sides to look from, with the reminder that someone a story makes a claim against is always asked for their response. The sides are sent only with Deep, and `check_settings` refuses sides without Deep from any caller (the API, the CLI), so a setting never sits in `beat.yaml` doing nothing.
- **Grouped under Research.** The spec's settings table puts the sides under Angle; the form shows them under Research, beside depth, because they apply only at Deep.
- **The CLI.** `newsroom beat probe --depth {quick,standard,deep} --sides {full_picture,lean_to_line,mostly_our_side}`.

## Consequences
- Every setting in `docs/beat-settings.md` that a built feature backs can now be chosen on step 1. Cadence and breaking-news settings (step 11) come with their features.
