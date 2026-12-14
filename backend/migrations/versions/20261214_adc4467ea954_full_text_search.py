"""full text search

Revision ID: adc4467ea954
Revises: 042dbdcafaf9
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "adc4467ea954"
down_revision: str | None = "042dbdcafaf9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The new columns cannot be filled in here. Nothing is lost: the pages stay, and documents made
    # with older settings have to be processed again anyway.
    op.execute("DELETE FROM document_indexes")
    op.add_column(
        "document_chunks", sa.Column("search_vector", postgresql.TSVECTOR(), nullable=False)
    )
    op.add_column("document_indexes", sa.Column("language", sa.String(length=20), nullable=False))
    op.create_check_constraint(
        op.f("ck_document_indexes_language"),
        "document_indexes",
        "language IN ('turkish', 'english', 'simple')",
    )


def downgrade() -> None:
    op.drop_column("document_indexes", "language")
    op.drop_column("document_chunks", "search_vector")
