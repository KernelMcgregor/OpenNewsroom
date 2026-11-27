# 16. Verifier v2, part 1: the claim judge

Date: 2026-11-27

## Status
Accepted. First part of verifier v2 (ADR 0008 lists what v1 can't check).

## Context
Verifier v1 is plain code. It can't tell what a claim without numbers means: "the mayor resigned", cited to a real high-trust post about something else, passes v1. The spec routes narrative and breaking claims to an LLM judge that "sees only the claim and the retrieved passages, never the draft", labels each passage *supports*, *contradicts* or *silent* and cites the span, and requires at least one supporting passage and no newer contradicting one.

## Decision
- **`newsroom_agents.claim_judge.ClaimJudge`** (prompt `prompts/judge-claims/`, golden cases in `evals/claims/`) makes one call per claim. That call sees only:
  - the claim;
  - the passages the claim cites: its evidence (never web search results, ADR 0015) and its data rows.

  Passages get position ids (`p1`, `p2`, …). Each comes in two blocks. `pN.about` says what it is, who published it and when; it is flattened to one line, with brackets removed and a length cap, so a feed's title can't pose as another block. `pN` holds the text. The prompt says the about line describes the source and proves nothing about what the passage says.

  The judge never sees the draft, the angle or the other claims.
- **Every label must quote the exact span it relies on, and code reads the answer strictly.** Spans are compared ignoring whitespace, case and curly apostrophes.
  - A span normally comes from the passage's text. A span from the about line counts only when the line comes from records we trust (an X post's handle and date from X; never a feed's own title or a data row's id), and only for a claim that says nothing but who posted and when. Every word of such a claim, however short, must be in the about line, apart from posting verbs, "account", the post's own month (never another) and a few function words (on, at, in, from, by, the, a, an, via). No number may remain once the post's own date is removed. About-line numbers never back a span taken from the text.
  - A support counts as silent unless all three hold:
    - its span is in the passage;
    - the span shares a number, or three real words (or all of them, and at least one, for a claim with fewer; 4+ letters, not common words like "said" or "that"), with the claim, so a name and title alone don't count;
    - the passage holds every number the claim gives. A whole date (month and day, and the year if the claim gives one) equal to the passage's recorded publish date also counts ("posted Nov. 24"), but a date never stands in for a count ("24 riders"). Numbers are matched as bare digit runs, with thousands separators removed, so "11/17" against "Nov. 17" fails; a writer should use the source's format. A false failure only sends the claim back to the writer.
  - A contradiction whose span isn't in the passage is unproven: the claim goes to a person (`needs_review`), unless proven problems already fail it.
  - A passage labelled twice or left out makes the answer unusable. A doubt is never read in the story's favour.
- **The verifier runs the judge after its code checks, only on claims those checks didn't fail.** A claim fails (`fixable`, so it goes back to the writer) when:
  - nothing it cites supports it; or
  - a contradicting passage is at least as new as its newest support. Data rows count as current. Undated evidence counts as the oldest when it supports and the newest when it contradicts.

  An unusable answer makes the claim `needs_review`. An outage or a spent model budget (`BudgetReached` is now a `ModelUnavailable`) stops the sweep: nothing is passed or judged because of it.
- **The judge can only fail claims.** It never turns a code failure into a pass, and the code checks are unchanged.
- **`run_once` gives the verifier the strong model as judge,** inside the beat's model budget. `Pipeline.open` takes it as an optional `judge`.
- **Approval re-verifies with code only, for now, because the queue has no model.** A failure found when the story was written still stands:
  - a story whose stored review is `block` stays failing at approval, its stored problems kept alongside the re-verify's, and needs `--despite-problems`;
  - each claim keeps the worse of its stored and new verdicts.

  So the story file and the event log never say a story passed that the judge failed. A retry of an approval that already overrode those problems keeps them on the record without asking for the flag again. A stored block stays until someone overrides it, even if a person has fixed the copy since.
- **A person still approves every story.** Statements the writer didn't list as claims, and who said each quote, aren't checked yet. Those come in the next parts, claim extraction and attribution. A judged story says so in `human_reasons`.

## Consequences
- A supporting data row outranks a newer contradicting news item: present-tense facts come from the fact source.
- Supporting spans aren't saved to the story file yet; showing them to the approving person is a follow-up.
- Each verify costs one strong-model call per claim, and up to three verifies per story with revisions. A live run on the example beat took about 55 seconds for one story with five claims.
- The judge can be wrong in the lenient direction: it might call a passage supporting when it isn't. Because it can only add failures, the worst case is the v1 result, which is still checked by code and approved by a person.
