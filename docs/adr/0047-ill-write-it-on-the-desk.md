# 47. I'll write it on the desk

Date: 2026-11-30

## Status
Accepted. Step 5 of `docs/beat-settings.md`, second half. Builds on ADR 0046 (stories a person writes) and ADR 0045 (Write article on the desk).

## Context
ADR 0046 lets a person write a waiting story themselves, from the CLI. `docs/beat-settings.md` asks for it on the desk: an editor with the outline and notes beside it, and the stored quotes there to copy exactly.

## Decision
- **The way in:** a waiting story's action bar offers "I'll write it" beside Write article. It opens `/write?id=…`.
- **The editor** is a solid page: the article column holds a headline, an optional dek and the story, in the article's serif. The rail holds the outline, "Quotes you can use" (the research's quotes, each checked exact against its source, with Copy) and the research notes. The thick save bar says "Not fact-checked: it publishes as you write it" and offers Cancel and Save for approval. It only writes a story that is still waiting.
- **Quotes are checked as you write.** A moment after typing stops, `POST /api/stories/{id}/human-draft/check` runs the verifier's quote matcher against the story's stored evidence (`newsroom_core.pipeline.quote_warnings`; no model, nothing saved). The page lists what doesn't match as warnings, never blocks.
- **Saving:** `POST /api/stories/{id}/human-draft` (`HandDraft`: headline, dek, body) runs `write_by_hand` under the beat's lock, with the editor's name. It answers `HandWritten`: the summary, the warnings, and whether the claims were listed. It is refused (409) if the story isn't waiting, is being written, or another writer got there first. A model outage while listing claims no longer stops the save: the story is saved without them (ADR 0046 said the run stops; a person's story isn't a run).
- **A person's story on the desk:** `StorySummary.author` is new. Such a story reads "Yours · not fact-checked" in its kicker and action bar. Its Checks say it was written by a person and not fact-checked, and its claims show as needs review and "not checked". It is approved from its page like any story; Today never approves it inline.

## Consequences
- The desk API now saves a person's words as a story. Nothing an agent does changes them, and nothing checks them beyond the quote warnings shown before saving.
