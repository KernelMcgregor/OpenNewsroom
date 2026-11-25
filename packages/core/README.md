# packages/core

The pipeline and the per-story state machine (`candidate → planned → researched → drafted → verified → queued → published`, plus `rejected` and `merged`). Owns orchestration and logging of every transition. Must stay topic-agnostic.

Must not: contain topic-specific logic; anything subject-specific belongs in a beat pack.

Also owns story file IO (`newsroom_core.storyfile`): `load_story`, `save_story`, `parse_story` and `render_story`. They validate against the story schema on every read and write, and keep the body byte for byte.

Also owns beat pack loading (`newsroom_core.beatpack.load_beat`, which reports every problem with its file and field), reading YAML through `newsroom_core.safeyaml`. Entity resolution lives in `packages/memory`, so the agents can use it without depending on core.

The pipeline (`newsroom_core.pipeline.Pipeline`) takes one candidate through desk, writer and verifier (with up to two revisions) to a story file and ledger entry, logging every transition (`newsroom_memory.events`). While the verifier is v1, every story ends `queued` for a person, whatever the beat's approval mode (ADR 0008). A story still failing after two revisions is queued as blocked.
