"""every run of a database query a story may cite (ADR 0071)

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-02 22:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "query_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("query", sa.String(), nullable=False),
        sa.Column("beat", sa.String(), nullable=False),
        sa.Column("connection", sa.String(), nullable=False),
        sa.Column("sql", sa.Text(), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("ran", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rows_hash", sa.String(), nullable=False),
        sa.Column("structure", sa.String(), nullable=False),
        sa.Column("columns", sa.JSON(), nullable=False),
        sa.Column("rows", sa.JSON(), nullable=False),
        sa.Column("truncated", sa.Boolean(), nullable=False),
        sa.Column("reads", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_query_runs")),
    )
    op.create_index(op.f("ix_query_runs_query"), "query_runs", ["query"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_query_runs_query"), table_name="query_runs")
    op.drop_table("query_runs")
