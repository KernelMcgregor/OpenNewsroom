"""the facts ledger: dated facts, superseded and retracted, never deleted (ADR 0074)

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-04 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "facts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("story_id", sa.String(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("beat", sa.String(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("entity", sa.String(), nullable=True),
        sa.Column("attribute_key", sa.String(), nullable=True),
        sa.Column("value", sa.Text(), nullable=True),
        sa.Column("valid_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("invalid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("superseded_by", sa.Integer(), nullable=True),
        sa.Column("retracted", sa.Boolean(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_facts")),
    )
    op.create_index(op.f("ix_facts_story_id"), "facts", ["story_id"], unique=False)
    op.create_index(op.f("ix_facts_entity"), "facts", ["entity"], unique=False)
    op.create_index("ix_facts_entity_attribute", "facts", ["entity", "attribute_key"])
    op.create_index(op.f("ix_facts_superseded_by"), "facts", ["superseded_by"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_facts_superseded_by"), table_name="facts")
    op.drop_index("ix_facts_entity_attribute", table_name="facts")
    op.drop_index(op.f("ix_facts_entity"), table_name="facts")
    op.drop_index(op.f("ix_facts_story_id"), table_name="facts")
    op.drop_table("facts")
