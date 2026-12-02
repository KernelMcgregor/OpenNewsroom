"""which beats may use which connections, and which tables (ADR 0069)

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-02 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "beat_connections",
        sa.Column("beat", sa.String(), nullable=False),
        sa.Column("connection", sa.String(), nullable=False),
        sa.Column("tables", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("schemas", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("updated", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("beat", "connection", name=op.f("pk_beat_connections")),
    )
    op.create_index(
        op.f("ix_beat_connections_connection"), "beat_connections", ["connection"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_beat_connections_connection"), table_name="beat_connections")
    op.drop_table("beat_connections")
