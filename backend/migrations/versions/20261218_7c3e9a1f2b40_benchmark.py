"""benchmark tables: datasets, cases, experiments, runs, results

Revision ID: 7c3e9a1f2b40
Revises: 5b1e0c7d9a24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "7c3e9a1f2b40"
down_revision: str | None = "5b1e0c7d9a24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "datasets",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=63), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("documents", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="draft", nullable=False),
        sa.Column("questions_sha256", sa.CHAR(length=64), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(status = 'published') = (questions_sha256 IS NOT NULL)",
            name=op.f("ck_datasets_published_hash"),
        ),
        sa.CheckConstraint("status IN ('draft', 'published')", name=op.f("ck_datasets_status")),
        sa.CheckConstraint("version >= 1", name=op.f("ck_datasets_version_positive")),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_datasets_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_datasets_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_datasets")),
        sa.UniqueConstraint(
            "workspace_id", "name", "version", name=op.f("uq_datasets_workspace_id_name_version")
        ),
    )
    op.create_index(
        "ix_datasets_listing",
        "datasets",
        ["workspace_id", sa.literal_column("created_at DESC"), "id"],
        unique=False,
    )
    op.create_table(
        "benchmark_experiments",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=63), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "questions",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("status", sa.String(length=20), server_default="queued", nullable=False),
        sa.Column("budget_usd", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column(
            "estimated_usd", sa.Numeric(precision=12, scale=4), server_default="0", nullable=False
        ),
        sa.Column(
            "spent_usd", sa.Numeric(precision=12, scale=4), server_default="0", nullable=False
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed', 'cancelled', 'over_budget')",
            name=op.f("ck_benchmark_experiments_status"),
        ),
        sa.CheckConstraint(
            "budget_usd IS NULL OR budget_usd >= 0",
            name=op.f("ck_benchmark_experiments_budget_positive"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_benchmark_experiments_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"],
            ["datasets.id"],
            name=op.f("fk_benchmark_experiments_dataset_id_datasets"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_benchmark_experiments_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_benchmark_experiments")),
    )
    op.create_index(
        op.f("ix_benchmark_experiments_dataset_id"),
        "benchmark_experiments",
        ["dataset_id"],
        unique=False,
    )
    op.create_index(
        "ix_benchmark_experiments_listing",
        "benchmark_experiments",
        ["workspace_id", sa.literal_column("created_at DESC"), "id"],
        unique=False,
    )
    op.create_table(
        "evaluation_cases",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("case_id", sa.String(length=63), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("split", sa.String(length=10), nullable=False),
        sa.Column("type", sa.String(length=20), nullable=False),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint("split IN ('dev', 'test')", name=op.f("ck_evaluation_cases_split")),
        sa.ForeignKeyConstraint(
            ["dataset_id"],
            ["datasets.id"],
            name=op.f("fk_evaluation_cases_dataset_id_datasets"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evaluation_cases")),
        sa.UniqueConstraint(
            "dataset_id", "case_id", name=op.f("uq_evaluation_cases_dataset_id_case_id")
        ),
    )
    op.create_index(
        "ix_evaluation_cases_order", "evaluation_cases", ["dataset_id", "position"], unique=False
    )
    op.create_table(
        "benchmark_runs",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("experiment_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=200), nullable=False),
        sa.Column("settings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("meta", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "estimated_usd", sa.Numeric(precision=12, scale=4), server_default="0", nullable=False
        ),
        sa.Column(
            "spent_usd", sa.Numeric(precision=12, scale=4), server_default="0", nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["experiment_id"],
            ["benchmark_experiments.id"],
            name=op.f("fk_benchmark_runs_experiment_id_benchmark_experiments"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_benchmark_runs")),
        sa.UniqueConstraint(
            "experiment_id", "key", name=op.f("uq_benchmark_runs_experiment_id_key")
        ),
    )
    op.create_table(
        "benchmark_results",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column("record", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("seconds", sa.Float(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column(
            "cost_usd", sa.Numeric(precision=12, scale=4), server_default="0", nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["case_id"],
            ["evaluation_cases.id"],
            name=op.f("fk_benchmark_results_case_id_evaluation_cases"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["benchmark_runs.id"],
            name=op.f("fk_benchmark_results_run_id_benchmark_runs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_benchmark_results")),
        sa.UniqueConstraint("run_id", "case_id", name=op.f("uq_benchmark_results_run_id_case_id")),
    )
    op.create_index(
        op.f("ix_benchmark_results_case_id"), "benchmark_results", ["case_id"], unique=False
    )
    op.create_index(
        "ix_benchmark_results_listing", "benchmark_results", ["run_id", "created_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_benchmark_results_listing", table_name="benchmark_results")
    op.drop_index(op.f("ix_benchmark_results_case_id"), table_name="benchmark_results")
    op.drop_table("benchmark_results")
    op.drop_table("benchmark_runs")
    op.drop_index("ix_evaluation_cases_order", table_name="evaluation_cases")
    op.drop_table("evaluation_cases")
    op.drop_index("ix_benchmark_experiments_listing", table_name="benchmark_experiments")
    op.drop_index(op.f("ix_benchmark_experiments_dataset_id"), table_name="benchmark_experiments")
    op.drop_table("benchmark_experiments")
    op.drop_index("ix_datasets_listing", table_name="datasets")
    op.drop_table("datasets")
