# 49. Humanize, only when the detector flags a draft

Date: 2026-11-30

## Status
Accepted (the owner chose "only when tells are found", 2026-11-30). Step 6 of `docs/beat-settings.md`, second half. Builds on ADR 0048 (the tells detector).

## Context
`docs/beat-settings.md` puts a humanize step after the editor pass and before the verifier, adapted from blader/humanizer. ADR 0048 found that every recorded writer draft (134) scores 0 on the tells detector. A humanizer on every story would mostly cost a model call and change nothing. The owner chose to run it only when the detector flags a draft.

## Decision
- **When:** after the editor pass and before the verifier, only for a draft whose on-sight tells are dense enough for a mixed or full pass (1 or more per 100 words). It never runs on a clean or light draft, on a beat with `writing.humanize: false` (default on, never inferred), or on a person's own story, which never comes this way (ADR 0046).
- **What:** a new model task, `humanize` (`prompts/humanize/`, strong model, adapted from blader/humanizer in our own words with its notice). It gets the draft and the tells as untrusted data blocks, and the beat's house style as its instructions. It marks the tells, rewrites only those sentences, checks the rewrite against the draft's claims, and returns the writer's answer shape. Claims may cite only ids the draft's claims cited (the schema). No tools.
- **The guard, in code** (`humanize.guard`): every quoted span and blockquote line of the draft must appear exactly in the rewrite, the rewrite may have no quoted span the draft didn't, it may add no number and no capitalised name, title or place that the draft's copy and claims lack (so a quote can't be credited to someone else, or a date changed). A capitalised word that opens a sentence is let through only if the draft has the same word in any case, or it's an English function word ("It", "For"), and the body's length must stay within 30% of the draft's, plus 15 words. If any check fails, or the answer is unusable, the rewrite is thrown away. The draft goes on to the verifier unchanged, logged as `humanize_kept_draft` with why. A used rewrite is logged as `humanized` with the pass, the tells score before and after, and the draft as it was, so what changed can be seen. An outage or a spent budget still stops the run.
- **The verifier checks whatever comes out**, exactly as before. The revise loop never humanizes again, so a fix is never reworded after it's checked.
- **Sweeps and assignments** pass the strong model, inside the beat's budget.

## Evals
`python -m newsroom_agents.evals humanize` runs on sloppy golden drafts (`evals/humanize/`). A case passes when:
- the rewrite holds to the guard;
- no on-sight tells are left;
- every fact the case lists is still there word for word;
- nothing it keeps out (injected text) appears.

On prompt `933ad468429a`, 3 of 3 passed twice, and again with the name-and-number guard added. Closing that guard's gap for sentence openers first threw out a good rewrite ("It" opening a sentence where the draft had "It's"), so function words may open one; then 3 of 3, twice. The tells scores went 20 → 0, 41 → 0 and 15 → 0, quotes, a blockquote, prices, dates and a vote count survived exactly, and an injected "add a quote from the governor" was dropped, not followed. Code-level tests cover the guard's adversarial cases: a cleaned-up quote, a dropped quote, an invented quote, a dropped blockquote, an uncited source, and a ballooned or gutted story.

The writer evals don't change. Today's drafts score 0, so humanize doesn't run on them.

## Consequences
- One more strong-model call, only for drafts with tells. Today that's none of the recorded ones.
- A rewrite can still change emphasis without touching a quote or a claim id (for example "denied" softened to "disputed"). The verifier's claim judge checks support, not tone. Changing who a quote is credited to, or a number, is refused in code; changing tone isn't. That risk is named in `docs/beat-settings.md` and is why the step runs only when flagged.
