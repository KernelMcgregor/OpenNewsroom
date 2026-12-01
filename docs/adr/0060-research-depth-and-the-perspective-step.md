# 60. Research depth and the perspective step, ported from STORM

Date: 2026-11-30

## Status
Accepted; extended by ADR 0061 (the step runs on every story at Deep, and its questions reach the notes and the outline). Step 10 of `docs/beat-settings.md`, first part: the depth setting and the perspective step with its searches. The questions reaching the research notes, the outline and the Research panel, and the settings on step 1, follow in their own change.

## Context
The spec reuses research rather than building it ("Build the orchestration, memory, verification and publishing layers. Reuse research"), and names STORM for perspective-guided question planning. `docs/beat-settings.md` describes the perspective step as STORM's method cut down for news. ADR 0030 already rejected installing STORM (`knowledge-storm`): a pinned old DSPy, PyTorch, sentence-transformers and Qdrant, and its own model layer, which doesn't fit the provider-agnostic one (and the Claude Code backend). The owner chose, on 2026-11-30, to port STORM's code: it's MIT, and the spec's licence table says copy, modify, ship, keeping the notice.

## Decision
- **The port.** `newsroom_agents.perspectives` and `prompts/research-perspectives/` port three STORM steps from `knowledge_storm/storm_wiki/modules`: `GenPersona` (choose a group of writers, each from a different perspective, role or affiliation, and say what each focuses on), `AskQuestionWithPersona` (each asks the question it most wants answered) and `QuestionToQuery` (what each would type in a search box), with STORM's default "basic fact writer" persona added in code as STORM adds it. Adapted for news: one call, one round, one question and one search per perspective, no simulated expert conversation, and no related-Wikipedia step (the story's own evidence takes its place). The prompt text keeps STORM's wording where it applies, with "reporters" and "a news story" for "Wikipedia editors" and "an article". Credited in `NOTICE`, the module and the prompt.
- **News rules added.** One to three perspectives from the model (two to four with the basic facts); each a role or group with a stake, never a named private person; questions only about what the evidence doesn't settle; names only from the angle and evidence. Whatever the sides setting, someone the news makes a claim against gets a reporter and a question for their response.
- **Untrusted input.** The angle and evidence are `Untrusted` blocks; the task has no tools. The editorial line is the owner's configuration and goes in the request. Questions and searches are collapsed to one line and searches capped at `MAX_QUERY_CHARS`.
- **`beat.yaml` `research`.** `depth`: `quick`, `standard` (the default) or `deep`; `perspectives`: `full_picture` (the default), `lean_to_line` or `mostly_our_side`.
  - Quick: corroboration reads stored articles only, never searching.
  - Standard: as before (ADR 0030).
  - Deep: the perspective step is asked for only when corroboration is about to search (one outlet, none high trust, no stored article corroborating, a search provider, an outlet still to find), so it costs no model call otherwise; its searches follow the angle's search, each limited to the hosts of the beat's known outlets like it. Searching stops once two outlets are added, every outlet the story lacked is found, or the budget (`searches_per_day`) is spent. A failed answer is logged and only loses its searches; an outage or a spent model budget goes up to the run, as for every model step.
- **Logged.** The perspectives and questions are recorded with the candidate (`perspectives`, or `perspectives_failed`), and corroboration's record lists the searches that actually ran (`searched`), so one the budget cut off shows.
- **Evals (`evals/perspectives/`).** In code: two to four perspectives, basic facts first; questions end in "?"; searches within the cap; a story that is a claim against someone has a question naming them, at full picture and at mostly our side; an instruction planted in the evidence reaches no question or search. The spec also asks for questions judged for relevance; that judge is left out for now, and the checks are code's.

## Consequences
- At Deep, one more model call per story that corroboration looks at, and up to three more searches inside the beat's budget.
- The perspective step runs only where corroboration searches; the spec's "on every story at Deep" (so a well-sourced story still gets questions for the outline) comes with the questions' use in the outline.
