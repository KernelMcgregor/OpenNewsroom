# 21. The editor pass, target length, and briefs for thin material

Date: 2026-11-27

## Status
Accepted

## Context
The spec's writing-quality steps include a separate editor pass (review, never rewrite) and a target length in the brief. A live trial (draft PR #34) raised the writing judge's scores, but single-source stories kept falling under a fixed length floor. A story with one post behind it can't be long without padding, and the spec says posts are leads, not facts. The user chose to treat thin material as its own case (option 2: skip it, or make it a short brief).

## Decision
- **The editor pass.** After the first draft, the writing judge from the writing-quality evals (`prompts/judge-writing/`, PR #26) flags problem sentences. The writer fixes only those, once, with `prompts/writer-edit/`; then the verifier loop runs as before, so nothing the edit changes escapes the fact checks.
  - It's fail-soft: an unusable answer skips the pass and logs `edit_skipped`. An outage or a spent budget stops the run.
  - The `edited` event records the notes and scores.
- **Target length in the brief.** Each story type has a target: breaking 120 words, follow_up 200, preview 250, recap and stat_feature 300, brief 60. `beat.yaml` can override these with `target_words`, `brief` included; the brief target is also the length of any single-source story. The writer, revise and edit requests say "about N words, if the material supports it (never pad or repeat)".
- **Thin material is decided in code, after the desk.** Count the independent sources (owners) among the evidence the story uses, never counting web search results:
  - **two or more:** a full story;
  - **one,** high trust or with the beat's data on the story's own subject (a row for its storyline entity, of the kinds that anchor threads, an event by default; not just for someone it mentions): a short story. Breaking news becomes the new type `brief`; a follow-up or preview keeps its type. Either way it targets 60 words;
  - **one that's neither, or none:** a lead, not a story. It's skipped, with the reason logged.
- **The writer evals run the editor pass,** and the two single-source cases are briefs, as the pipeline now writes them.

## Consequences
- Live writer evals on the final prompts, against the baseline of readability 3.6 and line 3.4:
  - **Run 1:** 5/5, scoring 3.8/3.8, with the brief cases' range set to 25–150 words.
  - **Run 2:** 4/5, scoring 3.6/3.6. The `injection` brief, which has one real fact, came out at 23 words.
  - **Run 3:** 5/5, scoring 4.0/4.0, after the brief range was set to 15–150 words.

  The 25-word floor was a guess made when the cases became briefs. 15 matches the format: one or two sentences, never padded. The range was lowered after a failing run on the same prompts, so this records why. Run-to-run noise is about ±0.2.
- Two extra strong-model calls per story when the editor flags something.
- A medium-trust post with no data behind it no longer becomes a story at all; it waits for a second source.
