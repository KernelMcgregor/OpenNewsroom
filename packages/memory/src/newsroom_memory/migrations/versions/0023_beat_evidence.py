"""the trust each beat gives an item, not one per URL (issue #22, ADR 0073)

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-04 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "beat_evidence",
        sa.Column("beat", sa.String(), nullable=False),
        sa.Column("evidence_id", sa.String(), nullable=False),
        sa.Column("trust", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["evidence_id"], ["evidence.id"], name=op.f("fk_beat_evidence_evidence_id_evidence")
        ),
        sa.PrimaryKeyConstraint("beat", "evidence_id", name=op.f("pk_beat_evidence")),
    )
    # What each beat already holds keeps the rating it was read with: its stories' sources
    # first (a story records its beat's trust), then its inbox (the first rating stored).
    op.execute(
        "INSERT INTO beat_evidence (beat, evidence_id, trust) "
        "SELECT DISTINCT s.beat, ss.evidence_id, e.trust FROM story_sources ss "
        "JOIN stories s ON s.id = ss.story_id JOIN evidence e ON e.id = ss.evidence_id"
    )
    op.execute(
        "INSERT INTO beat_evidence (beat, evidence_id, trust) "
        "SELECT DISTINCT i.beat, i.evidence_id, e.trust FROM inbox i "
        "JOIN evidence e ON e.id = i.evidence_id WHERE NOT EXISTS ("
        "SELECT 1 FROM beat_evidence b WHERE b.beat = i.beat AND b.evidence_id = i.evidence_id)"
    )


def downgrade() -> None:
    op.drop_table("beat_evidence")
