# 79. Leads from memory: open questions and change detection

Date: 2026-12-05

## Status
Accepted. Step 11 of `docs/memory.md`'s build order (epic #155). Built: open questions kept on their entities (#305); change detection (#306). Next: new evidence that answers an open question (#237), and leads in Needs you and the desk's context (#238).

## Context
`docs/memory.md` Part 1:
- **Change detection:** "When new evidence names an entity, compare it with the newest verified claims on that entity. A difference (a date moved, a figure changed) is a strong follow-up lead and is shown to the desk as one."
- **Open questions as leads:** "Perspective questions the sources didn't answer (ADR 0062) are kept as open questions on the entities they concern. New evidence that answers one is flagged to the desk as a follow-up lead."

Until now what a story's research left open lived only in that story: the notes' unanswered questions (ADR 0061) and the outline needs nothing answered (the `research_gaps` event, ADRs 0071, 0077). Nothing could notice later evidence that answers one.

## Decision: open questions kept on their entities (#305)
- **What's kept:** when a story's research ends, written or waiting:
  - each perspective question the research notes say the sources don't answer (source `perspective`);
  - each outline need neither the databases nor memory answered (source `gap`).

  Without notes nothing says which questions are open, so none are kept: a guess would make false leads later.
- **On which entities:** those the question names, through the beat's aliases ("the transit budget" is the vote), else the story's own entities. A question about nobody the beat knows stays on the story's subject.
- **Stored** in `open_questions` (migration 0027, both backends): beat, entity, question (model text, at most 500 characters, on one line), the story that asked it first, its source, when, and `answered_at` / `answered_by` for #237.
  - Once per beat, entity and question: asked again by a later story while open, it stays as it was (the first story, the first time).
  - Asked again once answered, it's open again from now.
  - `newsroom_memory.questions.OpenQuestions` (`keep`, `open_on`, `answer`).
- **Memory, never worth the story:** a failure keeping them is logged (`questions_not_kept`) and the story goes on.
- **Untrusted:** a question is model text about scraped material. It's shown as plain text (`newsroom memory questions [--beat] [--entity]`) and will only ever reach an agent as data (#237, #238).

## Decision: change detection (#306)
- **When:** at the start of every candidate's run through the pipeline, before the desk (sweeps, the fast lane and assignments alike), for each piece of the candidate's evidence against this beat's current facts on the candidate's entities.
- **In code, never a model** (`newsroom_core.change`). A fact is compared only when:
  - it's a fact: two people saying different things is no change, so attributed statements and opinions never are;
  - it has a key (entity and attribute) and isn't superseded or retracted;
  - its value reads as exactly one date or score, with the verifier's own parsing (`facts_in`, `same_fact`). Plain numbers are left out: any text has unrelated ones;
  - the evidence isn't what the fact rests on;
  - the evidence was published after the fact was true. Undated evidence never counts: an old page fetched today isn't news.
- **A change** is a sentence of the evidence that shares at least three of the claim's words and states a date (or score) other than ours. "The full council vote moves from March 5 to March 12" against our "set for March 5" is one; a date in a sentence about something else isn't. Strict, since a false lead costs a person's attention:
  - **Our value in the sentence too:** the other value must come after ours, and the sentence must say something changed ("moves", "postponed", "now", "recount", …). "Stays March 5, officials said at a Dec 2 briefing" is no change, nor is our own story quoted back ("first set for March 1, is March 5").
  - **Never a change:** a value the same key held before (our own older report, from its history); a date in a year before ours; a fiscal year ("2026-27") read as a score.
  - Sentences never split after an abbreviation ("Nov. 17", "Mar. 5").
- **Leads** (migration 0028, both backends): beat, kind (`change`; `answer` comes in #237), entity, subject (`fact:<id>`), the story that said it, what we said, the evidence, the sentence that says otherwise, when found, and status (`open`, `dismissed`, `used`).
  - Kept once per kind, subject and evidence, so a later sweep never raises it again, and a dismissed lead never comes back for the same evidence.
  - `newsroom memory leads [--beat]` lists them, as plain text.
  - The run logs `changes_found`. A failure is logged (`changes_not_checked`) and the candidate goes on: memory, never worth the candidate.
- **Not yet:** a lead stays open when a later story supersedes its fact: #308.
- **Untrusted:** the sentence is scraped text. It's kept and shown as plain text, and only ever reaches the desk as data (#238).

## Consequences
- A question that names nobody the beat knows, on a story about nobody either (an assignment whose topic names no entity), has nowhere to be kept and isn't.
- Exact wording is the key: a later story asking the same thing in other words adds another question. #237 decides when new evidence answers one, whatever its wording.
- Removing a beat leaves its open questions behind, as its other memory: #294.
- A beat builds up what it still doesn't know, per person, organisation and event, from its first researched story.
- Nothing reads them yet: #237 checks new evidence against them, and #238 shows the leads.
