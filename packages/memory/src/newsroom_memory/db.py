"""Connect to the ledger database and run its migrations (ADR 0002: SQLite by default)."""

import contextlib
import os
import sqlite3
from collections.abc import Callable
from importlib.resources import files
from typing import Any

import sqlalchemy
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, event

# Relative to the working directory, so the API and worker must start from the same place or
# set DATABASE_URL. Slice 4 pins this in the newsroom config when those processes exist.
DEFAULT_URL = "sqlite:///newsroom.db"


# What each backend keeps its own way beside memory_items, made in the migration and not in
# tables.py: the keyword index (ADR 0075: SQLite's FTS5 table and its shadow tables, Postgres's
# generated tsvector column and its GIN index) and the vectors' column (ADR 0076). Left out
# when comparing tables.py with the database.
BACKEND_OWN = ("search", "ix_memory_items_search", "embedding")  # and memory_fts, memory_fts_*


def not_keyword_index(obj: Any, name: str | None, type_: str, reflected: bool,
                      compare_to: Any) -> bool:  # fmt: skip
    """Alembic's include_object: everything but the keyword index's own objects."""
    name = name or ""
    return not (name in BACKEND_OWN or name == "memory_fts" or name.startswith("memory_fts_"))


def database_url(url: str | None = None) -> str:
    """The given URL, else DATABASE_URL, else a local SQLite file. Postgres uses psycopg 3."""
    url = url or os.environ.get("DATABASE_URL") or DEFAULT_URL
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url.removeprefix(prefix)
    return url


def _know_vector_type() -> None:
    """Reflection names pgvector's column type (it's ours, made in migration 0026), so reading
    the schema back never warns about a type it doesn't know."""
    from sqlalchemy.dialects.postgresql.base import ischema_names
    from sqlalchemy.types import NullType

    ischema_names.setdefault("vector", NullType)


_know_vector_type()


def create_engine(url: str | None = None) -> Engine:
    engine = sqlalchemy.create_engine(database_url(url))
    if engine.dialect.name == "sqlite":
        event.listen(engine, "connect", _sqlite_pragmas)
    return engine


def _sqlite_pragmas(dbapi_connection: Any, _record: Any) -> None:
    _load_sqlite_vec(dbapi_connection)
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")  # off by default in SQLite
    cursor.execute("PRAGMA journal_mode=WAL")  # API reads while the worker writes (ADR 0002)
    cursor.close()


def _load_sqlite_vec(dbapi_connection: Any) -> None:
    """sqlite-vec on every connection, for meaning search (ADR 0076). A Python built without
    extension loading still works: vectors are then unavailable, said where they're used."""
    try:
        import sqlite_vec

        dbapi_connection.enable_load_extension(True)
        sqlite_vec.load(dbapi_connection)
    except (AttributeError, ImportError, sqlite3.OperationalError):
        pass
    finally:  # never left on: SQL's own load_extension() stays out of reach
        with contextlib.suppress(AttributeError, sqlite3.OperationalError):
            dbapi_connection.enable_load_extension(False)


def migrate(engine: Engine, revision: str = "head") -> None:
    _run(engine, lambda config: command.upgrade(config, revision))


def downgrade(engine: Engine, revision: str = "base") -> None:
    _run(engine, lambda config: command.downgrade(config, revision))


def _run(engine: Engine, step: Callable[[Config], None]) -> None:
    """Run a migration step in one transaction. SQLite rebuilds a table to alter it, which
    foreign keys would block, so they're off during the step and checked before commit."""
    with engine.connect() as connection:
        is_sqlite = engine.dialect.name == "sqlite"
        raw = connection.connection.dbapi_connection
        if is_sqlite and raw is not None:
            raw.execute("PRAGMA foreign_keys=OFF")  # outside a transaction, or SQLite ignores it
        try:
            with connection.begin():
                step(_config(connection))
                if is_sqlite:
                    broken = connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
                    if broken:
                        raise RuntimeError(f"migration broke foreign keys: {broken}")
        finally:
            if is_sqlite and raw is not None:
                raw.execute("PRAGMA foreign_keys=ON")


def _config(connection: sqlalchemy.Connection) -> Config:
    config = Config()
    config.set_main_option("script_location", str(files("newsroom_memory") / "migrations"))
    config.attributes["connection"] = connection
    return config
