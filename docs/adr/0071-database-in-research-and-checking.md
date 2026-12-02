# 71. The database in research and checking

Date: 2026-12-02

## Status
Accepted. Step 5 of `docs/memory.md`'s build order, the last of milestone 1. Built so far: database answers as citable evidence, and the gate that reads them again. Checking claims against the database (the router, schema context, writing the SQL, judging the answer), the outline naming what it needs, and showing the work come in later PRs that amend this ADR.

## Context
Steps 2 to 4 connected the owner's database read-only, under their usage policy, with column meanings they confirm. Now its answers have to reach stories: as facts a claim can cite, checked like every other fact before anything publishes. The hard rules apply unchanged: nothing publishes without passing the verifier or a person's approval, and facts about the present come from fact sources at publish time, never from memory, a model's or the newsroom's.

## Decision: database answers as evidence
- **A database answer is `q_<16 hex>`**, a sha256 of the connection, the SQL as the checker wrote it out and its parameters: the same question is the same id. The spec said "`data:` with its query"; `data:<table>/<key>` keeps meaning one row of a beat's fact source, and an answer (a count, a sum, many rows) is its own kind. `story.schema.json` allows `q_` in a claim's `via`, and a story lists what ran under `queries`: the connection, the SQL, its parameters, when it ran, a hash of the rows, the fingerprint of the structure it ran on, and every column it read.
- **Never the rows in a story.** A story's file is exported and published; the rows are the owner's data. They're kept with every run in the newsroom's query log (table `query_runs`, migration 0020): what ran, for which beat, on which connection, the rows (capped like every answer), when.
- **Asked through the beat's own runner** (`newsroom_core.queries.BeatQueries.ask`): only a connection attached to the beat, only what the owner's policy and the beat's choice leave readable, read-only. The checker now says which columns a query reads (`CheckedQuery.reads`), so a claim is held to each one's meaning.

## Decision: the gate reads answers again
- **Before every check**, the pipeline's (before writing is checked, and after each revision) and the approval's, each answer a story cites is run again through the beat's runner (`recheck`), as data rows are re-read: facts about the present come from the database at that moment. The verifier is told what it holds now, and the verifier itself is still plain code: an answer is read as one data row, its values backing the claim's numbers, and the claim judge reads it as current data, never as instructions.
- **Rows changed since writing: fixable.** The story goes back to the writer to say what the database holds now.
- **Can't be read now: blocked for a person.** The connection is gone or detached, the owner's choices no longer allow the query (a column switched off, a table excluded), or the database failed. With no way to read answers at all (a queue or pipeline opened without one), every answer counts as unreadable: nothing resting on one passes unread.
- **Resting on what isn't confirmed: a person.** The claim is `needs_review`, and the story can't publish alone, when its answer reads a column whose meaning the owner hasn't confirmed, a table whose description and kind aren't confirmed, a table of a model's output (never a fact, only a prediction from the newest run), or ran on a structure that has changed since. This is the spec's "only confirmed meanings back a published verdict", in code.
- An answer cited but not given to the story is the writer's to fix, like evidence it wasn't given.

## Consequences
- Nothing yet asks the database while researching or writing; the next PRs do, and their answers go through this gate.
- The verifier's adversarial tests include an answer whose value tries to talk it into a pass, and a claim judge that must see an answer only as data.
