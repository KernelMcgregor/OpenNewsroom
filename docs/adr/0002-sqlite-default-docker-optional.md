# 2. SQLite by default, Docker optional

Date: 2026-11-25

## Status
Accepted

## Context
The spec already names SQLite + sqlite-vec for local use and Postgres + pgvector for hosted use, but the build plan's Slice 1 made a `docker-compose.yml` with Postgres the local setup, and the spec said to keep everything runnable with `docker compose up`. For an open-source, self-hosted project, requiring Docker and a database server is the biggest drop-off point for new users and contributors.

Everything the memory and retrieval design needs works in a single SQLite file: FTS5 for BM25, sqlite-vec for vector search, plain tables for entity tags and dates, and Python for merging and reranking. This was checked on Python 3.12 with sqlite-vec 0.1.9. sqlite-vec searches by brute force, which is fast enough for one beat's archive, and SQLite allows one writer at a time, which suits a single worker.

## Decision
- SQLite + sqlite-vec is the default backend. A fresh clone runs with `uv sync` and a `.env` file, with no Docker and no database server.
- Postgres + pgvector stays the hosted backend, behind the same storage interface and schema.
- `docker-compose.yml` is optional, for people who want Postgres locally. Nothing in setup, tests or docs may require it.
- CI runs the test suite on SQLite and again on Postgres + pgvector using a GitHub Actions service container, so the backends can't drift.
- Use the Python that `uv` installs; some system Python builds can't load SQLite extensions.

## Consequences
- Lower barrier to try and contribute; the README quick start has no Docker step.
- Storage code must stay backend-neutral; anything that uses a Postgres-only feature needs a SQLite path or a documented reason.
- Large or multi-user hosted installs should use Postgres (self-run or a managed host such as Neon or Supabase).
- Slice 1 adds a smoke test that loads sqlite-vec and runs an FTS5 query, so the no-Docker claim is enforced in CI, not just stated here.
- Dual-backend tests assert on which results come back (set membership, or order within a tolerance), never on raw scores: FTS5 BM25 and Postgres `ts_rank` score differently, and brute-force and pgvector ANN results can differ. Final ranking happens in the shared Python rerank step.
- SQLite runs in WAL mode, so the API can read while the worker writes. The worker is the only writer; anything that needs concurrent writers uses Postgres.
