# 62. The perspective questions in the Research panel

Date: 2026-12-01

## Status
Accepted. Step 10 of `docs/beat-settings.md`, third part: showing what ADR 0061 keeps. The settings on step 1 follow in their own change.

## Context
A story researched at Deep keeps the perspective step's questions with its research notes, each marked answered or open (ADR 0061). Research is meant to be visible (ADR 0043): a person should see what a story set out to answer, and what its sources couldn't.

## Decision
- **API.** The desk API's `ResearchNotes` gains `questions`: each question and whether the sources answer it. Notes kept before ADR 0061 read as none.
- **Research panel.** Under the summary, "Questions this story should answer", each question as plain text, marked "Answered by the sources" or "Open", with one line saying an open question is left out of the story, never guessed at. Shown only when there are questions.
- **`queue show`.** Each question on its own line: `question (answered by the sources): ...` or `question (open): ...`.

## Consequences
- An open question is a prompt for the person: the panel shows what the story couldn't say, and why it doesn't.
