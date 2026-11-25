"""Smoke test: the zero-setup SQLite backend has everything retrieval needs (ADR 0002)."""

import sqlite3
import struct
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlite_vec


def _vec(*values: float) -> bytes:
    return struct.pack(f"{len(values)}f", *values)


@pytest.fixture
def db(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(tmp_path / "newsroom.db")
    conn.enable_load_extension(True)
    sqlite_vec.load(conn)
    conn.enable_load_extension(False)
    yield conn
    conn.close()


def test_wal_mode(db: sqlite3.Connection) -> None:
    (mode,) = db.execute("PRAGMA journal_mode=WAL").fetchone()
    assert mode == "wal"


def test_fts5_bm25(db: sqlite3.Connection) -> None:
    db.execute("CREATE VIRTUAL TABLE chunks_fts USING fts5(text)")
    db.executemany(
        "INSERT INTO chunks_fts(rowid, text) VALUES (?, ?)",
        [(1, "transit budget vote moves to March 12"), (2, "parks plan approved")],
    )
    rows = db.execute(
        "SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH 'transit budget' ORDER BY rank"
    ).fetchall()
    assert rows == [(1,)]


def test_vec0_knn(db: sqlite3.Connection) -> None:
    db.execute("CREATE VIRTUAL TABLE chunks_vec USING vec0(embedding float[3])")
    db.executemany(
        "INSERT INTO chunks_vec(rowid, embedding) VALUES (?, ?)",
        [(1, _vec(1, 0, 0)), (2, _vec(0, 1, 0))],
    )
    rows = db.execute(
        "SELECT rowid FROM chunks_vec WHERE embedding MATCH ? AND k = 1",
        (_vec(0.9, 0.1, 0),),
    ).fetchall()
    assert rows == [(1,)]
