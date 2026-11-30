# 44. Auto-write: a story can wait after its research

Date: 2026-11-29

## Status
Accepted. Step 4 of `docs/beat-settings.md`, first half: the engine and the CLI. The desk's side (Ready to write in Needs you, a Write article button, editing the outline) follows in its own change.

## Context
Every story now keeps research notes and an outline (ADRs 0041, 0042). `docs/beat-settings.md` lets an owner stop there: with auto-write off, the agents research and outline a story, and a person decides when it's written.

## Decision
- **The setting:** `writing.auto_write` in `beat.yaml`, on by default. The beat probe never infers it (it joins the never-inferred list in step 8).
- **A new status, `ready_to_write`.** With auto-write off, the pipeline stops after the outline. It saves the story's row with the angle as its headline, its evidence as sources, no claims and no body, and logs `ready_to_write`. `story_research` gains `plan` (migration 0012): the desk's decision, the story's entities, thread, thinness and what corroboration did. It's what Write article needs to pick up where research stopped. The status joins the story file's enum without a version bump: a waiting story is never exported or published, and step 5 bumps `schema_version` with `author` anyway.
- **It counts toward the day's cap**, so turning auto-write off never makes the desk pitch more. It counts as coverage, so its evidence can't start a second story. It can't be what a follow-up follows until it's written.
- **Write article** (`Pipeline.write_ready`; `newsroom_core.run.write_ready`; `newsroom queue write <id> [--outline file.json]`) rebuilds the brief from the plan. Records are read fresh, because facts about the present come from fact sources at write time. It uses the stored notes and outline, or a person's edit of the outline; an edit may only cite the story's own evidence and records. Then the writer, the editor pass, the verifier and the queue run as for any story, under the same model budget. The story keeps its id and its `created` time, so it counts on the day it was researched. It logs `writing`. The publish gate then applies as it would have in the sweep (ADR 0022). A person's edited outline is held to the same exact-quote check as the model's (ADR 0042). If writing fails, even after the written story was saved, it logs `write_failed` and the waiting row comes back, so a person can try again; an unreadable stored plan is refused with a plain error. Only a `ready_to_write` story can be written, and its plan stays with its research once it is.
- **Letting one go:** `newsroom queue reject` works on a waiting story, which frees its evidence and its place in the day's cap.
- **The CLI:** `newsroom run` reports "ready to write" stories. `newsroom queue list` lists them, marked when their research is over a day old. `assign pick` on a beat with auto-write off ends ready to write too.

## Consequences
- A waiting story's row exists before its copy does. Anything that reads stories by status must decide whether it wants `ready_to_write`; the desk API's list doesn't show it until step 4b.
- An older engine on the same home can't read a `ready_to_write` row; run one engine version per home.
- Writing later can take longer than in a sweep, and it runs where the person asks (CLI now, the desk next), under the same per-beat lock.
