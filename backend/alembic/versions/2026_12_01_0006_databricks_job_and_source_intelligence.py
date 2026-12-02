"""Databricks Job, Task, Run, and Source Code Intelligence tables (Phase D3 & D4).

Revision ID: 2026_12_01_0006
Revises: 2026_11_16_0005
Create Date: 2026-12-01 10:15:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "2026_12_01_0006"
down_revision: str | None = "2026_11_16_0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "databricks_job_snapshots",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(64), nullable=False, server_default="default"),
        sa.Column("connection_id", sa.String(128), nullable=False),
        sa.Column("workspace_id", sa.String(64), nullable=False),
        sa.Column("job_id", sa.String(64), nullable=False),
        sa.Column("job_name", sa.String(512), nullable=False),
        sa.Column("cloud", sa.String(20), nullable=False, server_default="aws"),
        sa.Column("creator_user_name", sa.String(256), nullable=True),
        sa.Column("created_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("schedule_quartz_expression", sa.String(128), nullable=True),
        sa.Column("schedule_timezone", sa.String(64), nullable=True),
        sa.Column("schedule_paused", sa.Boolean(), nullable=True),
        sa.Column("max_concurrent_runs", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("timeout_seconds", sa.Integer(), nullable=True),
        sa.Column("task_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("dag_depth", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "workload_category", sa.String(64), nullable=False, server_default="other_or_unknown"
        ),
        sa.Column(
            "job_complexity", sa.String(64), nullable=False, server_default="insufficient_evidence"
        ),
        sa.Column(
            "preliminary_classification",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "history_status", sa.String(64), nullable=False, server_default="HISTORY_UNAVAILABLE"
        ),
        sa.Column("has_more_runs", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("observation_window_runs", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("coverage_note", sa.Text(), nullable=True),
        sa.Column(
            "tags", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column(
            "performance_metrics",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "optimization_evidence",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "last_ingested_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "tenant_id", "connection_id", "workspace_id", "job_id", name="uq_dbx_job_snapshot_scope"
        ),
    )
    op.create_index(
        "ix_dbx_job_snapshot_conn_ws", "databricks_job_snapshots", ["connection_id", "workspace_id"]
    )

    op.create_table(
        "databricks_job_tasks",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(64), nullable=False, server_default="default"),
        sa.Column("connection_id", sa.String(128), nullable=False),
        sa.Column("workspace_id", sa.String(64), nullable=False),
        sa.Column("job_id", sa.String(64), nullable=False),
        sa.Column("task_key", sa.String(256), nullable=False),
        sa.Column("task_type", sa.String(64), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "depends_on", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column("target_reference", sa.Text(), nullable=True),
        sa.Column("source_type", sa.String(64), nullable=True),
        sa.Column(
            "source_status", sa.String(64), nullable=False, server_default="SOURCE_UNAVAILABLE"
        ),
        sa.Column("compute_type", sa.String(64), nullable=False, server_default="UNKNOWN"),
        sa.Column("spot_policy", sa.String(64), nullable=False, server_default="UNKNOWN"),
        sa.Column("cluster_mode", sa.String(64), nullable=True),
        sa.Column("cluster_id", sa.String(128), nullable=True),
        sa.Column("new_cluster_node_type", sa.String(64), nullable=True),
        sa.Column("new_cluster_num_workers", sa.Integer(), nullable=True),
        sa.Column("timeout_seconds", sa.Integer(), nullable=True),
        sa.Column("max_retries", sa.Integer(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "connection_id",
            "workspace_id",
            "job_id",
            "task_key",
            name="uq_dbx_job_task_scope",
        ),
    )
    op.create_index(
        "ix_dbx_job_tasks_job", "databricks_job_tasks", ["connection_id", "workspace_id", "job_id"]
    )

    op.create_table(
        "databricks_job_runs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(64), nullable=False, server_default="default"),
        sa.Column("connection_id", sa.String(128), nullable=False),
        sa.Column("workspace_id", sa.String(64), nullable=False),
        sa.Column("job_id", sa.String(64), nullable=False),
        sa.Column("run_id", sa.String(64), nullable=False),
        sa.Column("run_name", sa.String(512), nullable=True),
        sa.Column("run_type", sa.String(64), nullable=False, server_default="JOB_RUN"),
        sa.Column("creator_user_name", sa.String(256), nullable=True),
        sa.Column("state", sa.String(64), nullable=False),
        sa.Column("result_state", sa.String(64), nullable=True),
        sa.Column("start_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("run_duration_seconds", sa.Float(), nullable=False, server_default="0"),
        sa.Column("execution_duration_seconds", sa.Float(), nullable=False, server_default="0"),
        sa.Column("setup_duration_seconds", sa.Float(), nullable=False, server_default="0"),
        sa.Column("cleanup_duration_seconds", sa.Float(), nullable=False, server_default="0"),
        sa.Column("task_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tasks_succeeded", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tasks_failed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sanitized_error", sa.Text(), nullable=True),
        sa.Column(
            "task_runs_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "ingested_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "connection_id",
            "workspace_id",
            "job_id",
            "run_id",
            name="uq_dbx_job_run_scope",
        ),
    )
    op.create_index(
        "ix_dbx_job_runs_job", "databricks_job_runs", ["connection_id", "workspace_id", "job_id"]
    )

    op.create_table(
        "databricks_ingestion_checkpoints",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(64), nullable=False, server_default="default"),
        sa.Column("connection_id", sa.String(128), nullable=False),
        sa.Column("workspace_id", sa.String(64), nullable=False),
        sa.Column("domain", sa.String(64), nullable=False),
        sa.Column("status", sa.String(64), nullable=False),
        sa.Column("records_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("observation_window", sa.String(128), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "last_refreshed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "connection_id",
            "workspace_id",
            "domain",
            name="uq_dbx_ingestion_checkpoint_scope",
        ),
    )

    op.create_table(
        "databricks_source_records",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(64), nullable=False, server_default="default"),
        sa.Column("connection_id", sa.String(128), nullable=False),
        sa.Column("workspace_id", sa.String(64), nullable=False),
        sa.Column("job_id", sa.String(64), nullable=False),
        sa.Column("task_key", sa.String(256), nullable=False),
        sa.Column("source_type", sa.String(64), nullable=False),
        sa.Column("original_path", sa.Text(), nullable=True),
        sa.Column("normalized_path", sa.Text(), nullable=True),
        sa.Column("workspace_object_id", sa.String(64), nullable=True),
        sa.Column("source_language", sa.String(32), nullable=True),
        sa.Column("git_url", sa.Text(), nullable=True),
        sa.Column("git_branch", sa.String(128), nullable=True),
        sa.Column("git_commit_sha", sa.String(64), nullable=True),
        sa.Column("source_revision", sa.String(128), nullable=True),
        sa.Column("sha256_hash", sa.String(64), nullable=True),
        sa.Column("source_size_bytes", sa.Integer(), nullable=True),
        sa.Column("last_modified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "retrieved_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("accessibility_status", sa.String(64), nullable=False),
        sa.Column("association_evidence", sa.Text(), nullable=False),
        sa.Column(
            "historical_revision_available",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "is_standalone_sample", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("analyzer_version", sa.String(32), nullable=False, server_default="d4-v1"),
        sa.Column("error_detail", sa.Text(), nullable=True),
        sa.Column(
            "complexity_metrics",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "dependencies",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("finding_count", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint(
            "tenant_id",
            "connection_id",
            "workspace_id",
            "job_id",
            "task_key",
            name="uq_dbx_source_record_scope",
        ),
    )
    op.create_index(
        "ix_dbx_source_record_ws_job",
        "databricks_source_records",
        ["connection_id", "workspace_id", "job_id"],
    )

    op.create_table(
        "databricks_source_findings",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("finding_id", sa.String(128), nullable=False),
        sa.Column("tenant_id", sa.String(64), nullable=False, server_default="default"),
        sa.Column("connection_id", sa.String(128), nullable=False),
        sa.Column("workspace_id", sa.String(64), nullable=False),
        sa.Column("job_id", sa.String(64), nullable=False),
        sa.Column("task_key", sa.String(256), nullable=False),
        sa.Column("source_object_id", sa.String(64), nullable=True),
        sa.Column("source_path", sa.Text(), nullable=True),
        sa.Column("source_hash", sa.String(64), nullable=True),
        sa.Column("language", sa.String(32), nullable=False),
        sa.Column("rule_id", sa.String(64), nullable=False),
        sa.Column("finding_category", sa.String(64), nullable=False),
        sa.Column("severity", sa.String(32), nullable=False),
        sa.Column("source_location", sa.String(128), nullable=False),
        sa.Column("sanitized_evidence", sa.Text(), nullable=False),
        sa.Column("observed_pattern", sa.Text(), nullable=False),
        sa.Column("potential_impact", sa.Text(), nullable=False),
        sa.Column("proposed_improvement", sa.Text(), nullable=False),
        sa.Column("applicability_conditions", sa.Text(), nullable=False),
        sa.Column("confidence", sa.String(32), nullable=False),
        sa.Column("confidence_rationale", sa.Text(), nullable=False),
        sa.Column("missing_evidence", sa.Text(), nullable=True),
        sa.Column("estimated_effort", sa.String(32), nullable=True),
        sa.Column("validation_approach", sa.Text(), nullable=False),
        sa.Column(
            "retrieved_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "connection_id",
            "workspace_id",
            "finding_id",
            name="uq_dbx_source_finding_scope",
        ),
    )
    op.create_index(
        "ix_dbx_source_findings_job",
        "databricks_source_findings",
        ["connection_id", "workspace_id", "job_id"],
    )


def downgrade() -> None:
    op.drop_table("databricks_source_findings")
    op.drop_table("databricks_source_records")
    op.drop_table("databricks_ingestion_checkpoints")
    op.drop_table("databricks_job_runs")
    op.drop_table("databricks_job_tasks")
    op.drop_table("databricks_job_snapshots")
