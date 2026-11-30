"""each story keeps its outline; notes become optional

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-29 22:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("story_research") as batch_op:
        batch_op.add_column(sa.Column("outline", sa.JSON(), nullable=True))
        batch_op.alter_column("notes", existing_type=sa.JSON(), nullable=True)


def downgrade() -> None:
    # Notes are required again, so rows that kept only an outline are dropped (lossy).
    op.execute("DELETE FROM story_research WHERE notes IS NULL")
    with op.batch_alter_table("story_research") as batch_op:
        batch_op.alter_column("notes", existing_type=sa.JSON(), nullable=False)
        batch_op.drop_column("outline")
