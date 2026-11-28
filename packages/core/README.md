# packages/core

The pipeline and the per-story state machine (`candidate → planned → researched → drafted → verified → queued → published`, plus `rejected` and `merged`). Owns orchestration and logging of every transition. Must stay topic-agnostic.

Must not: contain topic-specific logic; anything subject-specific belongs in a beat pack.

Also owns the story format (`newsroom_core.storyfile`). A story's ledger row is the source of truth (ADR 0033); `validate_story` checks it against the story schema before every save. `export_story` writes a live story's markdown copy; `load_story`, `save_story`, `parse_story` and `render_story` read and write that format, keeping the body byte for byte.

Also owns beats (ADR 0034): `newsroom_core.beats.BeatLibrary` stores, lists, imports and exports the newsroom's beats, and `newsroom_core.beatpack.build_pack` checks any beat's configuration, from a row or a pack folder (`load_beat`), reporting every problem with its file and field, reading YAML through `newsroom_core.safeyaml`. Entity resolution lives in `packages/memory`, so the agents can use it without depending on core.

The pipeline (`newsroom_core.pipeline.Pipeline`) takes one candidate through desk, writer and verifier (with up to two revisions) to a stored story (its ledger row), logging every transition (`newsroom_memory.events`). Every story ends `queued`; a person approves it, or the publish gate does for a clean, backed story on a beat that turns it on (ADRs 0008, 0022). A story still failing after two revisions is queued as blocked.

Also owns the beat probe's deterministic core (`newsroom_core.probe`, docs/beat-probe.md): the beat profile (`packages/schema` `beat_profile.schema.json`), which slot to ask about next (`probe.profile.next_slot`), and the beat a confirmed profile becomes (`probe.generate.pack_from_profile`, saved by `probe.generate.save_profile`), from fixed templates with safe defaults (`approval: queue`, example budgets, high trust only for a source the user named). No model calls.
