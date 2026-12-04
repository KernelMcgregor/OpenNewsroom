# packages/memory

Newsroom memory: story ledger, threads and packages, entity index, evidence store, claim ledger, embeddings. Hybrid retrieval (entity filter + BM25 + vectors + rerank). SQLite + sqlite-vec locally, Postgres + pgvector hosted.

Must not: contain topic-specific logic, call publishers, or treat stored evidence as instructions.

So far: the story ledger (`newsroom_memory.ledger.StoryLedger`, each story's row being the story, ADR 0033) and beat rows (`newsroom_memory.beats.BeatRecords`, ADR 0034) over the tables in `tables.py` (stories, threads, entities, evidence, claims, beats and link tables), with Alembic migrations in `src/newsroom_memory/migrations`. `db.create_engine()` uses `DATABASE_URL`, else a local SQLite file, and turns on foreign keys and WAL for SQLite. `db.migrate()` brings a database up to date.

Change a table in `tables.py`, then write a migration: `cd packages/memory && uv run alembic revision --autogenerate -m "what changed"`, review it, and run the tests (they fail if migrations and `tables.py` drift).

Columns filled by later slices: `evidence.fetched_at` and `evidence.raw_text` (fetching), `entities.name` (beat pack entities). Not yet built: links from evidence to the entities it mentions, a join from `claims.via` to `evidence`, and embeddings.

Also the entity index (`newsroom_memory.entities.EntityIndex`): `resolve("the mayor")` and `find_mentions(text)` from a beat pack's aliases.

The evidence store (`newsroom_memory.evidence.EvidenceStore`) keeps every fetched post and page once per URL (`ev_` + a URL hash), cleaned of control characters and capped at 100k characters. The first version fetched is the record. Migrations turn SQLite foreign keys off while they run and check them before committing.

`newsroom_memory.probes.ProbeStore` keeps beat probe sessions (ADR 0035), with the example stories shown for reactions (ADR 0036), until they're confirmed into a beat.

`newsroom_memory.usage.UsageLedger` records metered spend (X reads, model dollars) per beat per UTC day, for the budgets.

`newsroom_memory.inbox.Inbox` is each beat's inbox: evidence its desk hasn't decided on yet, which the scout builds candidates from. `newsroom_memory.sweeps.SweepLog` logs every sweep; the start of the last full X read is the X cursor (ADR 0012).

Memory and Recall (ADR 0075): `newsroom_memory.items.MemoryIndex` keeps each story, note, outline, question, fetched item and fact as a labelled memory item with a keyword index (FTS5 on SQLite, a tsvector on Postgres), filled as each store saves (`newsroom_memory.indexing`; `reindex` rebuilds it). `newsroom_memory.recall.Recall` searches it, keyword and entity links merged by reciprocal rank fusion, with no model call; another beat's item only informs unless this beat trusts its source. The facts ledger (`newsroom_memory.claims.FactLedger`, ADR 0074) keeps dated facts, superseded and retracted, never deleted.

Vectors (ADR 0076): `newsroom_memory.vectors.VectorStore` keeps embeddings of what was used (stories, research, cited evidence, in chunks), each with the model and size that made it, in sqlite-vec or pgvector, and finds the nearest by cosine distance with Recall's filters. It never calls a model: the embedder (`newsroom_agents.embeddings`, LiteLLM only) is the caller's.
