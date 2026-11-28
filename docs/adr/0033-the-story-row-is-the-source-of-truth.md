# 33. The story's row is the source of truth

Date: 2026-11-28

## Status
Accepted. Supersedes the "story file is the source of truth" parts of ADRs 0003, 0009, 0010 and 0031.

## Context
Every story has been stored twice: as a markdown file under `stories/` (the source of truth) and as a row in the ledger's `stories` table (frontmatter as JSON and the body), kept in lockstep: "file, ledger row and queued event stand or fall together". The row was already a complete copy; the desk API and the daily count read only the row. Two copies of one record invite drift (a hand-edited file reached the row only at the next approve or reject), and the web desk, where people now work (ADR 0032), and a future story editor are simpler with one record. The owner decided (2026-11-28) that the database row is the official copy.

## Decision
- **The ledger row is the story.** The pipeline validates the story and saves its row and `queued` event together; no file is written at queue time. The queue reads (`Queue.story(id)`) and saves the row for approve, reject and every channel result.
- **One check before any row is stored.** `validate_story` runs what loading a file ran: the story JSON Schema, the generated model, and the rule that every evidence id a claim cites is in its sources. The pipeline and every queue save call it.
- **Markdown is the portable copy, exported when a story goes live.** After a publish, the queue writes the story to `<home>/stories/YYYY/MM/DD/<slug>.md` in the same format as before (ADR 0003's schema, unchanged), for other people's tools. It overwrites only its own earlier export. Editing an export changes nothing; an export failure is logged (`export_failed`) and never undoes a publish.
- **Publishers render from the row and never change it.** They already took the story object, not a path, so they don't change.
- **`newsroom queue show`** prints the story rendered from its row. The `queued` event no longer carries a file path.
- **What editing the file used to do has commands.** `newsroom queue clear-channel <id> <channel>` forgets a failed channel so the next approval posts to it again (after a person finishes or deletes a partly posted thread, ADR 0019); it refuses a channel that published, works only on an approved or published story, and is logged with who did it and the channel's earlier state. It is a deliberate human override of ADR 0019's guard against posting a thread twice, so a person finishes or deletes the partial thread first. `newsroom queue export <id>` writes a live story's markdown again, after an `export_failed`. Hand-editing a story's copy before approval, which the spec's "approve, edit or reject" allowed through the file, waits for the story editor, which re-verifies what it changes.
- The CLAUDE.md hard rule now reads: "The story's database row is the source of truth (ADR 0033); markdown with frontmatter is its export. Publishers render from the row; they never change it."

## Consequences
- One record per story; the trust rules are unchanged (the verifier, the override, quotes matched to stored evidence).
- Homes made before this keep their old story files on disk; nothing reads them. Their rows were always complete.
- Hosted setups get stories from Postgres directly, with no shared folder to sync.
- An export is named by the story's created day and its headline. If a future editor changes a live story's headline, the next export is a new file and the old one stays; exports are copies, so a stale one is harmless, and cleaning them up is that editor's job.
