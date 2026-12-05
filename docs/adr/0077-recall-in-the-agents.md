# 77. Recall in the agents: the desk, the writer and the consistency judge

Date: 2026-12-04

## Status
Accepted. Step 10 of `docs/memory.md`'s build order (epic #152). Built: related stories in the desk's coverage (#233); the followed story's dated claims for the writer (#234); related claims through Recall for the consistency judge (#235); the outline-gap step across the database and memory (#153). Next: assignments searching memory first (#154): memory in the pitch (#288) and the databases in the pitch (#289), both in ADR 0023's amendments.

## Context
`docs/memory.md` Part 2, Who gets what:
- **Desk:** past stories on the same entities, plus near neighbours from meaning search. Vectors never assign threads; threads stay in code (ADR 0013).

Until now the desk's coverage was our stories on the candidate's exact entities (`Pipeline._coverage`), newest first, at most ten. A story we ran under other names (an alias the beat pack doesn't list, an event recorded as another entity) was invisible to it, so the same news could be pitched twice.

## Decision: related stories in the desk's coverage (#233)
- **Coverage:** the desk's coverage is our stories on the candidate's entities, as before, plus up to five **related** stories from Recall (ADR 0075). They're found by searching with the candidate's own words (each evidence item's title and opening, at most 600 characters).
  - Recall is restricted to this beat's stories that aren't already coverage, and kept with copy (queued, approved or published).
  - A story counts as related only if it's near in meaning, or shares at least three of the candidate's words. A mature beat shares single words ("council", "budget") everywhere, and one common word never makes two stories the same thing.
  - A story the verifier blocked isn't shown to the desk as one we ran. Its evidence still counts as reported, as for same-entity stories, so the same bad candidate isn't retried.
  - The fast lane searches by keyword only, so no query waits on an embedding provider there. Once meaning fails in a sweep, Recall leaves it out for the rest of that sweep: one wait, never one per candidate. The search uses the sweep's own time, never the clock.
  - Shared words are counted over the whole candidate and the story's headline, dek and opening. The keyword search takes up to 64 of a query's words (it was 32), so a candidate's 600 characters fit.
  - The search is by keyword always, and by meaning too when an embedding model is set (ADR 0076). A query waits only a search's five seconds for its vector.
- **Related stories are context, never a thread:**
  - `Coverage.nearby` marks them (in the eval cases too), and the desk sees each as "a related story of ours: it names other people or events".
  - The desk's schema allows `follows` only on stories about the same entities, so a related story is never followed.
  - Threads come from same-entity stories only, so vectors never assign threads (ADR 0013).
  - The evidence a related story cited counts as already reported, so it can't be the evidence for a new story.
- **Assignments** (ADR 0023): a decision handed in by a person still checks what's reported, so evidence a related story already cited can't be an assignment's either; and it can't follow a related story either.
- **The writer's coverage** stays our stories on the same entities, plus the story it follows. Related stories were the desk's context; what the writer gets from memory is #234.
- **The desk prompt** gains one rule: if a related story already reported this same news under other names, skip it as covered. Otherwise ignore it: never follow it, and never let it make news look old.
- **Eval:** two new desk cases:
  - a related story that's the same news under another entity (skip);
  - a related story that reads alike but is other news (pitch).

  The baseline was 14/14 on the existing cases (prompt ce8a8d69584c); after the change, 16/16 with the two new ones (prompt 4398b5ed91bf), in `evals/results/desk.jsonl`.

## Decision: the followed story's dated claims for the writer (#234)
- **Context:** `docs/memory.md`: "Writer: the followed story's key claims with their dates, not just its headline. A quote is never reused from our own past copy, only from the evidence it was checked against." Until now the writer saw only each earlier story's headline and date.
- **What the writer gets:** the story a follow-up follows comes with what it reported that's still current, at most eight claims, each with the date it was true as of.
  - Only the story's checked claims (verdict pass), taken claim by claim. One the facts ledger holds (ADR 0074) is kept only while current: never one a newer fact replaced, never a retracted one, never an opinion. It's dated by when it was true, and a statement by when it was said.
  - One the ledger doesn't hold (the story went out before the ledger, or isn't out yet) is dated by when the story was written.
  - Only this beat's story brings its claims: another beat's story is still followed by its headline, as before, with no claims.
  - The first eight current claims in the story's own order (its lede first): a long story's later claims are left out, by choice, since the lede carries the news.
  - The block is marked "What it reported, each as of its date (background, never a source)".
- **Never our own quotes:** every span the verifier would read as a quote (any quote marks, across lines, and blockquotes, found by its own `quote_spans`) is taken out of those claims, and out of every earlier story's headline, in code (`[a quote]`) before the writer sees them. Overlapping spans (a quote inside a blockquote) come out whole. A quote is only ever from the evidence it was checked against, and the verifier still blocks any quote that isn't.
- **The writer prompt** gains one rule: use the dated claims to tell what's new and what changed since, never as a source. No claim may cite our story, and nothing is quoted from it.
- **Eval:** a new writer case, `follow-up-dated-claims`. The followed story said the vote was March 5 and carried a quote. The new evidence says March 12. The draft must lead with March 12, cite the evidence, and never carry that quote. The writer's schema never lets a claim cite one of our stories anyway (a coverage id isn't material), and `via_excludes` checks it again. Writer eval: 7/7 before (prompt ac46b665abac), 8/8 after (b34cb9bb994a), in `evals/results/writer.jsonl`.

## Decision: related claims for the consistency judge (#235)
- **Context:** `docs/memory.md`: "Consistency judge: uses recall, so it sees related claims even when they name different entities, and never sees superseded or retracted ones as current." Until now its past claims were our published stories on the candidate's exact entities (ADR 0018), filtered by the facts ledger (ADR 0074).
- **What it sees now:** those same-entity claims, plus up to ten related claims through Recall.
  - Related claims are facts this beat published, found with the candidate's own words, even when they name other entities.
  - **Only what's really about the same thing:** near in meaning, or sharing at least three of the candidate's words. One common word ("vote", "council") never brings a claim to the judge, as for the desk's related stories. A loose match there would ask the approver about a correction to an unrelated story.
  - **Current only:** Recall leaves out a fact a newer one replaced, and a retracted one isn't in memory at all. Each is checked again against the ledger.
  - Only from stories that went out and that an agent wrote: a person's claims never count as checked (ADR 0046).
  - This beat's only, as for the desk.
  - Each claim is passed once, by the same `story#position` id.
  - The claims on the same entities come first. Related claims only take the room they leave within the cap of 40, so a precise match is never dropped for a loose one.
- **The judge's prompt** doesn't change. Two new consistency cases:
  - a past claim sharing a word but about another matter must be silent;
  - a claim filed under another entity about the same vote that contradicts must be flagged.

  Consistency eval: 9/9 (prompt cd656a7f3dbb), in `evals/results/consistency.jsonl`. A typical claim now has up to ten more passages to judge; the cap of 40 keeps the worst case as it was.

## Decision: the outline's needs asked of memory too (#153)
- **Context:** `docs/memory.md` step 10: "the outline-gap step is generalised: the gaps router sends each need to the database or to recall". Until now (ADR 0071) a need no database answered was an open question, which the outline left out.
- **Order:** each need is asked of the beat's databases first, as before: a database answer is read again at publish time, and memory's is only what a source said then. A need they don't answer goes to Recall. Without a database, memory alone answers. At most six needs are asked, as before.
- **What memory gives:** evidence this beat kept before the story (fetched before the story's own newest item, so never another item from the same sweep), at most two items a need, found with the need's own words:
  - only what's really about it: near in meaning, or sharing at least three of the need's words (the same rule as related stories and claims);
  - never a web search result or a low-trust post (leads, never sources, ADRs 0015, 0030), never another beat's item, never evidence the story already has, and each item once across needs.
  - Only evidence, never our stories, notes or facts: a claim may cite only what the verifier can check it against, and our own copy is never a source (#234).
- **Material, labelled:** what memory found joins the story's evidence, for the outline (redone once, as for database answers), the writer and the verifier. It's labelled "from our memory" with its date, so the outline and writer tell it's older background. The verifier checks a claim citing it like any other, and a quote from it must match it exactly.
  - It never makes the story better sourced. The sourcing rule (ADR 0026) is decided before research, on the desk's evidence alone. And the verifier never counts it as a claim's source for the sourcing rule, nor toward backing the story (ADR 0022). Even a high-trust item from memory is what was said before, never a present fact on its own (facts about the present come from fact sources), so a claim only memory supports goes to a person, and a story with one is never backed. It may still support a claim alongside today's sources, but a story on one post plus a remembered article from another outlet still rests on one source, so it never publishes without a person. Unlike corroboration (ADR 0030), which reports the same news, memory is background from before.
  - A story waiting to be written keeps the ids (`plan.remembered`) and writes from them again, as the beat rates them then: one it has made a lead since is dropped.
  - The `research_gaps` event records which need memory answered, and with what.
- **No prompt changes:** the label is data the writer and outline already read with each item's date. The new writer case passed on the current prompt (b34cb9bb994a, 9/9): the draft led with the new date and gave the remembered vote as "June 17, 2025, … the Metro Ledger reported". A prompt rule would change nothing the evals can see, so none was added.
- **Evals:** a writer case (`remembered-evidence`, 9/9 in `evals/results/writer.jsonl`), a recall case (an outline need finds the vote record we kept; recall 9/9), the outline eval unchanged (6/6), and pipeline tests for the order, the filters and a waiting story.
- **Not yet:** the Research panel shows memory's answers only through the event; showing the recall search behind each passage is #285.

## Consequences
- With no embedding model, related stories are found by keyword alone, which already catches the same news worded alike.
- A wrong related story costs only a sentence of context: it can't be followed, can't anchor a thread, and only removes evidence another of our stories already cited.
