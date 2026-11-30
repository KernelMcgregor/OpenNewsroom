# 39. No two-week run before v0.2

Date: 2026-11-29

## Status
Accepted. Replaces the v0.1 MVP gate in the spec's roadmap ("2 weeks live, zero fabricated quotes") and slice 5's "run it on a real beat for two weeks" in `docs/build-plan.md`.

## Context
The build plan made a two-week unattended run on a real beat the MVP gate: nothing past slice 5 was to start until one beat ran end to end from the CLI for two weeks with zero fabricated quotes. Everything else in slice 5 is built (build plan, status 2026-11-27). The run never started, and the web UI and the beat probe were already being built beside it as exceptions.

The owner decided (2026-11-29) that the newsroom won't do the two-week run.

## Decision
- **The gate is gone.** v0.1 is done when slice 5's build is done, which it is. Work on the roadmap's later features, including beat settings (`docs/beat-settings.md`), follows the build plan without waiting for a run.
- **Zero fabricated quotes stays, as a guarantee, not a measurement.** The hard rules hold for every story: quotes must match stored evidence exactly, and nothing publishes without the verifier or a person. Tests prove a fabricated quote is sent back and then blocked: `tests/test_slice4_run_once.py::test_a_story_with_a_fabricated_quote_is_blocked`, `packages/core/tests/test_pipeline.py::test_a_fabricated_quote_is_revised_away` and `::test_a_quote_still_fabricated_after_two_revisions_is_blocked`, and `packages/agents/tests/test_verifier.py::test_fabricated_quote_is_fixable_and_named`. Every prompt change still needs its eval run.
- **Running a real beat is still how errors are found.** Owners run their beats as they like; anything found goes in the issue tracker. There is no fixed length or pass mark.
- **The roadmap image** (`docs/images/roadmap.png`) still reads "Gate: 2 weeks live" under v0.1; the spec's text says that gate is retired until the image is redrawn.

## Consequences
- No sustained real-world measurement of the full pipeline before more is built on it. The verifier's tests and evals carry that weight.
- Pipeline changes (beat settings' outline, research notes and humanize steps) no longer have to be weighed against a run in progress.
