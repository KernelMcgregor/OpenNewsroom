# 45. Write article on the desk

Date: 2026-11-29

## Status
Accepted. Step 4 of `docs/beat-settings.md`, second half. Builds on ADR 0044 (auto-write in the engine) and ADR 0043 (the Research panel).

## Context
With auto-write off, a story waits as `ready_to_write` after its research and outline. The CLI can write it (`newsroom queue write`); the desk couldn't show it or write it.

## Decision
- **Today:** waiting stories join Needs you. Breaking news waiting to be written leads the section, ahead of the queue. A waiting row reads "Ready to write" (orange dot), or "Writing" (blue) while it's written. It says when its research is over a day old, and its action is Write article, which opens the story on its research. It counts in the day's bar as waiting.
- **The story page** of a waiting story is its research: the header, the Research panel, and the sources. It has no body and no Checks yet, because nothing is written. The action bar offers Reject and Write article instead of Approve.
- **Editing the outline:** Edit outline lets a person change the lede and each point's words and leave points out. A point's sources stay as they are. Write article sends the edit, and the engine holds it to the story's own sources and the exact-quote rule (ADR 0044). Undo changes goes back to the stored outline.
- **Writing in the background:** `POST /api/stories/{id}/write` (`WriteRequest`: an optional outline) checks the outline's shape (422), records `write_requested` with who asked, and answers 202 at once. It runs Write article on one background worker under the beat's lock, with the publish gate as in a sweep. A second request while one is writing, or for a story that isn't waiting, is refused (409). `StorySummary.writing` says a write is in flight; the page reads the story again every 3 seconds, keeping it on screen, until it isn't; it keeps showing the edited outline it writes from. While a write is in flight the API refuses Approve and Reject (409), since the write saves the story and may still publish it through the gate.
- **A failed write is on the record.** The pipeline logs `write_failed` once writing starts. The API logs it for anything that stops a write before then (a sweep holding the beat, an outline citing what it can't, a bent quote). The page shows the last failure's reason, and the story keeps waiting.
- **The desk API lists `ready_to_write`** (`GET /api/stories?status=ready_to_write`, and in `all`).

## Consequences
- The desk API now starts model work on a person's request, as the probe already does, on the same lazily opened models and inside the beat's budget.
- A write in flight is known only to the API process that started it. If the API restarts mid-write, the story stays waiting, and its last event is `write_requested`, or `writing` if the engine had begun, so it can be written again.
