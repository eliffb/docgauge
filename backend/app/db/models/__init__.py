"""Importing this package registers every table on Base.metadata, which Alembic relies on."""

from app.db.models.base import Base
from app.db.models.benchmark import (
    BenchmarkDataset,
    BenchmarkExperiment,
    BenchmarkResult,
    BenchmarkRun,
    EvaluationCase,
)
from app.db.models.chat import ChatMessage, Conversation
from app.db.models.documents import Document, DocumentPage, ProcessingJob
from app.db.models.identity import User, Workspace, WorkspaceMember
from app.db.models.indexes import (
    ChunkEmbedding1024,
    DocumentChunk,
    DocumentIndex,
    PipelineConfig,
)

__all__ = [
    "Base",
    "BenchmarkDataset",
    "BenchmarkExperiment",
    "BenchmarkResult",
    "BenchmarkRun",
    "ChatMessage",
    "ChunkEmbedding1024",
    "Conversation",
    "Document",
    "DocumentChunk",
    "DocumentIndex",
    "DocumentPage",
    "EvaluationCase",
    "PipelineConfig",
    "ProcessingJob",
    "User",
    "Workspace",
    "WorkspaceMember",
]
