"""Phase D9.6.2C: AWS Glue Workload, Job Run & Workflow Intelligence.

Revision ID: 2026_12_03_0014
Revises: 2026_12_03_0013
Create Date: 2026-12-03
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "2026_12_03_0014"
down_revision = "2026_12_03_0013"
branch_labels = None
depends_on = None


def _json_type() -> sa.JSON[sa.Any]:
    return sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "aws_glue_jobs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("owner_key", sa.String(length=140), nullable=False),
        sa.Column("connection_id", sa.String(length=64), nullable=False),
        sa.Column("account_id", sa.String(length=32), nullable=False),
        sa.Column("region", sa.String(length=32), nullable=False),
        sa.Column("job_name", sa.String(length=256), nullable=False),
        sa.Column("command_name", sa.String(length=64), nullable=False),
        sa.Column("glue_version", sa.String(length=32), nullable=True),
        sa.Column("worker_type", sa.String(length=32), nullable=True),
        sa.Column("number_of_workers", sa.Integer(), nullable=True),
        sa.Column("max_capacity", sa.Float(), nullable=True),
        sa.Column("role_arn", sa.String(length=512), nullable=True),
        sa.Column("role_name", sa.String(length=256), nullable=True),
        sa.Column("role_status", sa.String(length=48), nullable=False),
        sa.Column(
            "safe_arguments_json", _json_type(), nullable=False, server_default=sa.text("'{}'")
        ),
        sa.Column(
            "sensitive_arg_keys_json", _json_type(), nullable=False, server_default=sa.text("'[]'")
        ),
        sa.Column("tags_json", _json_type(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column(
            "last_synced_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_key", "connection_id", "region", "job_name", name="uq_aws_glue_job"
        ),
    )
    op.create_index("ix_aws_glue_jobs_owner_conn", "aws_glue_jobs", ["owner_key", "connection_id"])

    op.create_table(
        "aws_glue_job_runs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("owner_key", sa.String(length=140), nullable=False),
        sa.Column("connection_id", sa.String(length=64), nullable=False),
        sa.Column("account_id", sa.String(length=32), nullable=False),
        sa.Column("region", sa.String(length=32), nullable=False),
        sa.Column("job_name", sa.String(length=256), nullable=False),
        sa.Column("run_id", sa.String(length=256), nullable=False),
        sa.Column("job_run_state", sa.String(length=48), nullable=False),
        sa.Column("started_on", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_on", sa.DateTime(timezone=True), nullable=True),
        sa.Column("execution_time_seconds", sa.Integer(), nullable=True),
        sa.Column("worker_type", sa.String(length=32), nullable=True),
        sa.Column("number_of_workers", sa.Integer(), nullable=True),
        sa.Column("dpu_seconds", sa.Float(), nullable=True),
        sa.Column("attempt", sa.Integer(), nullable=True),
        sa.Column("error_message_redacted", sa.Text(), nullable=True),
        sa.Column(
            "last_synced_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_key", "connection_id", "region", "job_name", "run_id", name="uq_aws_glue_job_run"
        ),
    )
    op.create_index(
        "ix_aws_glue_runs_owner_conn", "aws_glue_job_runs", ["owner_key", "connection_id"]
    )

    op.create_table(
        "aws_glue_workflows",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("owner_key", sa.String(length=140), nullable=False),
        sa.Column("connection_id", sa.String(length=64), nullable=False),
        sa.Column("account_id", sa.String(length=32), nullable=False),
        sa.Column("region", sa.String(length=32), nullable=False),
        sa.Column("workflow_name", sa.String(length=256), nullable=False),
        sa.Column("nodes_json", _json_type(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("edges_json", _json_type(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column(
            "broken_dependencies_json", _json_type(), nullable=False, server_default=sa.text("'[]'")
        ),
        sa.Column("last_run_status", sa.String(length=48), nullable=True),
        sa.Column(
            "last_synced_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_key", "connection_id", "region", "workflow_name", name="uq_aws_glue_workflow"
        ),
    )
    op.create_index(
        "ix_aws_glue_wf_owner_conn", "aws_glue_workflows", ["owner_key", "connection_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_aws_glue_wf_owner_conn", table_name="aws_glue_workflows")
    op.drop_table("aws_glue_workflows")
    op.drop_index("ix_aws_glue_runs_owner_conn", table_name="aws_glue_job_runs")
    op.drop_table("aws_glue_job_runs")
    op.drop_index("ix_aws_glue_jobs_owner_conn", table_name="aws_glue_jobs")
    op.drop_table("aws_glue_jobs")
