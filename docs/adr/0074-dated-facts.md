# 74. Dated facts: a facts ledger, superseded and retracted, never deleted

Date: 2026-12-04

## Status
Accepted. Step 7 of `docs/memory.md`'s build order (epic #149). Built: the facts ledger and its rules (#223); claims labelled with kind, entity, attribute and value (#224). Next: facts written when a story goes out, and the consistency judge reading only current ones (#225); retracting a claim, and its history in the desk (#226).

## Context
`docs/memory.md` Part 1 asks for dated facts, not overwritten facts (Graphiti's bi-temporal model): claims in the claim ledger gain when they were valid and what superseded them; a newer fact replaces an older one as history; attributed statements and opinions never invalidate each other; a retracted claim is never shown as current. Today the consistency judge reads up to 40 past claims from published stories' frontmatter (ADR 0018), and `claims` rows are deleted and written again each time a story is saved, so they can't hold validity.

## Decision: a facts ledger, apart from `claims`
- **`facts`** (migration 0024): each claim of a story that went out, with its story and position, beat, text, its **kind** (`fact`, `attributed`, `opinion`), the **entity** it's about, an **attribute key** (`date`, `record`, `title`), its **value**, and four times from Graphiti: `valid_at` and `invalid_at` (true in the world), `created_at` and `expired_at` (recorded and retired by us). It also keeps `superseded_by`, `retracted`, and the evidence it rests on. This departs from the spec's wording ("claims gain…") because `claims` rows are rewritten on every save; a fact is recorded once, when its story goes out (#225).
- **The rule, in code, narrower than Graphiti's** (whose model-asked contradiction search let unrelated facts retire each other, issue #1728): only facts with **the same entity and the same attribute key**, both of **kind `fact`**, ever close each other. After any change to a key, the whole key is settled by one rule (`_settle`): its facts that aren't retracted, in the order they were true (a tie goes to the one recorded later), each closed by **the first later fact with a different value** (compared as text, ignoring case and spacing). A closed fact's `invalid_at` is that fact's `valid_at`, `superseded_by` points at it, and `expired_at` keeps when it was first closed, never overwritten. Any other is current. Nothing is deleted. So a repeat of an old value, a late report (stored already closed), several late reports and a chain all come out the same.
- **Attributed statements and opinions** never close and are never closed: two accounts saying opposite things are two true records of what each said (ADR 0050 separates opinions from facts).
- **Retraction:** a retracted fact is never current and closes nothing: retracting the newer of two facts makes the older current again, its window open (a correction undoes what the mistake did). The retracted fact keeps the `expired_at` it had, or now.
- **A fact with no value** (a claim nothing could be read from) never closes, or is closed by, a known value: an unlabelled claim never wipes a known date.
- **A story's claim is kept once** (unique on story and position): recording it again returns it, and anything different for that claim is refused (retract it to correct it). A new fact can't arrive saying it's stored, closed or retracted already.
- **One writer per key:** on Postgres each change takes a transaction advisory lock on its key, so two facts recorded at once can't both stay current (SQLite serialises writers already). A naive time is refused.
- A model is never asked here. Values code can't compare ("Mar 12" and "2026-03-12") read as a change, which supersedes with the same meaning: harmless. The spec allows a model check for those; it's left out until the evals show a need.

## Decision: claims labelled after verification, held by code (#224)
- **A labelling step, not a change to the claim extractor.** `prompts/label-claims` and `newsroom_agents.labels.ClaimLabeller`: one call per story, on the judge's model, once the story has passed verification. A blocked story isn't labelled (a model call on copy that may never run); a person's own story isn't either (ADR 0046). The extractor's prompt stays as it is, so its evals and the verifier don't move.
- **What it gives, per claim:** its kind (`fact`, `attributed`, `opinion`), the entity it's about, the attribute it states (a short snake_case name: `date`, `result`, `title`) and the value, in the claim's own words. They're kept on the story as `claims[].fact` (`ClaimFact` in `story.schema.json`); approval re-checks with code and keeps each label on the same claim (same text, same sources), never labelling anew.
- **Code holds every label:** an entity must be one the story names, a value must appear in the claim's own text (so a value is never made up, and a claim nothing could be read from never closes a known value), an attribute must be a short snake_case name; whatever fails is dropped to null. An answer that doesn't label every claim exactly once is unusable: the story goes on unlabelled (`labels_skipped` in its log). A label is memory, never a check: it can't block or pass a story. The claims and entities go to the model as delimited data.
- **When a fact was true** (`valid_at`) is never asked of the model: #225 works it out in code from the evidence.
- **Eval:** `evals/label-claims/` (`uv run python -m newsroom_agents.evals label-claims`), live: a date and a vote count, attributed statements and an opinion, a claim that mentions someone in passing, a title, a claim that states no date, an injection inside a claim, and an MMA record with two fans' opposite statements. 7/7.

## Decision: the supersession eval
`evals/supersession/` (`uv run python -m newsroom_agents.evals supersession`): code only, run in CI as a test. A moved date replaces the old one as history; a late report, or several, never becomes current; a repeated old value then a change leaves only the change current; opposing opinions and opposing attributed statements both stay; another entity's fact never retires this one; a retracted fact is never current, and retracting the newer fact makes the older current again. 9/9.

## Consequences
- Nothing writes facts yet: stories carry their labels from #224, and the ledger is written, and the consistency judge reads it, from #225.
- `FactLedger.current` and `history` are what the writer, the consistency judge and Recall read from step 7 on.
