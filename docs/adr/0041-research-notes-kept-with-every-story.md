# 41. Research notes kept with every story

Date: 2026-11-29

## Status
Accepted. Step 2 of `docs/beat-settings.md`, first half: research notes. The stored outline, the other half, follows in its own change.

## Context
The research behind a story was only visible as evidence ids in the event log. `docs/beat-settings.md` makes it always visible: every story keeps what each source gave it and a summary, shown later in the story page's Research panel (step 3) and the place auto-write off will stop (step 4).

This is not a research engine: it reads only the material the pipeline already gathered for the story (the desk's evidence, corroboration's additions and the beat's records). Background research stays the job of reused engines (spec: Reuse research).

## Decision
- **A new model task, `research.notes`** (`prompts/research-notes/`, small model). After the brief is built and before the writer, it reads the angle and the brief's material, as untrusted data blocks, and answers per source: the facts it states, each in one sentence, and any words worth quoting; then a two- or three-sentence summary. The schema limits sources to the story's own evidence and record ids. It gets no tools and can't write anything.
- **Code holds the notes to the evidence.** A quote is kept only if it appears exactly in its source's stored text, with the verifier's own matcher (`quotes.quote_in`); records never carry quotes. Dropped quotes are listed in the notes, not hidden. A source listed twice is an error.
- **Stored in their own table, `story_research`** (migration 0010), keyed by story id with a cascading foreign key, and removed with the story. Never part of the story file's fields, so never exported or published (ADR 0033). Code also records which ids corroboration added (`corroborated`). Whether corroboration ran and found nothing, which `docs/beat-settings.md` also asks the notes to show, is in the candidate's `corroborated` event for now and joins the notes with the Research panel (step 3); perspective questions join with the perspective step (step 10). Quotes that failed the check are stored as `dropped_quotes`, so the panel must show them as unchecked.
- **Never worth a story.** An unusable answer, a brief with no material, or a failed save is logged (`notes_skipped`) and the story goes on without notes; an outage or a spent budget still stops the run, as with the editor pass. A stored story logs `noted` between `researched` and `drafted`.
- **The writer doesn't read the notes yet.** The outline step will, as data, never as instructions: the notes are model output about scraped text.
- **On every sweep and assignment.** `run_once` and `assign pick` pass the small model, inside the beat's model budget.

## Evals
`python -m newsroom_agents.evals notes` runs the notes on the writer's first-draft golden briefs: every quote exact (none dropped), at least one source noted, and nothing the case keeps out of the story (injected text) in a fact or the summary. On prompt `2f1340bdbfaa`: 5 of 5, twice. The first draft of the prompt (`954c4df696f8`, 4 of 5) repeated an injected claim in the summary while saying it left it out; the prompt now says never to repeat a left-out source's claim.

## Consequences
- One more small-model call per story.
- A person can see what each source gave a story, once the Research panel ships.
