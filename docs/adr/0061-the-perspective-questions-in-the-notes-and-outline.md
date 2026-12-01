# 61. The perspective questions in the notes and the outline

Date: 2026-11-30

## Status
Accepted. Step 10 of `docs/beat-settings.md`, second part. Closes the gap ADR 0060 left: the perspective step now runs on every story at Deep, and its questions are used. The Research panel and the settings on step 1 follow in their own change.

## Context
ADR 0060 ported STORM's perspective step and used only its searches, and only where corroboration searched. The spec has the questions do more: "a 'questions this story should answer' list for the outline", with the research notes saying which were answered.

## Decision
- **Every story at Deep.** The perspective step runs once, before corroboration, on every story at research depth Deep. Its searches go to corroboration, which still runs them only when it searches (one outlet, none high trust, nothing stored corroborating, a search provider). Its questions go into the brief (`Brief.questions`).
- **The research notes say which are answered.** The notes task gets the questions as an `Untrusted("questions")` block, numbered, and returns `answered`, the numbers of those its sources answer; the schema holds it to numbers that exist. A question only partly answered, or answered only by guessing, isn't. The notes keep each question with its answer state (`ResearchNotes.questions`), so they're stored with the story and reach Write article when a story waits to be written (ADR 0044).
- **The outline follows them.** The outline task gets the questions as data too, and the notes, which say which are answered. It plans a point for each question the sources answer, from those sources, and leaves an open question out: never answered from memory or a guess, and never planned as a line saying it's unanswered (that would be a claim the verifier can't check).
- **Prompt changes, with evals.** `research-notes` and `outline` gain a paragraph each. Two writer eval cases gain a question the sources answer and one they don't. The notes must mark exactly the answered one; the outline must not plan a reason the sources never give.

## Consequences
- At Deep, every story spends the perspective step's model call, as the spec asks, since its questions now shape the notes and the outline.
- Standard and Quick are unchanged: no questions, and the notes and outline prompts read as before when there are none.
