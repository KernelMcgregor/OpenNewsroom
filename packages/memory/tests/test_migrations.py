"""Migrations build the tables in tables.py, and tear them down again, on both backends."""

from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect

from newsroom_memory.db import create_engine, downgrade, migrate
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
}


def test_upgrade_matches_the_table_definitions(engine: Engine) -> None:
    migrate(engine)
    assert set(inspect(engine).get_table_names()) >= LEDGER_TABLES
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []


def test_downgrade_removes_every_ledger_table(engine: Engine) -> None:
    migrate(engine)
    downgrade(engine)
    assert not LEDGER_TABLES & set(inspect(engine).get_table_names())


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
