"""memory items with their labels, and the keyword index (issue #227, ADR 0075)

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-04 18:00:00.000000

The first migration that differs by backend: the keyword index is SQLite's FTS5 or Postgres's
full-text search. Both read the item's title and text with punctuation as spaces, so "7-2" is
the words 7 and 2 on both, stem English words ("budgets" finds "budget"), keep accents, and
weigh the title over the text.

SQLite: an external-content FTS5 table kept in step by triggers. A later migration that rebuilds
memory_items (Alembic's batch mode does, for most ALTERs on SQLite) drops those triggers: it
must make them again, and rebuild the index ('rebuild').
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _words(column: str) -> str:
    """Punctuation as spaces before tokenising ("7-2" is 7 and 2, as FTS5 splits it)."""
    return f"regexp_replace(coalesce({column}, ''), '[[:punct:]]+', ' ', 'g')"


# The title weighs more than the text, as FTS5's bm25 weights below
_SEARCH = (f"setweight(to_tsvector('english', {_words('title')}), 'A') || "
           f"setweight(to_tsvector('english', {_words('text')}), 'B')")  # fmt: skip


def upgrade() -> None:
    op.create_table(
        "memory_items",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("ref", sa.String(), nullable=False),
        sa.Column("beat", sa.String(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stored_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(), nullable=True),
        sa.Column("trust", sa.String(), nullable=True),
        sa.Column("sourcing", sa.Integer(), nullable=True),
        sa.Column("claim_kind", sa.String(), nullable=True),
        sa.Column("cited", sa.Boolean(), nullable=False),
        sa.Column("story_id", sa.String(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_memory_items")),
        sa.UniqueConstraint("kind", "ref", name="uq_memory_items_kind_ref"),
    )
    with op.batch_alter_table("memory_items", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_memory_items_as_of"), ["as_of"], unique=False)
        batch_op.create_index(batch_op.f("ix_memory_items_beat"), ["beat"], unique=False)
        batch_op.create_index(batch_op.f("ix_memory_items_story_id"), ["story_id"], unique=False)
    op.create_table(
        "memory_item_entities",
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("entity", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["item_id"],
            ["memory_items.id"],
            name=op.f("fk_memory_item_entities_item_id_memory_items"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("item_id", "entity", name=op.f("pk_memory_item_entities")),
    )
    with op.batch_alter_table("memory_item_entities", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_memory_item_entities_entity"), ["entity"], unique=False
        )

    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "ALTER TABLE memory_items ADD COLUMN search tsvector GENERATED ALWAYS AS "
            f"({_SEARCH}) STORED"
        )
        op.execute("CREATE INDEX ix_memory_items_search ON memory_items USING gin (search)")
        return
    # SQLite: unicode61 already splits on punctuation; porter stems; accents are kept, as
    # Postgres keeps them ("José" is never "jose" on either)
    op.execute(
        "CREATE VIRTUAL TABLE memory_fts USING fts5(title, text, content='memory_items', "
        "content_rowid='id', tokenize='porter unicode61 remove_diacritics 0')"
    )
    op.execute(
        "CREATE TRIGGER memory_fts_insert AFTER INSERT ON memory_items BEGIN "
        "INSERT INTO memory_fts(rowid, title, text) VALUES (new.id, new.title, new.text); END"
    )
    op.execute(
        "CREATE TRIGGER memory_fts_delete AFTER DELETE ON memory_items BEGIN "
        "INSERT INTO memory_fts(memory_fts, rowid, title, text) "
        "VALUES ('delete', old.id, old.title, old.text); END"
    )
    op.execute(
        "CREATE TRIGGER memory_fts_update AFTER UPDATE ON memory_items BEGIN "
        "INSERT INTO memory_fts(memory_fts, rowid, title, text) "
        "VALUES ('delete', old.id, old.title, old.text); "
        "INSERT INTO memory_fts(rowid, title, text) VALUES (new.id, new.title, new.text); END"
    )


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        for trigger in ("memory_fts_insert", "memory_fts_delete", "memory_fts_update"):
            op.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        op.execute("DROP TABLE IF EXISTS memory_fts")
    with op.batch_alter_table("memory_item_entities", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_memory_item_entities_entity"))
    op.drop_table("memory_item_entities")
    with op.batch_alter_table("memory_items", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_memory_items_story_id"))
        batch_op.drop_index(batch_op.f("ix_memory_items_beat"))
        batch_op.drop_index(batch_op.f("ix_memory_items_as_of"))
    op.drop_table("memory_items")
