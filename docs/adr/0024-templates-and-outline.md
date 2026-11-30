# 24. Story-type templates in the beat pack, and the outline step

Date: 2026-11-27

## Status
Accepted. The outline's place is superseded by ADR 0042: it's now its own step, kept with the story, and this first-field outline is the fallback when that step fails.

## Context
The spec's writing-quality section calls for story-type templates that live in the beat pack ("for breaking news, an inverted pyramid with the key fact in the first sentence; for previews, matchup stakes and data") and an outline step, in which the writer proposes a lede and structure before drafting.

## Decision
- **Templates are files in the pack: `story_types/<type>.md`,** one per story type: breaking, follow_up, preview, recap, stat_feature, brief.
  - `load_beat` reads them into `BeatPack.templates`.
  - A file named for anything else, an empty file, or a file that isn't UTF-8 is a validation problem.
  - They are the pack's own configuration, like `style.md`, so the writer takes the story type's template as instructions. It reaches the write, revise and edit calls, after the house style.
  - The city-hall pack ships all six.
- **The outline is the first field of a first draft's answer:** `outline` holds the lede and the order of the facts. The writer prompt asks for it, then for the story written to it. The outline is never kept or published.
  - It's optional in the schema, so scripted test answers needn't carry it. A live model is asked, not forced.
  - It costs no extra call.
- The second backend (LiteLLM) uses strict JSON-schema mode only for schemas that list every property as required (`strict_ok`), since the outline is optional.
- The spec's "opinion" type isn't built; a template for it is refused until it is.
- **The writer evals load each case's template** from the same pack as its style, and the cases' version hash includes the templates.

## Consequences
- Live writer evals, three runs on the final prompts and templates:
  - 4/5, readability 4.0 and line 3.6 (the preview case's line score was 2);
  - 5/5, readability 4.2 and line 4.4;
  - 5/5, readability 4.0 and line 4.0.

  That's a mean of 4.07 and 4.0, against 4.0 and 4.0 before this change. The preview case was already at the 3/3 threshold at baseline. Run-to-run noise is about ±0.4 on single cases, so the evals are a guard, not a precise measure.
- A beat owner can change how each story type reads by editing its template. Per the `edit-prompt` skill, a template change needs the writer evals run.
