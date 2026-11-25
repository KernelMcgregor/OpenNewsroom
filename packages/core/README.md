# packages/core

The pipeline and the per-story state machine (`candidate → planned → researched → drafted → verified → queued → published`, plus `rejected` and `merged`). Owns orchestration and logging of every transition. Must stay topic-agnostic.

Must not: contain topic-specific logic; anything subject-specific belongs in a beat pack.
