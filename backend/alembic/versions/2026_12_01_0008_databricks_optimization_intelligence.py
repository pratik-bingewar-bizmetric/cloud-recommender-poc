"""Add Phase D6 Databricks optimization, complexity, and AI invocation tables.

Revision ID: 2026_12_01_0008
Revises: 2026_12_01_0007
Create Date: 2026-12-01 13:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "2026_12_01_0008"
down_revision = "2026_12_01_0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "databricks_complexity_assessments",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("connection_id", sa.String(length=128), nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False),
        sa.Column("job_id", sa.String(length=64), nullable=False),
        sa.Column("job_name", sa.String(length=512), nullable=False),
        sa.Column("complexity_level", sa.String(length=32), nullable=False),
        sa.Column("total_score", sa.Integer(), nullable=True),
        sa.Column("max_possible_score", sa.Integer(), nullable=False),
        sa.Column("scoring_version", sa.String(length=64), nullable=False),
        sa.Column("is_preliminary", sa.Boolean(), nullable=False),
        sa.Column("preliminary_reason", sa.Text(), nullable=True),
        sa.Column("evidence_completeness", sa.Float(), nullable=False),
        sa.Column("dimensions_json", sa.JSON(), nullable=False),
        sa.Column("missing_signals_json", sa.JSON(), nullable=False),
        sa.Column(
            "assessed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "connection_id",
            "workspace_id",
            "job_id",
            name="uq_dbx_complexity_scope",
        ),
    )
    op.create_index(
        "ix_databricks_complexity_assessments_job_id",
        "databricks_complexity_assessments",
        ["job_id"],
    )

    op.create_table(
        "databricks_optimization_recommendations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("connection_id", sa.String(length=128), nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False),
        sa.Column("recommendation_id", sa.String(length=128), nullable=False),
        sa.Column("rule_id", sa.String(length=128), nullable=False),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("priority", sa.String(length=32), nullable=False),
        sa.Column("confidence_score", sa.Float(), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("job_id", sa.String(length=64), nullable=True),
        sa.Column("job_name", sa.String(length=512), nullable=True),
        sa.Column("complexity_level", sa.String(length=32), nullable=True),
        sa.Column("evidence_summary", sa.Text(), nullable=False),
        sa.Column("evidence_references_json", sa.JSON(), nullable=False),
        sa.Column("affected_tasks_json", sa.JSON(), nullable=False),
        sa.Column("affected_clusters_json", sa.JSON(), nullable=False),
        sa.Column("affected_paths_json", sa.JSON(), nullable=False),
        sa.Column("problem_statement", sa.Text(), nullable=False),
        sa.Column("proposed_change", sa.Text(), nullable=False),
        sa.Column("implementation_steps_json", sa.JSON(), nullable=False),
        sa.Column("code_comparison_json", sa.JSON(), nullable=True),
        sa.Column("estimated_monthly_savings_usd", sa.Float(), nullable=True),
        sa.Column("savings_basis", sa.Text(), nullable=False),
        sa.Column("estimated_runtime_change", sa.String(length=256), nullable=True),
        sa.Column("assumptions_json", sa.JSON(), nullable=False),
        sa.Column("risks_and_tradeoffs_json", sa.JSON(), nullable=False),
        sa.Column("implementation_effort", sa.String(length=32), nullable=False),
        sa.Column("requires_human_approval", sa.Boolean(), nullable=False),
        sa.Column("validation_steps_json", sa.JSON(), nullable=False),
        sa.Column("rollback_plan", sa.Text(), nullable=False),
        sa.Column("analysis_mode", sa.String(length=32), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=True),
        sa.Column("model", sa.String(length=128), nullable=True),
        sa.Column("prompt_version", sa.String(length=64), nullable=True),
        sa.Column("rule_version", sa.String(length=64), nullable=False),
        sa.Column("evidence_version", sa.String(length=64), nullable=False),
        sa.Column("cache_key", sa.String(length=128), nullable=False),
        sa.Column("cache_hit", sa.Boolean(), nullable=False),
        sa.Column(
            "generated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "connection_id",
            "workspace_id",
            "recommendation_id",
            name="uq_dbx_opt_recommendation_scope",
        ),
    )
    op.create_index(
        "ix_databricks_optimization_recommendations_job_id",
        "databricks_optimization_recommendations",
        ["job_id"],
    )
    op.create_index(
        "ix_databricks_optimization_recommendations_cache_key",
        "databricks_optimization_recommendations",
        ["cache_key"],
    )

    op.create_table(
        "databricks_ai_invocation_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("connection_id", sa.String(length=128), nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False),
        sa.Column("invocation_id", sa.String(length=128), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("analysis_mode", sa.String(length=32), nullable=False),
        sa.Column("prompt_version", sa.String(length=64), nullable=False),
        sa.Column("cache_key", sa.String(length=128), nullable=False),
        sa.Column("cache_hit", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("human_approved", sa.Boolean(), nullable=False),
        sa.Column("approval_note", sa.Text(), nullable=True),
        sa.Column("prompt_tokens", sa.Integer(), nullable=True),
        sa.Column("completion_tokens", sa.Integer(), nullable=True),
        sa.Column("total_tokens", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("invocation_id"),
    )
    op.create_index(
        "ix_databricks_ai_invocation_records_cache_key",
        "databricks_ai_invocation_records",
        ["cache_key"],
    )

    op.create_table(
        "databricks_optimization_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("connection_id", sa.String(length=128), nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False),
        sa.Column("run_key", sa.String(length=128), nullable=False),
        sa.Column("analysis_mode", sa.String(length=32), nullable=False),
        sa.Column("rule_version", sa.String(length=64), nullable=False),
        sa.Column("scoring_version", sa.String(length=64), nullable=False),
        sa.Column("evidence_version", sa.String(length=64), nullable=False),
        sa.Column("source_hash", sa.String(length=128), nullable=True),
        sa.Column("recommendation_count", sa.Integer(), nullable=False),
        sa.Column("standalone_samples_excluded", sa.Integer(), nullable=False),
        sa.Column("limitations_json", sa.JSON(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_key"),
    )


def downgrade() -> None:
    op.drop_table("databricks_optimization_runs")
    op.drop_index(
        "ix_databricks_ai_invocation_records_cache_key",
        table_name="databricks_ai_invocation_records",
    )
    op.drop_table("databricks_ai_invocation_records")
    op.drop_index(
        "ix_databricks_optimization_recommendations_cache_key",
        table_name="databricks_optimization_recommendations",
    )
    op.drop_index(
        "ix_databricks_optimization_recommendations_job_id",
        table_name="databricks_optimization_recommendations",
    )
    op.drop_table("databricks_optimization_recommendations")
    op.drop_index(
        "ix_databricks_complexity_assessments_job_id",
        table_name="databricks_complexity_assessments",
    )
    op.drop_table("databricks_complexity_assessments")

