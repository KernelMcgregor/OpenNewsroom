"""each read of a connection's structure, with its fingerprint (ADR 0069)

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-01 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "connection_schemas",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("connection", sa.String(), nullable=False),
        sa.Column("taken", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fingerprint", sa.String(), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_connection_schemas")),
    )
    op.create_index(op.f("ix_connection_schemas_connection"), "connection_schemas", ["connection"])


def downgrade() -> None:
    op.drop_index(op.f("ix_connection_schemas_connection"), table_name="connection_schemas")
    op.drop_table("connection_schemas")
