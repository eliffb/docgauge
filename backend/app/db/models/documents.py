from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CHAR,
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models.base import Base, CreatedAt, Timestamp, UuidPk


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("workspace_id", "checksum"),
        CheckConstraint("file_size > 0", name="file_size_positive"),
        CheckConstraint("status IN ('uploaded', 'processing', 'ready', 'failed')", name="status"),
    )

    # Generated in Python because storage_key contains the id.
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    filename: Mapped[str] = mapped_column(Text)
    storage_key: Mapped[str] = mapped_column(Text, unique=True)
    mime_type: Mapped[str] = mapped_column(String(100))
    file_size: Mapped[int] = mapped_column(BigInteger)
    checksum: Mapped[str] = mapped_column(CHAR(64))
    page_count: Mapped[int | None]
    status: Mapped[str] = mapped_column(String(20), server_default="uploaded")
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[Timestamp] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


# Serves "newest documents of this workspace", including keyset pagination.
Index("ix_documents_listing", Document.workspace_id, Document.created_at.desc(), Document.id)


class DocumentPage(Base):
    __tablename__ = "document_pages"
    __table_args__ = (
        UniqueConstraint("document_id", "page_number"),
        CheckConstraint("page_number >= 1", name="page_number_positive"),
        CheckConstraint("extraction_method IN ('native', 'ocr', 'none')", name="extraction_method"),
    )

    id: Mapped[UuidPk]
    document_id: Mapped[UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    page_number: Mapped[int]
    extracted_text: Mapped[str] = mapped_column(Text, server_default="")
    extraction_method: Mapped[str] = mapped_column(String(20))
    char_count: Mapped[int] = mapped_column(server_default="0")
    layout_data: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))


class ProcessingJob(Base):
    __tablename__ = "processing_jobs"
    __table_args__ = (
        CheckConstraint("status IN ('queued', 'running', 'succeeded', 'failed')", name="status"),
        # At most one unfinished job per document and configuration. Finished ones may repeat.
        Index(
            "uq_processing_jobs_active",
            "document_id",
            "config_hash",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
        Index("ix_processing_jobs_sweep", "status", "available_at"),
    )

    id: Mapped[UuidPk]
    document_id: Mapped[UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    config_hash: Mapped[str] = mapped_column(CHAR(64))
    status: Mapped[str] = mapped_column(String(20), server_default="queued")
    stage: Mapped[str | None] = mapped_column(String(30))
    attempts: Mapped[int] = mapped_column(server_default="0")
    # Progress of the current attempt. The total is unknown until the file has been opened.
    pages_done: Mapped[int] = mapped_column(server_default="0")
    pages_total: Mapped[int | None]
    available_at: Mapped[Timestamp] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # Last time a queue message was sent. NULL means the sweeper must send one.
    dispatched_at: Mapped[Timestamp | None]
    lease_expires_at: Mapped[Timestamp | None]
    error_code: Mapped[str | None] = mapped_column(String(50))
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[CreatedAt]
    started_at: Mapped[Timestamp | None]
    completed_at: Mapped[Timestamp | None]
