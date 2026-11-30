# 54. The voice fingerprint

Date: 2026-11-30

## Status
Accepted. Step 9 of `docs/beat-settings.md`, first part: the fingerprint in code, on the beat's row and in packs as `voice.json`. `voice-draft`, the probe's voice questions, humanize anchored to the fingerprint, the copy guard and the paste field follow in their own changes.

## Context
A custom voice is built from two to five samples of writing the owner likes. Adjectives teach a voice badly, and a model's own style pulls back toward the mean (PersonalBench), so the spec asks for a fingerprint measured in code: something humanize can anchor to, and the evals can score against, that doesn't depend on a model's opinion. adelaidasofia/humanizer's `voice-indexer.py` and its fingerprint-diff mode (MIT, credited in `NOTICE`) are the starting point.

## Decision
- **`newsroom_agents.fingerprint`** builds a fingerprint from samples and scores copy against it, with no model. It keeps: words per sentence (mean, spread, quartiles), words per paragraph, punctuation rates (commas per sentence; colons, semicolons, parentheses, dashes and question marks per 100 words), the samples' 20 most used connectors per 1,000 words, the 20 words their paragraphs most often start with (only from a closed list of function words and connectors, so no name or subject gets in), and type-token ratio over each sample's first 200 words (samples under 50 words are left out of it; with none, it's null).
- **Left out from the fork:** the Spanish ratio (a beat writes in one language) and the top content words. Those carry the samples' subjects and words, and the samples are style guidance, never a source: the fingerprint holds no sample text.
- **Quotes aren't the voice.** Quoted spans and blockquote lines are blanked before anything is measured, in samples and in scored copy, as the tells detector does (its helper moves to `quotes.without_quotes`). A quote that ends a sentence leaves that sentence's end behind, so the sentence around it is still measured as one; markdown's section breaks (`---`) aren't dashes, and a spaced en dash is one; headings are dropped, not measured.
- **Too little writing is refused:** under 60 words or 3 sentences, outside quotes, raises `FingerprintError`.
- **The score, 0 to 100.** The fork names the weights (sentence length 30%, connectors 30%, punctuation 20%, Spanish ratio 20%), not the arithmetic. With the Spanish share dropped and the rest rescaled (30:30:20), the weights are 3:3:2, and each part runs from 0 to 1:
  - *Sentence length:* the copy's mean against the samples', in units of their spread (at least 2 words); two off scores 0.
  - *Connectors:* for the samples' top 10, each rate against the copy's, as (smaller + u) / (larger + u), where u is one use's worth in the copy (1,000 / its words). A short story isn't marked down for a connector it had no room for; a long one is.
  - *Punctuation:* commas per sentence and dashes per 100 words, each 1 when equal and 0 once the gap reaches the samples' rate (or 1 comma, half a dash, if larger). The other rates (colons, semicolons, parentheses, questions) are kept for humanize's anchoring and later evals, but not scored: in a short story they're mostly zero either way.
  - Copy with no sentences scores 0. In the tests, the samples score about 90 against their own fingerprint, and long, dash-heavy prose about 20.
- **Contract and storage:** `voice_fingerprint.schema.json` in `packages/schema`, with its generated model. A `voice` JSON column on `beats` (migration 0013); a pack's optional `voice.json`, checked against the schema on import and on every load, and written on export only when the beat has one. The schema holds its word keys to the code's closed lists (`CONNECTORS`, `OPENERS`), so a hand-made `voice.json` can't carry sample text in as a key, and `NaN` or `Infinity` is refused.

## Consequences
- Nothing makes a fingerprint yet: a pack can carry one, hand-built or exported, until `voice-draft` builds them on step 1.
- The score is a heuristic for evals and humanize's anchoring, not a measure of authorship (PersonalBench: matched style doesn't close the gap to a human). It never gates publishing.
