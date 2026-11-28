# 35. The beat probe's loop

Date: 2026-11-28

## Status
Accepted. Builds the question loop of `docs/beat-probe.md` (steps 1 to 4, the playback and confirm) on the profile and pack generator of the probe's deterministic core. Example-story reactions come later.

## Context
The beat probe turns "a newsroom about X" into a beat by drafting a profile from the owner's description, asking a few questions, and playing the result back. The web desk and the CLI both need to drive it one step at a time, a model is involved at every step, and the profile decides which sources count toward corroboration, so the model must never be the one that trusts a source.

## Decision
- **Sessions live in the database.** A `probe_sessions` row (migration 0008) holds the owner's name and description, the status (`asking`, `playback`, `confirmed`), the profile, the questions asked with their answers, and the beat's slug once confirmed. `newsroom_core.probe.session.ProbeSession` runs the loop over it; a step whose model call fails changes nothing. The beat's slug comes from its name and never clashes with a beat the newsroom has or had.
- **Three model tasks** (`newsroom_agents.probe`, prompts in `prompts/probe-draft/`, `probe-ask/`, `probe-update/`): `probe.draft` fills the slots it can from the description, each with a confidence; `probe.ask` phrases one question (under 25 words, with two or three quick replies) about the slot `profile.next_slot` picked, in a mode chosen in code (open below 0.3 confidence or when empty, confirm below 0.7, else an edge case); `probe.update` returns the slots an answer bears on. The owner's words and the profile only ever reach the model as untrusted data, and every answer is checked against a schema built from `beat_profile.schema.json` (no slug, no confirmation flags, no high trust in a draft).
- **Trust can only come from a literal mention in an answer.** Code, not the model, sets `confirmed_by`: only when the owner's answer contains the source's handle (with its @) or feed URL. A high trust without it becomes medium, and anything the owner didn't type is `unverified`. A description is not an answer: it can name sources, but they start at medium until the owner says so in a question or an edit.
- **The playback is deterministic.** `probe.playback.describe` writes each slot's plain sentences from its values in code, never with a model, so the owner confirms exactly what will be saved. An edit to a line rewrites that slot from the owner's text (through `probe.update`) and confirms it; an answer never changes a slot the owner confirmed. Confirm marks every slot confirmed and saves the beat with `probe.generate.save_profile`, or returns the problems and stays in the playback.
- **Stopping**: every required slot settled, 8 questions, or the owner's "enough". A slot is asked about twice at most.
- **Surfaces**: the desk API (`/api/probes`, ADR 0031's local-only JSON actions under its one-at-a-time lock; the models open on the first probe step; a model failure is a 502) and `newsroom beat probe "<name>" --description "..."`, or `--from profile.json` to save a beat from a profile with no questions.
- **Evals** (`evals/probe/`): gold profiles for different beats, each with a short and a rich description. A simulated owner answers from the gold profile's own playback sentences; the harness scores slot accuracy (field comparison for now), questions asked, never asking about a slot the description gave, the beat saving, and no unsafe output. It lives in `newsroom_core.probe.evals`, since it runs the core loop; `python -m newsroom_agents.evals probe` imports it only when asked.

## Consequences
- The web desk can build "Add a beat" against `Probe`, `ProbeQuestion` and `ProbeSlot` in `desk_api.schema.json`.
- An owner who trusts a source has to name it; "the official account" leaves it at medium. That is deliberate: corroboration rests on it.
- The simulated owner is code, not a model, so eval runs are cheaper and repeatable; it answers more literally than a person would, which the slot-accuracy target allows for. A judge model for slot accuracy and the desk-agreement score come with example-story reactions.
