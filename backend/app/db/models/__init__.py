"""Importing this package registers every table on Base.metadata, which Alembic relies on."""

from app.db.models.base import Base
from app.db.models.documents import Document, DocumentPage, ProcessingJob
from app.db.models.identity import User, Workspace, WorkspaceMember

__all__ = [
    "Base",
    "Document",
    "DocumentPage",
    "ProcessingJob",
    "User",
    "Workspace",
    "WorkspaceMember",
]
