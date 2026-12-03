"""the trust each beat gives an item, not one per URL (issue #22, ADR 0073)

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-03 23:30:00.000000
"""

import json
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
    # Each beat's stories' sources keep the rating they were checked with: the old ledger made
    # a story's trust and the stored row agree.
    op.execute(
        "INSERT INTO beat_evidence (beat, evidence_id, trust) "
        "SELECT DISTINCT s.beat, ss.evidence_id, e.trust FROM story_sources ss "
        "JOIN stories s ON s.id = ss.story_id JOIN evidence e ON e.id = ss.evidence_id"
    )
    # An inbox's or a pitched assignment's item keeps the stored rating only when no other
    # beat holds it: a shared item's stored rating may be another beat's (issue #22), so it's
    # left unrated, a lead, until its beat fetches or rates it again.
    bind = op.get_bind()  # in memory: inboxes are a day's items, fine at a newsroom's size
    holders: dict[str, set[str]] = {}
    held: list[tuple[str, str]] = []  # (beat, evidence id) from inboxes and pitched assignments
    for beat, evidence_id in bind.execute(sa.text("SELECT beat, evidence_id FROM inbox")):
        holders.setdefault(evidence_id, set()).add(beat)
        held.append((beat, evidence_id))
    cited = sa.text("SELECT s.beat, ss.evidence_id FROM story_sources ss "
                    "JOIN stories s ON s.id = ss.story_id")  # fmt: skip
    for beat, evidence_id in bind.execute(cited):
        holders.setdefault(evidence_id, set()).add(beat)
    for beat, status, pitch in bind.execute(sa.text("SELECT beat, status, pitch FROM assignments")):
        for evidence_id in _pitched(pitch):
            holders.setdefault(evidence_id, set()).add(beat)
            if status == "pitched":
                held.append((beat, evidence_id))
    for beat, evidence_id in sorted(set(held)):
        if holders.get(evidence_id) != {beat}:
            continue
        bind.execute(
            sa.text(
                "INSERT INTO beat_evidence (beat, evidence_id, trust) "
                "SELECT CAST(:beat AS VARCHAR), e.id, e.trust FROM evidence e "
                "WHERE e.id = CAST(:id AS VARCHAR) AND NOT EXISTS (SELECT 1 FROM "
                "beat_evidence b WHERE b.beat = CAST(:beat AS VARCHAR) "
                "AND b.evidence_id = CAST(:id AS VARCHAR))"
            ),
            {"beat": beat, "id": evidence_id},
        )


def _pitched(pitch: object) -> set[str]:
    """Every evidence id a pitch refers to; nothing from one it can't read."""
    try:
        data = pitch if isinstance(pitch, dict) else json.loads(str(pitch or "{}"))
    except (TypeError, ValueError):
        return set()
    if not isinstance(data, dict):
        return set()
    ids = set(_ids(data.get("evidence_ids")))
    angles = data.get("angles")
    for angle in angles if isinstance(angles, list) else []:
        if isinstance(angle, dict):
            ids |= set(_ids(angle.get("evidence_ids")))
    return ids


def _ids(value: object) -> list[str]:
    return [i for i in value if isinstance(i, str)] if isinstance(value, list) else []


def downgrade() -> None:
    op.drop_table("beat_evidence")
