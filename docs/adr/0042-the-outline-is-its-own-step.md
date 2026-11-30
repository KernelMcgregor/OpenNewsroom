# 42. The outline is its own step, kept with the story

Date: 2026-11-29

## Status
Accepted. Step 2 of `docs/beat-settings.md`, second half; the first half is ADR 0041 (research notes). Supersedes ADR 0024's "the outline is the first field of a first draft's answer ... never kept" whenever the outline step runs; the rest of ADR 0024 (templates) stands.

## Context
The outline was the first field of the writer's answer: it guided the draft and was thrown away. `docs/beat-settings.md` makes it a stored step, so a person can see what a story will be written from (the Research panel, step 3), and so the pipeline has a place to stop when auto-write is off (step 4).

## Decision
- **A new model task, `outline`** (`prompts/outline/`, strong model), after the research notes and before the writer. It gets the angle, the notes and the material, all as untrusted data blocks, plus the story type's template, and returns the lede and up to eight points in order. The schema holds every point to at least one of the story's own evidence or record ids; it can't cite the notes or our earlier stories. A quote it plans must appear exactly (`quotes.quote_in`) in an item the point cites, or, in the lede, in any of the story's evidence; otherwise the outline is unusable and the fallback below runs. Records hold no words to quote, so a point citing only records can't carry a quote; this is stricter than the verifier on purpose, since the outline is shown to a person as what the story is written from. No tools.
- **The writer drafts from it.** The brief carries the rendered notes and outline, and the writer gets them as data blocks (`notes`, `outline`), never as instructions and never citable. With an outline, the writer's answer no longer has its own outline field. The writer prompt says to open with the outline's lede and keep its order, leaving out any point the evidence doesn't support; it still cites the evidence and records themselves. The same edit drops the prompt's stale "the newsroom adds its AI disclosure itself" (ADR 0038).
- **Kept beside the notes.** `story_research` gains an `outline` column and its `notes` become optional (migration 0011). A story keeps whichever it has.
- **The old path stays as the fallback.** If the outline step gives an unusable answer, it's logged (`outline_skipped`) and the writer outlines in its own answer, as under ADR 0024. A stored outline logs `outlined` after `noted`. A failed save of either is logged (`research_not_saved`, replacing ADR 0041's `notes_skipped` for that case) and never costs the story. A brief with no material skips the step (`outline_skipped`).
- **Revisions don't get them.** `revise` and `edit` fix only the flagged sentences of a draft already written to the outline, so they get the draft and the material, as before.
- **Sweeps and assignments** pass the strong model for the outline, inside the beat's model budget.

## Evals
- `python -m newsroom_agents.evals outline`, new: on the writer's first-draft briefs, after research notes as the pipeline runs them. The lede carries what the case's lede must (`lede_contains`), and nothing the case keeps out of the story (injected text) is planned.
- `python -m newsroom_agents.evals writer` now runs the first drafts as the pipeline does: notes on the small model, the outline on the strong one, then the writer. The baseline before this change (writer prompt `73a43759ea7b`, inline outline) was 6 of 6, readability 4.17, line 4.17. With the outline step, the first outline prompt (`599ada53c84c`) passed 6 of 6 but fell to readability 3.83 (line 4.17): the judge flagged repetition, as the writer covered points that restated the lede. The outline prompt now says every point adds something new and only what serves the angle is planned; on `6f46a265a05b`, with writer prompt `ac46b665abac`, three runs: 6 of 6 each, readability 4.17, 3.83 and 4.17 (mean 4.06), line 4.33, 4.5 and 4.33 (mean 4.39). The baseline prompt's five recorded runs average readability 4.13 (4.0 to 4.33) and line 4.03. The outline eval: 5 of 5, except one run of `council-vote-preview` that errored, most likely the quote check rejecting a bent quote, which the pipeline answers with the fallback.

## Consequences
- One more strong-model call per story; the writer's own answer gets shorter.
- The outline a person sees is the one the story was written from.
