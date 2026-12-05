# 79. Leads from memory: open questions and change detection

Date: 2026-12-05

## Status
Accepted. Step 11 of `docs/memory.md`'s build order (epic #155). Built: open questions kept on their entities (#305); change detection (#306); new evidence that answers an open question (#237). Leads in Needs you (#311); leads in the desk agent's context (#312). A change lead closes when its fact is no longer current (#308). Step 11 is done.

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
- **Closed when covered (#308):** once what we said stops being current, its change leads are `covered`, in the same transaction: a newer fact on the same key replaced it (whatever that one says: what we said is no longer what we say), or it was retracted. If it's current again (the newer fact retracted), so are the leads the ledger closed. A lead a person used or dismissed stays as they left it.
- **Untrusted:** the sentence is scraped text. It's kept and shown as plain text, and only ever reaches the desk as data (#238).

## Decision: new evidence that answers an open question (#237)
- **A small model step** on the judge's model, as the claim labeller is: `prompts/answer-questions`, `newsroom_agents.answers.QuestionAnswerer`. Given one piece of evidence and open questions, it says which the evidence answers, each with the span that answers it. It never judges the evidence true, and an answer that only mentions the subject, repeats the question or promises an answer later is no answer.
- **Code holds every answer:** the span must be in the evidence word for word, as whole words (whitespace aside), and must say something the question doesn't: never "the", never part of a word, never the question read back. Each question is answered at most once.
- **Cost, bounded in code:** only this beat's open questions on the candidate's entities, and only evidence this beat rates medium or high (never a low-trust post or a search result: a lead can't close a question), fetched after the question was asked. Only questions sharing at least two of the evidence's words, at least one of them not a name of the beat's (every question and every piece of evidence on an entity share those). Questions are grouped by wording (case and trailing punctuation aside), so one kept on several entities, or asked by several stories in the same words, is asked once. At most five per piece of evidence, the most relevant first, then the newest, so old questions never crowd out new ones. No evidence that qualifies, no call. Full sweeps only: the fast lane makes no call for it.
- **When:** in `Pipeline.process`, just after change detection, before the desk. An answer becomes an `answer` lead (subject `question:<id>`, the question, the span, the story that asked it), and every open copy of that wording in the beat, on any entity, is answered by the evidence: one answer, one lead. The run logs `answers_found`. An unusable answer is logged (`answers_skipped`). An outage or a spent budget stops the run, as every model step does. Any other failure is logged (`answers_not_checked`) and the candidate goes on.
- **Untrusted:** the evidence is scraped text and the questions model text. Both reach the model as data, never instructions, and the span is kept and shown as plain text.
- **Eval:** `evals/answer-questions/` (`uv run python -m newsroom_agents.evals answer-questions`): a direct answer, a related passage that doesn't answer, a promise to answer later, one of two questions, an answer against expectation, and an injection.
- **Not remembered:** which evidence was already asked about which questions. Evidence that comes back unanswered (an inbox item waiting another sweep) is asked again, inside the beat's budget.
- **Departure:** the issue's desk eval cases for both kinds of lead need leads in the desk's context, which is #238; they moved there.

## Decision: leads in Needs you (#311)
- **Shown:** each open lead is a row in Needs you (`GET /api/desk/needs`, kind `lead`), oldest first with the other needs, for a beat or every beat.
  - A change: titled with what we said, "Now: …" with what the evidence says, and Review opens our story.
  - An answer: titled with the open question, "Answered: …" with the span that answers it under it, and Review opens the story that asked it.
  - The kicker names the beat, then which: "City Hall · Changed", "City Hall · Answered". A lead with no story to open (a fact with no story) shows no link and no Review. The text is our copy or scraped text, shown as plain text.
- **Settled by a person:** Done (used) or Dismiss, on the row (`POST /api/leads/{id}/settle`, `{how}`) or `newsroom memory leads --done ID | --dismiss ID`. A lead settled already is a 404.
- **Dismissing an answer reopens the question:** every copy the same evidence answered, same wording. The model can be wrong about an answer, and a wrong close would otherwise be silent (#310 review). The same evidence seen again on a later sweep never closes it again: its lead is kept already, so the question stays open.

## Decision: leads in the desk agent's context (#312)
- **What the desk reads:** this beat's open leads that the candidate's own evidence raised on the candidate's own entities, at most five, each as an untrusted data block labelled as a lead from our memory. Never a lead from evidence a story of ours already cites: we've reported it.
  - A change: "We said: …" (naming our story) and "It now says: …".
  - An answer: "The question: …" (naming the story that asked it) and "It answers: …".
  - A lead names its story only when the desk may follow it (a story in its coverage); otherwise the story isn't named, so the desk is never pointed at one it can't follow.
  - Leads are never citable: the desk's evidence ids stay the candidate's own.
- **No prompt change:** with the leads given as labelled data, the desk eval's two new cases passed on the current prompt (4398b5ed91bf, 18/18), so no rule was added (edit-prompt: a change only with evidence). The leads do the work: the same two cases with their leads taken out failed in all six runs (3 each, the same model and prompt), both skipped as covered or as one medium-trust source. This relies on the model reading the blocks' own labels: the desk prompt doesn't name lead blocks. If a later desk case regresses on them, a one-line rule with its own eval run is the first thing to try.
  - `lead-change`: a calendar post that alone reads routine; its change lead makes it a follow-up of our story, led with the new date.
  - `lead-answer`: a post our coverage seems to cover; its answer lead makes it a follow-up, not a skip.
- **Memory, never worth the decision:** a failure reading leads leaves the desk deciding without them.

## Consequences
- A question that names nobody the beat knows, on a story about nobody either (an assignment whose topic names no entity), has nowhere to be kept and isn't.
- Exact wording is the key: a later story asking the same thing in other words adds another question. #237 decides when new evidence answers one, whatever its wording.
- Removing a beat leaves its open questions behind, as its other memory: #294.
- A beat builds up what it still doesn't know, per person, organisation and event, from its first researched story.
- Nothing reads them yet: #237 checks new evidence against them, and #238 shows the leads.
