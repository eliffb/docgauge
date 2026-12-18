"""Datasets and experiments stored by the API, for the web app and for runs in the worker.

The files under datasets/ and experiments/ stay the source for the command line. These tables
hold the same things, so that an experiment can be started, followed and read without a shell.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models.base import Base, CreatedAt, UuidPk

# Dollars to a hundredth of a cent, up to a million.
Usd = Numeric(12, 4)


class BenchmarkDataset(Base):
    """A versioned set of questions. Published, it never changes: results stay comparable."""

    __tablename__ = "datasets"
    __table_args__ = (
        UniqueConstraint("workspace_id", "name", "version"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("status IN ('draft', 'published')", name="status"),
        # A published dataset has the hash of its questions, a draft has none.
        CheckConstraint(
            "(status = 'published') = (questions_sha256 IS NOT NULL)", name="published_hash"
        ),
    )

    id: Mapped[UuidPk]
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(63))
    version: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(Text, server_default="")
    # The source documents as in documents.json: id, title, language, url, sha256, pages,
    # license. The sha256 finds the uploaded document in the workspace.
    documents: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(20), server_default="draft")
    questions_sha256: Mapped[str | None] = mapped_column(CHAR(64))
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[CreatedAt]
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


Index(
    "ix_datasets_listing",
    BenchmarkDataset.workspace_id,
    BenchmarkDataset.created_at.desc(),
    BenchmarkDataset.id,
)


class EvaluationCase(Base):
    """One question of a dataset, a line of questions.jsonl."""

    __tablename__ = "evaluation_cases"
    __table_args__ = (
        UniqueConstraint("dataset_id", "case_id"),
        CheckConstraint("split IN ('dev', 'test')", name="split"),
    )

    id: Mapped[UuidPk]
    dataset_id: Mapped[UUID] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"))
    case_id: Mapped[str] = mapped_column(String(63))  # the question's id in the dataset
    position: Mapped[int] = mapped_column(Integer)  # questions keep the order of the file
    split: Mapped[str] = mapped_column(String(10))
    type: Mapped[str] = mapped_column(String(20))
    # The whole question as the dataset format has it, checked by its Pydantic model.
    data: Mapped[dict[str, Any]] = mapped_column(JSONB)


Index("ix_evaluation_cases_order", EvaluationCase.dataset_id, EvaluationCase.position)

EXPERIMENT_STATUSES = ("queued", "running", "completed", "failed", "cancelled", "over_budget")


class BenchmarkExperiment(Base):
    """Several settings measured on the same questions of a published dataset."""

    __tablename__ = "benchmark_experiments"
    __table_args__ = (
        CheckConstraint(f"status IN {EXPERIMENT_STATUSES}", name="status"),
        CheckConstraint("budget_usd IS NULL OR budget_usd >= 0", name="budget_positive"),
    )

    id: Mapped[UuidPk]
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    # RESTRICT: results without their questions could not be read.
    dataset_id: Mapped[UUID] = mapped_column(
        ForeignKey("datasets.id", ondelete="RESTRICT"), index=True
    )
    name: Mapped[str] = mapped_column(String(63))
    description: Mapped[str] = mapped_column(Text, server_default="")
    # Which questions: split and limit. The settings are the runs.
    questions: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    status: Mapped[str] = mapped_column(String(20), server_default="queued")
    # None: only free (local) models, nothing to hold to a budget.
    budget_usd: Mapped[Decimal | None] = mapped_column(Usd)
    estimated_usd: Mapped[Decimal] = mapped_column(Usd, server_default="0")
    spent_usd: Mapped[Decimal] = mapped_column(Usd, server_default="0")
    error: Mapped[str | None] = mapped_column(Text)  # why it failed or stopped
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


Index(
    "ix_benchmark_experiments_listing",
    BenchmarkExperiment.workspace_id,
    BenchmarkExperiment.created_at.desc(),
    BenchmarkExperiment.id,
)


class BenchmarkRun(Base):
    """One setting of an experiment: model, prompt, sources, rerank, repair, pages."""

    __tablename__ = "benchmark_runs"
    __table_args__ = (UniqueConstraint("experiment_id", "key"),)

    id: Mapped[UuidPk]
    experiment_id: Mapped[UUID] = mapped_column(
        ForeignKey("benchmark_experiments.id", ondelete="CASCADE")
    )
    position: Mapped[int] = mapped_column(Integer)
    key: Mapped[str] = mapped_column(String(200))
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # Written when the run starts: model digest, prompt hash, pipeline, embedding model, the
    # dataset hash and the commits of the code. A run continues only with the same values.
    meta: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    estimated_usd: Mapped[Decimal] = mapped_column(Usd, server_default="0")
    spent_usd: Mapped[Decimal] = mapped_column(Usd, server_default="0")


class BenchmarkResult(Base):
    """The answer to one question in one run, as the model wrote it, with its scores."""

    __tablename__ = "benchmark_results"
    # One answer per question and run: a run that continues skips the questions it has.
    __table_args__ = (UniqueConstraint("run_id", "case_id"),)

    id: Mapped[UuidPk]
    run_id: Mapped[UUID] = mapped_column(ForeignKey("benchmark_runs.id", ondelete="CASCADE"))
    case_id: Mapped[UUID] = mapped_column(
        ForeignKey("evaluation_cases.id", ondelete="CASCADE"), index=True
    )
    # The same record as a line of the command line's JSONL files.
    record: Mapped[dict[str, Any]] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    seconds: Mapped[float] = mapped_column(Float)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    cost_usd: Mapped[Decimal] = mapped_column(Usd, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )


Index("ix_benchmark_results_listing", BenchmarkResult.run_id, BenchmarkResult.created_at)
