# 28. Candidates group by who items are about, without chaining

Date: 2026-11-27

## Status
Accepted

## Context
The scout grouped items into candidates as connected components: two items joined when they named any entity in common, directly or through other items. With feed teasers, that mostly worked. With full articles (ADR 0025), it didn't. An article names many people in passing, and on a busy beat a few names run through everything.

The first live run after ADR 0025 read 24 articles on a sports beat and made **one** candidate naming 35 entities. The desk can pitch one story per candidate, so 23 items were lost.

Even limited to headlines, transitive grouping chained 15 of the 24 items: A-vs-B, then B-vs-C, then C-vs-D became one candidate.

## Decision
- **An item's subjects are the entities named in its opening,** its headline and lede: the first 300 characters of its text (`SUBJECT_CHARS`). An item whose opening names none of the beat's entities falls back to everything it names. Which items are on the beat is unchanged: anything that names an entity anywhere.
- **Two items link only when they share two subjects, or the only subject one of them has.** For example, "A vs B" and "A vs B at event X" link, and an item only about D joins "C vs D". But "A vs B" and "B vs C" don't link on B alone. Linked items still group transitively, through items that pass this test.
- **The candidate's `entities` are its items' subjects.** They drive the desk's coverage lookup, threads (ADR 0013), the sourcing rule's data check (ADR 0021), past claims for the consistency judge, and the story's frontmatter. So all of those follow who the story is about, not everyone it mentions in passing.
- **The candidate also carries `named`: everyone its items name.** The writer gets the beat's data rows for all of them, so someone named in passing still gets their present-day title.
- **The desk still sees each item's full text.**

## Consequences
- **On the live run's 24 items:**
  - connected components gave 1 candidate;
  - subjects with the old rule gave 6 candidates, the largest of 11 items;
  - subjects with this rule gave 14 candidates, in coherent groups: two outlets' reports of the same reconciliation, one fighter's storyline, and singles.
- **Related stories can stay apart.** Two items with one shared name and different matchups are separate candidates. The desk's dedupe against the ledger and threads (ADR 0013) still link coverage over time.
- **A single-subject item can still be a hub.** An item whose opening names only B joins every item with B among its subjects, so "B says..." headlines can link stories about B's different opponents. On the live data that gave coherent storylines, not a clump. If it does clump, the rule could be narrowed so such an item joins only when one group holds B.
- **Grouping is pairwise, quadratic in the inbox size.** That's fine for a day's inbox of hundreds of items; a larger inbox would need an index.
