"""Indexes for list and lookup paths; drop the unread sections table and indexes.

The indexes are built with plain CREATE INDEX, which blocks writes to each table while
it builds. That is acceptable here: the tables are small (users, sessions, feedback,
organizations, invitations, release chunks of a young corpus) and production starts
from an empty database, so each build takes moments. A large table would need
CREATE INDEX CONCURRENTLY outside the migration transaction instead.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-09 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "corpus"
# (name, table, columns) of the indexes this revision adds in schema public.
PUBLIC_INDEXES = (
    ("ix_access_tokens_user_created", "access_tokens", ["user_id", "created_at"]),
    ("ix_feedback_message_id", "feedback", ["message_id"]),
    (
        "ix_organization_invitations_organization_id",
        "organization_invitations",
        ["organization_id"],
    ),
    ("ix_user_created_id", "user", ["created_at", "id"]),
    ("ix_organizations_created_id", "organizations", ["created_at", "id"]),
)


def upgrade() -> None:
    """Add the missing indexes and drop `corpus.sections` with the unused indexes.

    Bundle v2 imports write chunks per document and no section rows, and nothing reads
    the table, so its rows go with it.
    """
    for name, table, columns in PUBLIC_INDEXES:
        op.create_index(name, table, columns)
    op.drop_index(
        "ix_release_chunks_release_document_ordinal",
        table_name="release_chunks",
        schema=SCHEMA,
    )
    op.create_index(
        "ix_release_chunks_document_id",
        "release_chunks",
        ["document_id"],
        schema=SCHEMA,
    )
    op.drop_index(
        "ix_chunk_versions_embedding_text_sha256",
        table_name="chunk_versions",
        schema=SCHEMA,
    )
    op.drop_table("sections", schema=SCHEMA)


def downgrade() -> None:
    """Recreate the empty sections table and the old indexes; drop the new ones."""
    op.create_table(
        "sections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(length=400), nullable=False),
        sa.Column("heading", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["corpus.documents.id"],
            name=op.f("fk_sections_document_id_documents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sections")),
        sa.UniqueConstraint("document_id", "key", name="uq_sections_document_key"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_chunk_versions_embedding_text_sha256",
        "chunk_versions",
        ["embedding_text_sha256"],
        schema=SCHEMA,
    )
    op.drop_index(
        "ix_release_chunks_document_id", table_name="release_chunks", schema=SCHEMA
    )
    op.create_index(
        "ix_release_chunks_release_document_ordinal",
        "release_chunks",
        ["release_id", "document_id", "ordinal"],
        schema=SCHEMA,
    )
    for name, table, _columns in reversed(PUBLIC_INDEXES):
        op.drop_index(name, table_name=table)
