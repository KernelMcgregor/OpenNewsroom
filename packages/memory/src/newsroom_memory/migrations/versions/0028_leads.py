"""follow-up leads from memory: changes and answered questions (issue #306, ADR 0079)

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-05 15:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "leads",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("beat", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("entity", sa.String(), nullable=False),
        sa.Column("subject", sa.String(), nullable=False),
        sa.Column("story_id", sa.String(), nullable=True),
        sa.Column("said", sa.Text(), nullable=False),
        sa.Column("evidence_id", sa.String(), nullable=False),
        sa.Column("now_says", sa.Text(), nullable=False),
        sa.Column("found_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_leads")),
        sa.UniqueConstraint(
            "kind", "subject", "evidence_id", name="uq_leads_kind_subject_evidence_id"
        ),
    )
    op.create_index(op.f("ix_leads_beat"), "leads", ["beat"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_leads_beat"), table_name="leads")
    op.drop_table("leads")
