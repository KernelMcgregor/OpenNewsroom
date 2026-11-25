"""Alembic environment for the ledger. Runs inside newsroom_memory.db.migrate(), or from the
alembic CLI with packages/memory/alembic.ini (uses DATABASE_URL, else local SQLite)."""

from alembic import context

from newsroom_memory.db import create_engine
from newsroom_memory.tables import metadata

config = context.config


def run() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        _run(connection)
        return
    engine = create_engine()
    with engine.begin() as conn:
        _run(conn)


def _run(connection: object) -> None:
    context.configure(
        connection=connection,  # type: ignore[arg-type]
        target_metadata=metadata,
        render_as_batch=True,  # SQLite needs table rebuilds for most ALTERs
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


run()
