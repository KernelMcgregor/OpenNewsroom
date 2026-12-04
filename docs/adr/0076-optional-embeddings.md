# 76. Optional embeddings: LiteLLM only, sqlite-vec and pgvector, embed what was used

Date: 2026-12-04

## Status
Accepted. Step 9 of `docs/memory.md`'s build order (epic #151). Built: the vector store and the embedders (#231, part 1). Next: embedding after each sweep, the setting and `newsroom memory embed` (#231, part 2); meaning search in Recall, compared in the recall eval (#232).

## Context
`docs/memory.md` Part 2 makes embeddings optional: keyword and entity recall always work, including offline and on the Claude Code backend, and meaning search turns on when an embedding model is set. Part 1: keep everything, embed what was used. Each vector records the model and size that made it, so changing models re-embeds rather than mixing. The owner's decision (2026-12-03, #151): embeddings through LiteLLM only, with no bundled model and no new dependency; a local model goes through LiteLLM too.

## Research
- **sqlite-vec** (https://alexgarcia.xyz/sqlite-vec/, already a dependency): `vec0` virtual tables need a fixed dimension at creation. The scalar `vec_distance_cosine(a, b)` works on plain float32 blobs of any size. The extension loads per connection (`sqlite_vec.load`) on a Python that allows extension loading (uv's managed Pythons do; ADR 0002).
- **pgvector** (https://github.com/pgvector/pgvector): a `vector` column may have no fixed dimension, compared with `<=>` (cosine distance). HNSW and IVFFlat indexes need a fixed dimension. Values can be written as text (`'[1,2,3]'::vector`), so no Python package is needed beyond psycopg.
- **LiteLLM** (https://docs.litellm.ai/docs/embedding/supported_embedding): `litellm.embedding(model=, input=[...])` reaches hosted and local providers (OpenAI, Cohere, Voyage, Ollama and more) and returns `data[i].embedding` with an `index`.

## Decision: the vector store and the embedders (#231, part 1)
- **`memory_vectors`** (migration 0026): one row per chunk of an item, with its model, size, a hash of the text embedded, and when.
  - The vector is each backend's own column: a float32 blob on SQLite, a dimensionless pgvector `vector` on Postgres (the migration enables the extension). Alembic's comparison skips it (`db.KEYWORD_INDEX`).
  - Deleting an item deletes its vectors.
- **Search** (`VectorStore.nearest`) is an exact scan by cosine distance within one model's vectors of one size, with Recall's own filters (beat, kind, date, current facts only). It only covers what's still used, and an item is as near as its nearest chunk. An approximate index needs a fixed size per model; at a newsroom's archive size a scan is fast enough, and the index can come when an archive needs it.
- **What's embedded** (`VectorStore.pending`): stories, research notes, outlines, perspective questions, and evidence a story cited. Never uncited evidence (keyword and entity only) or a fact (keyword only, as `docs/memory.md`'s table says).
  - Text is cut into chunks of 1,200 characters that overlap by about 200, at most 20, with the title leading the first.
  - An item waits when this model has no vector for its current text, so changed text re-embeds.
- **One model at a time per item:** saving an item's vectors replaces any it had, from any model. A model's vectors are all one size, and a vector of zeros is refused.
- **`newsroom_agents.embeddings`:**
  - `LiteLLMEmbedder(model)` embeds in batches of 32 and puts the vectors back in the order asked. A provider failure is `ModelUnavailable`; a reply that isn't one vector per text is `ModelError`.
  - `FakeEmbedder(dims)` (`fake/N`) hashes words into slots: fixed, offline, for tests and the recall eval in CI.
  - `open_embedder` reads `NEWSROOM_EMBEDDING_MODEL`; unset means off.

## Consequences
- Nothing embeds yet: part 2 runs it after each sweep, never on the publish path.
- Meaning search joins Recall's fusion in #232.
