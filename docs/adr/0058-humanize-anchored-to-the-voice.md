# 58. Humanize anchored to the beat's voice

Date: 2026-11-30

## Status
Accepted. Step 9 of `docs/beat-settings.md`, fifth part: humanize (ADR 0049) gets a custom voice's fingerprint (ADR 0054). The paste field on step 1 follows in its own change.

## Context
Humanize rewrites flagged drafts "in the beat's voice", but all it had was the house style's words. A beat with a custom voice also has its fingerprint: the samples' sentence rhythm, punctuation habits and connectors, measured in code. The spec says humanize anchors to it, as the fork it's adapted from (adelaidasofia/humanizer) anchors its rewrites to a writer's fingerprint.

## Decision
- **The fingerprint as a profile.** `fingerprint.profile` writes it as a short block the fork's way: average sentence length and spread, a ceiling of 1.5 times the 75th percentile, paragraph length, commas per sentence, dashes ("none: add no dashes" when the samples use none), other punctuation, and the connectors and paragraph openers the samples lean on. Numbers and function words only, never sample text.
- **Given as data.** Humanize gets it in an `Untrusted("fingerprint")` block when the beat has one; the request says to match it, and the system prompt says how: sentence length near it and under its ceiling, its punctuation, its connectors and openings. It never changes what a sentence says and never outranks the quote, claim and length rules. Beats without a custom voice get no fingerprint block; only the prompt's text changed for them, and the eval runs cover it.
- **Held in code.** A rewrite that loses more than 10 points of the fingerprint score against the draft (`humanize.drift`) is thrown away like any rewrite that fails the guard, and the draft goes on unchanged. The model can't move a story away from the owner's voice in the name of humanizing it. Ten points is a heuristic (the score is one, ADR 0054): about the gap between runs of the same rewrite in the evals, so noise alone doesn't throw a good rewrite away.
- **In the pipeline.** The beat's fingerprint (`BeatPack.voice`) goes to humanize; the `humanized` event records the voice score before and after.
- **Evals.** A humanize case may give voice samples; its rewrite must score at least as close to their fingerprint as the draft did. That bar is stricter than the drift guard on purpose: in production a small loss is tolerated rather than lose a rewrite that took the tells out; in the evals, the prompt has to show it moves toward the voice. Two new cases pull in opposite directions, a short punchy voice given a winding draft and a measured explanatory voice given a choppy one, so a rewrite that only got plainer could fail one of them.

**What the evals showed.** On the final prompt, all five humanize cases passed in five runs, and both voice cases ended closer to their samples every time: the short voice from 17-19 to between 42 and 81, the measured voice from 38 to between 41 and 51. One comparison run without the fingerprint moved them to 44 and 44. So the anchor sometimes pulls the short voice much closer than a plain rewrite does (76, 81), often lands about level with it, and on the measured voice makes no clear difference: humanize moves that draft toward its samples anyway. The firm part is the drift guard in code; the prompt's anchor is a nudge, kept because it costs nothing and helps some of the time.

## Consequences
- No extra model call: the fingerprint rides in the call humanize already makes.
- The fingerprint score is a heuristic (ADR 0054). It gates only humanize's own rewrite, never publishing.
