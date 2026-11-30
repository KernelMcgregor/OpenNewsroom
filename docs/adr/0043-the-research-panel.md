# 43. The Research panel

Date: 2026-11-29

## Status
Accepted. Step 3 of `docs/beat-settings.md`. Builds on ADRs 0031 (the desk API), 0041 (research notes) and 0042 (the outline).

## Context
Every story now keeps its research notes and the outline it was written from, in `story_research`, beside its row. A person had no way to see them. `docs/beat-settings.md` asks for a Research panel on the story page, and for `queue show` to print the same.

## Decision
- **The desk API serves it.** `GET /api/stories/{id}` gains `research`: `{notes, outline, labels}`, or `null` for a story written before research was kept. `desk_api.schema.json` defines `Research`, `ResearchNotes`, `NotedSource`, `Takeaway`, `Outline` and `OutlinePoint`, and the Python models and TypeScript types are generated from it. `labels` names every id the notes and outline cite, including sources the story itself doesn't cite: the stored outlet (or title) for evidence, and the table and key for a record. It's read-only: the panel can't change the research or the story.
- **The panel** sits under the article, in its column, on the page's solid surface (style guide §7, §10). It is working notes, not the article, so it's sans: the summary and what corroboration did, then the outline (lede and points, each with its sources named), then what each source gave (facts, and quotes marked as exact in that source). Quotes that failed the check are listed under "Not found in its source", in plain text with no quote marks, so nothing unchecked ever reads as a quote. Everything is plain text: model output about scraped text, never HTML. A story without research has no panel (§10: data first, never an empty shell).
- **What corroboration did.** The notes now also record whether corroboration looked (`corroboration_tried`), which ADR 0041 left for this step. The panel says "found …" or "looked for another outlet and found none". Notes kept before this read `null` and say nothing. `false` covers both "no corroborator configured" and "not needed" (two outlets, or a high-trust one); the panel says nothing for either.
- **Odd rows never cost the story.** The API reads only known keys and leaves out (and logs) research it can't read; `queue show` says "research: unreadable" and goes on, and prints model and scraped text with control characters removed.
- **`newsroom queue show`** prints the notes and outline before the history, with checked quotes marked and dropped ones listed.

## Consequences
- Anything that reads `GET /api/stories/{id}` gets one more field, nullable for old stories.
- The Ready to write view (step 4) opens on this panel.
