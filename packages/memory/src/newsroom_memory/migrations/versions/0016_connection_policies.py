"""the owner's usage policy for each connection (ADR 0069)

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-01 22:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "connection_policies",
        sa.Column("connection", sa.String(), nullable=False),
        sa.Column("sampling", sa.Boolean(), nullable=False),
        sa.Column("ever_sampled", sa.Boolean(), nullable=False),
        sa.Column("excluded_tables", sa.JSON(), nullable=False),
        sa.Column("off_columns", sa.JSON(), nullable=False),
        sa.Column("pending", sa.JSON(), nullable=False),
        sa.Column("updated", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("connection", name=op.f("pk_connection_policies")),
    )


def downgrade() -> None:
    op.drop_table("connection_policies")
