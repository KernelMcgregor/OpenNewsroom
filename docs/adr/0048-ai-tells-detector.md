# 48. An AI-tells detector, in code

Date: 2026-11-30

## Status
Accepted. Step 6 of `docs/beat-settings.md`, first half: the detector and `NOTICE`. The humanize step that uses it follows in its own change.

## Context
The humanize step needs a cheap way to tell how much a draft reads as machine-written, both to pick how hard to rewrite (the density pre-check from adelaidasofia/humanizer) and for the evals to score copy before and after. `docs/beat-settings.md` asks for one in code: deterministic, tested, with no model.

## Decision
- **`newsroom_agents.tells.detect(copy)`** returns the tells it finds (kind, the text as written, weight), a 0–100 score and the on-sight density per 100 words. It also returns the pass humanize should run: light below 1, full at 3 or more, mixed between.
- **The kinds:**
  - words machine prose overuses ("delve", "tapestry", "pivotal") and stock phrases ("a testament to", "in today's fast-paced"), counted on sight;
  - "not just X, but Y";
  - an explicit summing-up opener ("In conclusion,", "In summary,", "To sum up,"). "Overall," and "Ultimately," start honest news sentences, so they don't count;
  - chatbot leftovers and knowledge-cutoff disclaimers, weighted most;
  - em dashes once they crowd the copy (3 or more, and over 2 per 100 words).
- **Scoring** follows conorbronsdon/avoid-ai-writing: a weight per hit, summed, divided by `max(1, log2(words / 50))`, capped at 100. Copy under 10 words isn't scored.
- **A source's words are never counted.** Quoted spans and blockquote lines are blanked by position before anything is counted, using the verifier's own `quotes` module (a new `quote_spans`). The word count, and so the density, is the writer's own words only.
- **Names aren't tells.** A capitalised word from the list is taken for a name (Paramount Global, Seamless, Pivotal Software). A rare sentence-opening tell is missed rather than a company flagged. Stock phrases count wherever they are.
- **The lists are our own**, short and conservative for news. A word news uses honestly ("foster", "landscape") isn't on them. Wikipedia's "Signs of AI writing" is cited, never copied.
- **`NOTICE`** carries the MIT notices of the three projects the humanize work adapts. Files that adapt one say so in their header.

## What it shows about today's drafts
On every draft recorded in `evals/results/writer.jsonl` (134, on 2026-11-30), the score is 0. The writer already avoids these words: the house style bans them and the editor pass flags slop. The writing judge's remaining complaints are structural (repetition, weak ledes, off the line), not lexical. So for this pipeline, humanize's value is mostly voice and rhythm, not stripping vocabulary. A clean draft gets a light pass that may need no rewrite at all, and the humanize evals can't show a drop from zero. Step 6's second half has to be designed around that.

## Consequences
- Nothing runs the detector yet. It is pure code with unit tests.
- The lists will need growing as real drafts show new tells. Each addition needs a test, and a check that clean news copy still scores 0.
