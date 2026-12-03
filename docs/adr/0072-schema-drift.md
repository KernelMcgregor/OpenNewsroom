# 72. Schema drift: changes found, held for review, and checked at the gate

Date: 2026-12-03

## Status
Accepted. Step 6 of `docs/memory.md`'s build order, the first of milestone 2. Built: changes kept and checked (issue #218); the reinterpretation run and flagged examples (#219); changes in Needs you and on the connection's page (#220); the nightly re-check engine (#221). Next: the re-check in the desk (#222).

## Context
ADR 0069 reads a connection's structure and fingerprints it; a check that finds a change drops what it touched back (meanings to inferred, new names held for review) and moves the baseline, reporting each change once. Nothing kept that report, nothing said a connection had changed until someone ran `newsroom connect check`, and on SQLite the gate never noticed: only Postgres compares a live fingerprint per query. `docs/memory.md` Part 3 (When the schema changes) asks for a check at every connect, daily and before every sweep that will check claims, the connection showing "schema changed, review N columns", and claims touching changed columns kept from passing on database evidence alone until reviewed.

## Decision: each change is kept until the owner reviews it
- A check that moves the baseline records the change (`schema_changes`, migration 0021): the connection, when it was found, the fingerprints either side, and each kind of change by name (added, removed and changed tables; added, removed, retyped and changed columns). Nothing is deleted: a reviewed change stays as history.
- A change is **open** until the owner reviews it: `newsroom connect check NAME --reviewed` (which lists what it closes), or `POST /api/connections/{name}/reviewed` with `through`, the newest change id the owner was shown. Only what they saw is closed: a change a sweep found after they looked stays open. Reviewing says the owner has looked; it confirms no meaning (those dropped back still need confirming, ADR 0070).
- A change is recorded before the read moves the baseline, so a failed save means the next check finds it again (kept twice at worst, never lost). The newest read is the one kept last, whatever time its caller gave.
- `Connections.touched(name)`: what open changes touched, as the catalog names it: every removed or changed table and every removed, retyped or changed column. An added table or column touches nothing already asked; it waits for review before it's used at all (ADR 0069).

## Decision: checked before a sweep, and at the gate
- **Before every sweep** (`run_once`), every connection attached to the beat has its structure read again and kept (`check_structures`). A change, or a structure that can't be read, is said in the sweep's report; neither stops the sweep. A beat sweeps at least daily when the newsroom runs, which covers the spec's daily check; `newsroom connect check --all` is there for a cron when nothing sweeps.
- **At the gate:** `BeatQueries.recheck` reads each answer's connection's structure again, and keeps it, before reading any answer: a change since is found first, on SQLite too. It's read once per connection for each check (a sweep's revisions share one). A connection whose structure can't be read, for whatever reason, makes its answers gone (a person decides).
- **Until reviewed, nothing a change touched backs a claim alone:** a re-read answer that reads a touched table or column gets the doubt "its structure changed under …, and no one has reviewed the change yet", so the claim goes to a person (ADR 0071). A rename reads as one column removed and one added (ADR 0069), so an answer on the old name can't run: it's gone, and the story is blocked for a person.
- ADR 0071's broader rule stays: an answer that ran on a structure that has changed since needs a person, touched or not. Narrowing it to what a change touched loosens a gate rule, so it's its own decision (#250).

## Decision: the reinterpretation run (amended 2026-12-03, issue #219)
- **What it redrafts** (`Connections.reinterpret_scope`): every table an open change touched (changed, or with a column added, removed, retyped or changed), and its neighbours, the tables a foreign key joins to it, either way, one hop. Of those, only what the owner's policy leaves usable now: a new table or column waits for review (ADR 0069), so it's drafted once the owner includes it (`newsroom connect describe`), never here.
- **How:** `draft_meanings` narrowed to that scope, with the same `describe-schema` prompt and rules (ADR 0070): only that scope is shown to the model, and a draft is merged as inferred. A confirmed meaning is never overwritten, and neither is one a schema change set back from confirmed (still the owner's words, flagged "the schema changed: check this still holds"): a different draft waits beside it as a suggestion, the before and after, and accepting it confirms it. This holds for a plain `connect describe` too. A neighbour a change might clarify gets a redraft the same way.
- **Sampling off** says "turn on sampling first", never "nothing to redraft".
- **When:** automatically, when a sweep finds a change, on the beat's budgeted strong model (`check_structures` with a model). A failure is said in the sweep's report (a model's error by its kind only: its text can echo sampled data) and never stops it. On demand: `newsroom connect describe NAME --changed`, and `POST /api/connections/{name}/reinterpret` (the Reinterpret button, with #220). With no open change touching a usable table, nothing runs and that's said.
- **Examples** (ADR 0071): a check that removes a table or column flags every example that reads it ("it reads votes.result, which was removed"), so it's never given to write-sql; it stays for the owner to fix or remove.

## Decision: where it shows
- `newsroom connect check NAME | --all [--reviewed]`: what changed, and "N changes to review since …"; exit 2 when anything changed, 1 when a connection couldn't be read (that outranks a change), and every connection is checked whatever one of them does. `newsroom connect list` says "schema changed: N changes to review".
- Desk API: `DatabaseConnection.to_review` (the open count) and `ConnectionDetail.history` (every change, newest first, reviewed or not).
- **Needs you** (amended 2026-12-03, issue #220): `newsroom_core.needs` lists what needs the owner that isn't a story, `GET /api/desk/needs?beat=` serves it (oldest first; with a beat, only connections it uses), and Today shows each after the stories in Needs you: "Schema changed: hall · Review 3 changes", opening the connection's page. Its count includes them. A failure to list them hides them, never the stories. The same list will carry the nightly re-check's suggestions (#222) and leads (#238).
- **The connection's page** gains a Schema changes section: each open change and when it was found, **Mark reviewed** (it sends the newest id on screen, so a change found since stays open), **Reinterpret** (the run above; the meanings below update, and its notes are said), and the reviewed history, folded away.

## Decision: the nightly re-check (amended 2026-12-03, issue #221)
`docs/memory.md` Part 3 (When data changes under us): after publishing, an optional nightly re-check re-runs recent claims' queries.
- **Off unless the owner turns it on, per connection** (owner's decision, 2026-12-03): `recheck` in `connection.schema.json`, `newsroom connect recheck NAME --on | --off`. An edit of the connection that doesn't say keeps it as it was.
- **What it reads** (`newsroom_core.recheck`): every database answer from that connection that a story published in the last 30 days rests on, read again through the story's beat (`BeatQueries.recheck`: its structure checked first, ADR 0072; a new rows hash logged, ADR 0071).
- **What it suggests:** an answer whose rows changed since the story was published becomes a suggestion for a person (`suggestions`, migration 0022). It's a **follow-up** when a table it reads holds changing state (the world moved on), and a **correction** otherwise (records, a log, or a table whose kind isn't confirmed: the cautious reading). An answer that reads only a model's output is ignored: it was never a fact (ADR 0070). A suggestion names the story, the answer and the tables, never the owner's values. One is open until a person settles it (done or dismissed). The same story, answer and rows are never suggested twice: a settled one comes back only if the rows change again. An answer that can't be read again is counted in the run's report, and its gate holds it if a person approves anything from it.
- **When:** at most once a day per connection, at the end of a sweep, under a newsroom-wide lock (`locks/recheck.lock`: two beats' sweeps never run it twice), or now with `newsroom connect recheck NAME`. A beat sweeps at least daily when the newsroom runs, as for the structure check. Nothing here writes to a story.
- Suggestions reach the desk (Needs you, and the switch on the connection's page) with #222.

## Decision: the drift eval
`evals/schema-drift/` (`uv run python -m newsroom_agents.evals schema-drift`): code only, no model, run in CI as a test. On the city-hall fixture, under an answer a story cites: a rename and a drop (found; the gate: gone), a retype (found; review, touched) and a column added to another table (found; review under ADR 0071's broad rule, never touched). 4/4.

## Consequences
- The gate's re-read now costs one structure read per connection per check (a few catalog queries on Postgres, cheap on SQLite).
- A change stays open until someone marks it reviewed; until then every claim on what it touched waits for a person.
- Examples (#216) that read a removed column are flagged with the reinterpretation run (#219).
