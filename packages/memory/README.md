# packages/memory

Newsroom memory: story ledger, threads and packages, entity index, evidence store, claim ledger, embeddings. Hybrid retrieval (entity filter + BM25 + vectors + rerank). SQLite + sqlite-vec locally, Postgres + pgvector hosted.

Must not: contain topic-specific logic, call publishers, or treat stored evidence as instructions.
