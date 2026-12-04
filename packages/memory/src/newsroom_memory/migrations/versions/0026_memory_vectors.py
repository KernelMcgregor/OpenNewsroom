"""vectors for what was used, with the model and size that made each (issue #231, ADR 0076)

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-04 22:00:00.000000

The vector column is each backend's own: a float32 blob on SQLite (compared with sqlite-vec's
vec_distance_cosine), a pgvector `vector` on Postgres (compared with <=>). Neither has a fixed
size, since each model has its own; search is an exact scan within one model's vectors.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    postgres = op.get_bind().dialect.name == "postgresql"
    if postgres:
        _pgvector()
    # SQLite's vector is a float32 blob, made here; Postgres's is pgvector's, added below
    blob = [] if postgres else [sa.Column("embedding", sa.LargeBinary(), nullable=False)]
    op.create_table(
        "memory_vectors",
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("chunk", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("dims", sa.Integer(), nullable=False),
        sa.Column("text_hash", sa.String(), nullable=False),
        sa.Column("embedded_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["item_id"],
            ["memory_items.id"],
            name=op.f("fk_memory_vectors_item_id_memory_items"),
            ondelete="CASCADE",
        ),
        *blob,
        sa.PrimaryKeyConstraint("item_id", "chunk", name=op.f("pk_memory_vectors")),
    )
    with op.batch_alter_table("memory_vectors", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_memory_vectors_model"), ["model"], unique=False)
    if postgres:
        op.execute("ALTER TABLE memory_vectors ADD COLUMN embedding vector NOT NULL")


def _pgvector() -> None:
    """pgvector, which the hosted backend needs (CLAUDE.md, ADR 0002): there already, or made
    here. A role that can't make it gets a plain answer, not a stack trace."""
    bind = op.get_bind()
    if bind.execute(sa.text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).first():
        return
    try:
        with bind.begin_nested():
            bind.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector"))
    except sa.exc.DBAPIError as exc:
        raise RuntimeError(
            "this database has no pgvector, and this role can't add it. The hosted backend "
            "needs it (ADR 0002): ask the database's owner to run CREATE EXTENSION vector, "
            f"then migrate again. ({exc.orig})"
        ) from exc


def downgrade() -> None:
    with op.batch_alter_table("memory_vectors", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_memory_vectors_model"))
    op.drop_table("memory_vectors")
