"""Migrations build the tables in tables.py, and tear them down again, on both backends."""

from pathlib import Path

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
