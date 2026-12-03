# 73. Evidence trust is kept per beat, not per URL

Date: 2026-12-04

## Status
Accepted. Fixes issue #22, the prerequisite of `docs/memory.md` step 8 (the Recall service), whose "one memory, filtered by beat" rule needs each beat's own rating of a source.

## Context
The evidence store keeps every fetched post and page once per URL (ADR 0012). It also kept one `trust` per URL: the first beat to store an item decided its trust for every beat, and the ledger refused a story recording any other. The scout, the desk, the writer and the verifier all read that stored value (the verifier passes a claim alone only on high trust). So when two beats in one home rated the same handle or outlet differently, the first beat's rating decided verification for the second; and a change to a beat's `sources.yaml` never applied to an item already stored.

## Decision
- **A beat's rating of each item** is kept in `beat_evidence` (beat, evidence id, trust; migration 0023). The item's text stays shared: one fetch, kept once. `evidence.trust` stays as the first rating stored, read by a beat that never rated the item.
- **One accessor:** an `EvidenceStore` bound to a beat (`EvidenceStore(engine, beat=…)`, or `store.for_beat(beat)`) records that beat's rating when it adds an item, its newest (a change to the beat's sources applies to its next read), and reads that rating in `get`, `recent_articles` and `by_url`. Every reader that serves a beat is bound to it: the sweep's store (so the scout, the inbox and corroboration), the pipeline (`Pipeline.open`), assignments, the queue's approval re-check, a person's draft's quote check and the desk API's story page.
- **The ledger** still never lets a stored item's URL or kind change, but no longer refuses a story whose source trust differs from the first rating: a story records the trust its beat gave the source when it was written. Saving a story records that as its beat's rating when the beat never rated it.
- **Backfill:** each beat's existing stories' sources, then its inbox, take the rating they were read with.

## Consequences
- The verifier's rules are unchanged; only which rating it's given differs when beats disagree. No prompt or eval changes.
- A probe's examples (no beat yet) read the first rating, as before.
- Recall (step 8) can now keep each result's trust from its beat of origin, and refuse cross-beat items as corroboration unless the receiving beat trusts the source too.
