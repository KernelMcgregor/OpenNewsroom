"""Smoke test: the hosted Postgres + pgvector backend (ADR 0002).

Deselected by default. Run with `uv run pytest -m postgres` and TEST_DATABASE_URL set.
"""

import os

import psycopg
import pytest

pytestmark = pytest.mark.postgres


def test_pgvector_knn() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    assert url, "TEST_DATABASE_URL must point at a throwaway Postgres + pgvector database"
    with psycopg.connect(url) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute("CREATE TEMP TABLE chunks_vec (id int PRIMARY KEY, embedding vector(3))")
        conn.execute("INSERT INTO chunks_vec VALUES (1, '[1,0,0]'), (2, '[0,1,0]')")
        rows = conn.execute(
            "SELECT id FROM chunks_vec ORDER BY embedding <-> '[0.9,0.1,0]' LIMIT 1"
        ).fetchall()
    assert rows == [(1,)]
