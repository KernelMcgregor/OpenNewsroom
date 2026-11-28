# 27. The sourcing rule counts what the claim judge found supporting

Date: 2026-11-27

## Status
Accepted

## Context
The news-sourcing rule asks for one high-trust source or two independent ones per claim (ADR 0008). Verifier v1 applies it in code to every source a claim *cites*. The claim judge (ADR 0016) then says which cited passages actually support the claim, but the rule was never applied again to that answer.

So a claim that one medium-trust outlet states could cite a second outlet that only mentions the same person, and it passed as two independent sources. The story-level `backed` check (ADR 0022) already counted only supporting sources, but each claim's verdict did not. With every claim padded this way, a story of single-source claims could look backed and fully checked, and the publish gate could release it.

This came up when the writer prompt was changed to cite every outlet that states a fact.

## Decision
- **After the claim judge passes a claim, the sourcing rule runs again on the sources the judge found supporting it** (`supported_by`, without web search results).
  - If those sources are not one high-trust source or two independent ones, the claim becomes `needs_review`, with the same problem as v1: "one source, not high trust: a person must confirm it".
  - It stays a sourcing doubt, not a failure, because the fact may be true; a person decides.
- **A low-trust post never counts as an independent source,** neither in the rule nor in the story's `backed` check. It is a lead (the spec's "tweets are leads, not facts"; ADR 0026): a stranger echoing an outlet's sentence doesn't make it two sources. A high-trust source still suffices alone.
- **A claim backed only by the beat's data** (no supporting evidence) is unaffected, as in v1.
- **Tests:**
  - a padded claim gets the same verdict as an honest single citation;
  - a low-trust echo isn't a second source;
  - with an extractor answer covering the copy, the padded story would publish alone without the fix (checked by disabling it);
  - a fact both outlets state passes, with both in `supported_by`;
  - padding never makes a story `auto_publishable`.
- **Claims eval:** a new case, `padded-citation`, checks that the live judge finds the padding outlet silent. The run gave 17/17.

## Consequences
- Padding can't make a claim look better sourced than it is. A citation counts only if the judge finds it states the fact, so the writer can be asked to cite every outlet that does.
- Data rows and evidence still meet as in v1. A claim citing a data row and one medium-trust outlet that supports it is `needs_review`, as before. Padding a row-backed claim with silent outlets never lifts it above what the row alone gives.
- **Known gap:** an owner is the evidence's `source`, or else its URL's host. One outlet stored once with a source name and once without can count as two. Normalising owners is a follow-up (done in ADR 0030: owners are websites).
- Without a claim judge, v1's citation-based rule is all there is. That's unchanged: without a judge nothing is `backed`, so the gate never publishes alone.
