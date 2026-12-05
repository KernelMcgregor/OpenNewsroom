"""open questions kept on their entities (issue #305, ADR 0079)

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-05 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "open_questions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("beat", sa.String(), nullable=False),
        sa.Column("entity", sa.String(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("story_id", sa.String(), nullable=False),
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("asked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("answered_by", sa.String(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_open_questions")),
        sa.UniqueConstraint(
            "beat", "entity", "question", name="uq_open_questions_beat_entity_question"
        ),
    )
    op.create_index(op.f("ix_open_questions_entity"), "open_questions", ["entity"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_open_questions_entity"), table_name="open_questions")
    op.drop_table("open_questions")
