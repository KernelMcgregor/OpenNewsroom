# 73. Evidence trust is kept per beat, not per URL

Date: 2026-12-03

## Status
Accepted. Fixes issue #22, the prerequisite of `docs/memory.md` step 8 (the Recall service), whose "one memory, filtered by beat" rule needs each beat's own rating of a source.

## Context
The evidence store keeps every fetched post and page once per URL (ADR 0012). It also kept one `trust` per URL: the first beat to store an item decided its trust for every beat, and the ledger refused a story recording any other. The scout, the desk, the writer and the verifier all read that stored value (the verifier passes a claim alone only on high trust). So when two beats in one home rated the same handle or outlet differently, the first beat's rating decided verification for the second; and a change to a beat's `sources.yaml` never applied to an item already stored.

## Decision
- **A beat's rating of each item** is kept in `beat_evidence` (beat, evidence id, trust; migration 0023). The item's text stays shared: one fetch, kept once. **An item a beat never rated reads as low to it (a lead), never as another beat's rating.** `evidence.trust` stays as the first rating stored, for the record only: **a store bound to no beat reads every item as low**, so a reader that forgets to bind fails safe (a probe's examples, the only unbound reader of items, never use trust).
- **One accessor:** an `EvidenceStore` bound to a beat (`EvidenceStore(engine, beat=…)`, or `store.for_beat(beat)`) records that beat's rating when it adds an item, its newest (a change to the beat's sources applies when the item is next fetched, or, for an article, when it corroborates; X posts already held keep their rating until then: #257), and reads that rating in `get`, `recent_articles` and `by_url`. Every reader that serves a beat is bound to it: the sweep's store (so the scout, the inbox and corroboration), the pipeline (`Pipeline.open`), assignments, the queue's approval re-check, a person's draft's quote check and the desk API's story page.
- **A beat's rating follows its sources.** `add` keeps the beat's newest rating of an item stored as that kind; a search hit for a stored article never gives or changes a beat's rating (ADR 0015). `rate()` keeps a rating as the beat's newest.
- **Corroboration** rates a stored article as the beat's feeds say its host is worth now: on a host whose feeds all have one trust, that trust, up or down (a change to `sources.yaml` applies to articles stored before it, and a low tenant's own host stays low); on a host with no feed, or with feeds of different trust sharing it (a medium and a low tenant on one shared host, a high news feed and a medium sport feed on one site), the beat's stored rating stands, a lead if it never rated it, never above the most the beat's feeds on that site give now (a feed removed since never lends its old rating). This rates on purpose by what the owner's feeds say now, whatever fetched the article: one an assignment's web research stored as a lead on a host the beat's feeds rate high corroborates as high. Only articles from the outlets a story still lacks are considered (as before, by site). Pages with no text yet are never touched. It's done in memory; only an article that corroborates has its rating kept, so the story is checked with it.
- **The ledger** still never lets a stored item's URL or kind change, but no longer refuses a story whose source trust differs from the first rating: a story records the trust its beat gave the source when it was written. A story's rating becomes its beat's only for a source this save itself creates (one never fetched): a story never vouches for an item someone fetched.
- **Backfill:** each beat's stories' sources take the rating they were checked with (the old ledger made the two agree). An inbox's or a pitched assignment's item takes the stored rating only when no other beat holds it: a shared item's stored rating may be another beat's, so it's left unrated (a lead) until its beat fetches or rates it again.

## Consequences
- The desk's story page shows each source's trust as its beat rates it now (what an approval checks with), not as it was when the story was written.
- Nothing checks a story's recorded source trust any more (ADR 0015's ledger check): a story's sources come only from the pipeline's beat-bound reads; no API or import sets them. ADR 0015 is amended.
- The verifier's rules are unchanged; only which rating it's given differs when beats disagree. No prompt or eval changes.
- A probe's examples (no beat yet) read the first rating, as before.
- Recall (step 8) can now keep each result's trust from its beat of origin, and refuse cross-beat items as corroboration unless the receiving beat trusts the source too.
