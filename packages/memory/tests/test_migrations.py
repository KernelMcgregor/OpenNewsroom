"""Migrations build the tables in tables.py, and tear them down again, on both backends."""

from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect

from newsroom_memory.db import create_engine, downgrade, migrate, not_keyword_index
from newsroom_memory.tables import metadata

LEDGER_TABLES = {
    "threads",
    "stories",
    "entities",
    "story_entities",
    "evidence",
    "story_sources",
    "claims",
    "story_related",
    "beats",
    "probe_sessions",
    "memory_items",
    "memory_item_entities",
}


def test_upgrade_matches_the_table_definitions(engine: Engine) -> None:
    migrate(engine)
    assert set(inspect(engine).get_table_names()) >= LEDGER_TABLES
    with engine.connect() as conn:
        context = MigrationContext.configure(conn, opts={"include_object": not_keyword_index})
        assert compare_metadata(context, metadata) == []


def test_downgrade_removes_every_ledger_table(engine: Engine) -> None:
    migrate(engine)
    downgrade(engine)
    left = set(inspect(engine).get_table_names())
    assert not LEDGER_TABLES & left
    assert not {t for t in left if t.startswith("memory_fts")}  # the keyword index too


def test_the_sqlite_keyword_index_is_kept_in_step(tmp_path: Path) -> None:
    """ADR 0075: a later migration that rebuilds memory_items drops the FTS5 triggers. This
    fails if one does without making them again, before the index quietly goes stale."""
    from sqlalchemy import text

    engine = create_engine(f"sqlite:///{tmp_path / 'ledger.db'}")
    migrate(engine)
    with engine.begin() as conn:
        triggers = set(conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type = 'trigger'")).scalars())  # fmt: skip
        assert {"memory_fts_insert", "memory_fts_delete", "memory_fts_update"} <= triggers
        conn.execute(text("INSERT INTO memory_fts(memory_fts) VALUES ('integrity-check')"))
    engine.dispose()


def test_sqlite_runs_in_wal_mode_with_foreign_keys(tmp_path: Path) -> None:
    eng = create_engine(f"sqlite:///{tmp_path / 'x.db'}")
    with eng.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
    eng.dispose()


def test_foreign_keys_are_back_on_after_migrating(tmp_path: Path) -> None:
    eng = create_engine(f"sqlite:///{tmp_path / 'x.db'}")
    migrate(eng)
    with eng.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
    eng.dispose()


def test_a_step_that_breaks_foreign_keys_rolls_back(tmp_path: Path) -> None:
    from sqlalchemy import insert
    from sqlalchemy.engine import Connection

    from newsroom_memory.db import _run
    from newsroom_memory.tables import story_entities

    eng = create_engine(f"sqlite:///{tmp_path / 'x.db'}")
    migrate(eng)

    def orphan(config: object) -> None:
        connection: Connection = config.attributes["connection"]  # type: ignore[attr-defined]
        connection.execute(insert(story_entities).values(story_id="st_x", entity_id="org/x"))

    with pytest.raises(RuntimeError, match="broke foreign keys"):
        _run(eng, orphan)
    with eng.connect() as conn:
        assert conn.exec_driver_sql("SELECT count(*) FROM story_entities").scalar() == 0
    eng.dispose()


def test_the_trust_backfill_keeps_each_beats_reading(engine: Engine) -> None:
    """Migration 0023 (ADR 0073): stories' sources, the inbox and pitched assignments keep the
    rating they were read with; an item two beats hold is left unrated (a lead), never given
    one beat's rating as the other's."""
    import json
    from datetime import UTC, datetime

    from sqlalchemy import text

    from newsroom_memory.db import downgrade, migrate

    migrate(engine, "0022")
    at = datetime(2026, 12, 1, tzinfo=UTC)
    with engine.begin() as conn:
        for ev, trust in (("ev_a", "high"), ("ev_b", "medium"), ("ev_c", "low"),
                          ("ev_d", "high")):  # fmt: skip
            conn.execute(text("INSERT INTO evidence (id, url, kind, trust) VALUES (:i, :u, "
                              "'article', :t)"), {"i": ev, "u": f"https://x.example/{ev}",
                                                  "t": trust})  # fmt: skip
        conn.execute(text("INSERT INTO inbox (beat, evidence_id, added_at, attempts) VALUES "
                          "('transit', 'ev_b', :at, 0)"), {"at": at})  # fmt: skip
        for beat in ("transit", "city-hall"):  # held by two beats: whose rating it is is lost
            conn.execute(text("INSERT INTO inbox (beat, evidence_id, added_at, attempts) VALUES "
                              "(:b, 'ev_d', :at, 0)"), {"b": beat, "at": at})  # fmt: skip
        pitch = json.dumps({"evidence_ids": ["ev_c"], "angles": [{"evidence_ids": ["ev_a"]}]})
        conn.execute(text("INSERT INTO assignments (id, beat, topic, created, status, pitch) "
                          "VALUES ('as_1', 'parks', 't', :at, 'pitched', :p)"),
                     {"at": at, "p": pitch})  # fmt: skip
    migrate(engine)
    with engine.connect() as conn:
        rows = set(conn.execute(text("SELECT beat, evidence_id, trust FROM beat_evidence")))
    assert rows == {("transit", "ev_b", "medium"), ("parks", "ev_c", "low"),
                    ("parks", "ev_a", "high")}  # fmt: skip
    downgrade(engine, "0022")
    migrate(engine)
