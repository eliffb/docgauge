from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import CHAR, CheckConstraint, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models.base import Base, CreatedAt, UuidPk


class PipelineConfig(Base):
    """One way to process documents. Never changed: other settings are another row."""

    __tablename__ = "pipeline_configs"

    id: Mapped[UuidPk]
    config_hash: Mapped[str] = mapped_column(CHAR(64), unique=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[CreatedAt]


class DocumentIndex(Base):
    """The searchable form of a document for one configuration.

    It is written together with the result of the job, so a row always means a complete index.
    """

    __tablename__ = "document_indexes"
    __table_args__ = (
        UniqueConstraint("document_id", "pipeline_config_id"),
        CheckConstraint("language IN ('turkish', 'english', 'simple')", name="language"),
    )

    id: Mapped[UuidPk]
    document_id: Mapped[UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    pipeline_config_id: Mapped[UUID] = mapped_column(ForeignKey("pipeline_configs.id"), index=True)
    language: Mapped[str] = mapped_column(String(20))  # text search configuration of PostgreSQL
    created_at: Mapped[CreatedAt]


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint("document_index_id", "chunk_index"),
        CheckConstraint("page_start >= 1 AND page_end >= page_start", name="page_range"),
    )

    id: Mapped[UuidPk]
    document_index_id: Mapped[UUID] = mapped_column(
        ForeignKey("document_indexes.id", ondelete="CASCADE")
    )
    chunk_index: Mapped[int]  # order within the document, from 0
    content: Mapped[str] = mapped_column(Text)
    heading_path: Mapped[list[str]] = mapped_column(ARRAY(Text))
    page_start: Mapped[int]
    page_end: Mapped[int]
    # Word stems of the headings and the content, see app/db/full_text.py.
    search_vector: Mapped[Any] = mapped_column(TSVECTOR)


class ChunkEmbedding1024(Base):
    """One table per vector size, because a column has a fixed size.

    There is no vector index: comparing with the few thousand chunks of a document is fast, and
    an index would find fewer of the right ones.
    """

    __tablename__ = "chunk_embeddings_1024"

    chunk_id: Mapped[UUID] = mapped_column(
        ForeignKey("document_chunks.id", ondelete="CASCADE"), primary_key=True
    )
    embedding: Mapped[list[float]] = mapped_column(Vector(1024))
