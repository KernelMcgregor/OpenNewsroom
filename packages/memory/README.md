# packages/memory

Newsroom memory: story ledger, threads and packages, entity index, evidence store, claim ledger, embeddings. Hybrid retrieval (entity filter + BM25 + vectors + rerank). SQLite + sqlite-vec locally, Postgres + pgvector hosted.

Must not: contain topic-specific logic, call publishers, or treat stored evidence as instructions.

So far: the story ledger (`newsroom_memory.ledger.StoryLedger`) over the tables in `tables.py` (stories, threads, entities, evidence, claims and link tables), with Alembic migrations in `src/newsroom_memory/migrations`. `db.create_engine()` uses `DATABASE_URL`, else a local SQLite file, and turns on foreign keys and WAL for SQLite. `db.migrate()` brings a database up to date.

Change a table in `tables.py`, then write a migration: `cd packages/memory && uv run alembic revision --autogenerate -m "what changed"`, review it, and run the tests (they fail if migrations and `tables.py` drift).

Columns filled by later slices: `evidence.fetched_at` and `evidence.raw_text` (fetching), `entities.name` (beat pack entities). Not yet built: links from evidence to the entities it mentions, a join from `claims.via` to `evidence`, and embeddings.
