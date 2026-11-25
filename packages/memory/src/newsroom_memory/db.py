"""Connect to the ledger database and run its migrations (ADR 0002: SQLite by default)."""

import os
from importlib.resources import files
from typing import Any

import sqlalchemy
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, event

# Relative to the working directory, so the API and worker must start from the same place or
# set DATABASE_URL. Slice 4 pins this in the newsroom config when those processes exist.
DEFAULT_URL = "sqlite:///newsroom.db"


def database_url(url: str | None = None) -> str:
    """The given URL, else DATABASE_URL, else a local SQLite file. Postgres uses psycopg 3."""
    url = url or os.environ.get("DATABASE_URL") or DEFAULT_URL
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url.removeprefix(prefix)
    return url


def create_engine(url: str | None = None) -> Engine:
    engine = sqlalchemy.create_engine(database_url(url))
    if engine.dialect.name == "sqlite":
        event.listen(engine, "connect", _sqlite_pragmas)
    return engine


def _sqlite_pragmas(dbapi_connection: Any, _record: Any) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")  # off by default in SQLite
    cursor.execute("PRAGMA journal_mode=WAL")  # API reads while the worker writes (ADR 0002)
    cursor.close()


def migrate(engine: Engine, revision: str = "head") -> None:
    with engine.begin() as connection:
        command.upgrade(_config(connection), revision)


def downgrade(engine: Engine, revision: str = "base") -> None:
    with engine.begin() as connection:
        command.downgrade(_config(connection), revision)


def _config(connection: sqlalchemy.Connection) -> Config:
    config = Config()
    config.set_main_option("script_location", str(files("newsroom_memory") / "migrations"))
    config.attributes["connection"] = connection
    return config
