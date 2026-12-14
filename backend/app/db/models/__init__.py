"""Importing this package registers every table on Base.metadata, which Alembic relies on."""

from app.db.models.base import Base
from app.db.models.documents import Document, DocumentPage, ProcessingJob
from app.db.models.identity import User, Workspace, WorkspaceMember
from app.db.models.indexes import DocumentChunk, DocumentIndex, PipelineConfig

__all__ = [
    "Base",
    "Document",
    "DocumentChunk",
    "DocumentIndex",
    "DocumentPage",
    "PipelineConfig",
    "ProcessingJob",
    "User",
    "Workspace",
    "WorkspaceMember",
]
