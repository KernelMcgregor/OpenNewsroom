# 76. Optional embeddings: LiteLLM only, sqlite-vec and pgvector, embed what was used

Date: 2026-12-04

## Status
Accepted. Step 9 of `docs/memory.md`'s build order (epic #151). Built: the vector store and the embedders, embedding after each sweep, the setting and `newsroom memory embed` (#231). Meaning search in Recall, compared in the recall eval (#232). Step 9 is done.

## Context
`docs/memory.md` Part 2 makes embeddings optional: keyword and entity recall always work, including offline and on the Claude Code backend, and meaning search turns on when an embedding model is set. Part 1: keep everything, embed what was used. Each vector records the model and size that made it, so changing models re-embeds rather than mixing. The owner's decision (2026-12-03, #151): embeddings through LiteLLM only, with no bundled model and no new dependency; a local model goes through LiteLLM too.

## Research
- **sqlite-vec** (https://alexgarcia.xyz/sqlite-vec/, already a dependency): `vec0` virtual tables need a fixed dimension at creation. The scalar `vec_distance_cosine(a, b)` works on plain float32 blobs of any size. The extension loads per connection (`sqlite_vec.load`) on a Python that allows extension loading (uv's managed Pythons do; ADR 0002).
- **pgvector** (https://github.com/pgvector/pgvector): a `vector` column may have no fixed dimension, compared with `<=>` (cosine distance). HNSW and IVFFlat indexes need a fixed dimension. Values can be written as text (`'[1,2,3]'::vector`), so no Python package is needed beyond psycopg.
- **LiteLLM** (https://docs.litellm.ai/docs/embedding/supported_embedding): `litellm.embedding(model=, input=[...])` reaches hosted and local providers (OpenAI, Cohere, Voyage, Ollama and more) and returns `data[i].embedding` with an `index`.

## Decision: the vector store and the embedders (#231, part 1)
- **`memory_vectors`** (migration 0026): one row per chunk of an item, with its model, size, a hash of the text embedded, and when.
  - The vector is each backend's own column: a float32 blob on SQLite, a dimensionless pgvector `vector` on Postgres (the migration enables the extension). Alembic's comparison skips it (`db.BACKEND_OWN`).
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

- **Postgres needs pgvector,** as the hosted stack always has (CLAUDE.md, ADR 0002). The migration uses the extension if it's there and tries to make it if not. A role that can't make it stops with a plain message (ask the database's owner to run `CREATE EXTENSION vector`), never a stack trace. SQLite loads sqlite-vec on every connection where the Python allows it; where it can't, vectors say so plainly when they're used, and keyword and entity recall work as ever.
- **What can't be compared is never kept:** a vector with a NaN, or of zeros, is refused; blank text makes no chunks and never waits; a query with no direction finds nothing.
- **A model whose size changes under the same name** (a local model updated under its tag, or a size option changed) has its old vectors replaced: all its items wait again, never blocked.
- **The tail of a very long cited page,** past 20 chunks (about 24,000 characters), isn't embedded: it stays findable by keyword and entity.
- **A request that was wrong** (too long, no such model, a bad key) is an error. Only a provider that can't be reached is "unavailable", which callers may retry later.

## Decision: embedding after each sweep (#231, part 2)
- **`newsroom_core.embedding.embed_due`** embeds what waits for the embedder's model, at most 100 items a sweep, so an archive catches up over a few sweeps and never holds one up.
  - It runs at the very end of `run_once`, after the sweep's stories are queued (and published on their own, where a beat allows), so nothing on the publish path waits on it.
  - It runs under a newsroom-wide lock (`locks/embed.lock`), so two beats' sweeps never embed the same items twice.
  - A provider that can't be reached (or takes more than 60 seconds) stops it until the next sweep.
  - A wrong setup (no such model, a bad key, no permission: LiteLLM's NotFound, Authentication and PermissionDenied errors) stops it too, said as "check the model name and its key".
  - An item the provider refuses (too long for its context, say) is skipped and said, and the rest go on, however many are refused. Refused items aren't remembered across sweeps yet (#279).
  - It runs on full sweeps only, never the fast lane. It takes no new item after two minutes (the limit is checked between items, so one more call of up to 60 seconds can run past it), leaving the rest for the next sweep.
  - Errors are said with any key redacted. An unexpected fault is the sweep's error, recorded by its type only (its text may hold data), and never costs the sweep its stories or its record.
  - `newsroom run --offline` (the demo and test path) doesn't embed.
  - **What leaves the machine:** with a hosted embedding model, the text of what was used goes to that provider: stories, research, and cited evidence (scraped text). A local model through LiteLLM (Ollama) keeps it on the machine.
- **The setting:** `NEWSROOM_EMBEDDING_MODEL`, in Settings' Memory group (#298, ADR 0078) (and `newsroom settings set`). It's a LiteLLM model name, checked like the other model names; empty means off. A hosted one needs its provider's key in the environment. A running scheduler reads the saved settings again at every sweep, so a new setting applies without a restart.
- **`newsroom memory embed [--limit]`** does the same now, under the same lock. It says so when meaning search is off.
- Spend on a hosted embedding model isn't counted in a beat's daily model budget yet: it's small, at most 100 items a sweep (#278).

## Decision: meaning search in Recall (#232)
- **`Recall(engine, embedder=…)`:** with an embedder, the query is embedded, and the items nearest it among that model's vectors are a fourth ranked list, `meaning`, in the rank fusion. The same beat, date and kind filters apply, and current facts only. Our own work, the beat rules and the labels are as for any result.
  - **Only what's near:** an item counts within a cosine distance of 0.6 (0 is the same direction, 1 unrelated). The nearest of nothing in common is still "nearest", and would otherwise pad every search. Real models put related texts at about 0.4 to 0.6 and unrelated ones at 0.8 or more; a live eval run is where this gets tuned.
  - **Half weight:** meaning finds paraphrases but also the merely related, so it adds candidates without outvoting what the words and the names agree on. In the eval, at weight 1 the mixed MRR fell from 0.79 to 0.58; at 0.5 it holds at 0.79.
  - **A query waits 5 seconds** for its vector (a sweep's embedding waits 60), then goes without. The timeout is LiteLLM's, per call: a provider client that retries can take a little longer.
- **Without one, or when it fails** (a provider down, a refusal, no sqlite-vec), meaning is left out of that search, and keyword and entity links work as ever, so search never fails because meaning did. `last_note` says why, by the error's type only (a provider's message can quote a key). The CLI prints it, and the API sends it as the `X-Recall-Note` header.
- **`found_by` gains `meaning`** (`MemoryPassage` too). `newsroom memory search` and `/api/memory/search` use the embedding model set.
- **The recall eval** embeds its corpus, on its own database, and adds two modes:
  - `meaning` alone;
  - `all`: keyword, entity links and meaning together.

  A case must pass with `all` as with `both`, so meaning joining never pushes a gold item out of the first ten.
  - CI uses the fixed fake (`fake/64`, hashed words), with the generated noise cited so it's embedded too. It shows that meaning joining keeps every gold item in the first ten and costs mean MRR at most 0.1 (asserted), but it can't show paraphrases.
  - A live run with `NEWSROOM_EMBEDDING_MODEL` set measures the real thing: `uv run python -m newsroom_agents.evals recall`.

## Consequences
- Nothing embeds yet: part 2 runs it after each sweep, never on the publish path.
- During a switch to a new model, an item not yet re-embedded is found by keyword and entity only, until it's re-embedded. Running another model against the live database (a trial) replaces the vectors it embeds: try models on a copy. The recall eval uses its own database.
- `pending` reads every used item's text to see what changed; a stored hash on the item would avoid that (#276).
- Meaning search joins Recall's fusion in #232.
