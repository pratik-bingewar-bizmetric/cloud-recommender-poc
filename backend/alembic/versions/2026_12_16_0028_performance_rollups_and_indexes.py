"""Performance rollups, composite billing index, and fail-closed RLS (Phase 05.8b).

Revision ID: 2026_12_16_0028
Revises: 2026_12_16_0027
Create Date: 2026-12-16 21:30:00
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "2026_12_16_0028"
down_revision = "2026_12_16_0027"
branch_labels = None
depends_on = None

_FAIL_CLOSED_POLICY_EXPR = (
    "CASE "
    "WHEN current_setting('app.require_tenant_context', true) = 'on' THEN "
    "NULLIF(current_setting('app.current_tenant_id', true), '') IS NOT NULL "
    "AND tenant_id = current_setting('app.current_tenant_id', true) "
    "ELSE "
    "tenant_id = COALESCE(NULLIF(current_setting('app.current_tenant_id', true), ''), 'default') "
    "END"
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    existing_indexes = {
        idx["name"] for idx in inspector.get_indexes("billing_usage_records") if idx.get("name")
    }
    if "ix_billing_usage_ws_date_unit" not in existing_indexes:
        op.create_index(
            "ix_billing_usage_ws_date_unit",
            "billing_usage_records",
            ["tenant_id", "workspace_id", "usage_date", "usage_unit"],
        )

    if not inspector.has_table("finops_daily_cost_rollups"):
        id_type: sa.types.TypeEngine[object] = (
            postgresql.UUID(as_uuid=True) if bind.dialect.name == "postgresql" else sa.String(36)
        )
        op.create_table(
            "finops_daily_cost_rollups",
            sa.Column("id", id_type, primary_key=True),
            sa.Column(
                "tenant_id",
                sa.String(128),
                nullable=False,
                server_default="default",
            ),
            sa.Column("workspace_id", sa.String(128), nullable=False),
            sa.Column("usage_date", sa.String(20), nullable=False),
            sa.Column("cloud", sa.String(32), nullable=False),
            sa.Column("sku_name", sa.String(200), nullable=False),
            sa.Column("billing_origin_product", sa.String(100), nullable=True),
            sa.Column("usage_unit", sa.String(50), nullable=False),
            sa.Column(
                "record_type",
                sa.String(32),
                nullable=False,
                server_default="ORIGINAL",
            ),
            sa.Column("cost_basis", sa.String(64), nullable=False),
            sa.Column("match_status", sa.String(32), nullable=False),
            sa.Column(
                "pricing_matched",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            ),
            sa.Column("currency", sa.String(16), nullable=True),
            sa.Column(
                "total_usage_quantity",
                sa.Numeric(38, 18),
                nullable=False,
                server_default="0",
            ),
            sa.Column("total_effective_cost", sa.Numeric(38, 18), nullable=True),
            sa.Column("row_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
        )
        op.create_index(
            "ix_finops_rollups_tenant_id",
            "finops_daily_cost_rollups",
            ["tenant_id"],
        )
        op.create_index(
            "ix_finops_rollups_workspace_id",
            "finops_daily_cost_rollups",
            ["workspace_id"],
        )
        op.create_index(
            "ix_finops_rollups_usage_date",
            "finops_daily_cost_rollups",
            ["usage_date"],
        )
        op.create_index(
            "ix_finops_rollups_tenant_ws_date",
            "finops_daily_cost_rollups",
            ["tenant_id", "workspace_id", "usage_date"],
        )

    if bind.dialect.name == "postgresql":
        op.execute(
            sa.text(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS uq_finops_daily_cost_rollups_dim
                ON finops_daily_cost_rollups (
                    tenant_id,
                    workspace_id,
                    usage_date,
                    cloud,
                    sku_name,
                    COALESCE(billing_origin_product, ''),
                    usage_unit,
                    record_type,
                    cost_basis,
                    match_status,
                    pricing_matched,
                    COALESCE(currency, '')
                )
                """
            )
        )
        op.execute(
            sa.text(
                """
                INSERT INTO finops_daily_cost_rollups (
                    id,
                    tenant_id,
                    workspace_id,
                    usage_date,
                    cloud,
                    sku_name,
                    billing_origin_product,
                    usage_unit,
                    record_type,
                    cost_basis,
                    match_status,
                    pricing_matched,
                    currency,
                    total_usage_quantity,
                    total_effective_cost,
                    row_count,
                    updated_at
                )
                SELECT
                    gen_random_uuid(),
                    tenant_id,
                    workspace_id,
                    usage_date,
                    cloud,
                    sku_name,
                    billing_origin_product,
                    usage_unit,
                    COALESCE(record_type, 'ORIGINAL'),
                    COALESCE(cost_basis, 'LIST_PRICE_ESTIMATE'),
                    COALESCE(match_status, 'NO_PRICE'),
                    COALESCE(pricing_matched, FALSE),
                    currency,
                    COALESCE(SUM(usage_quantity), 0),
                    SUM(effective_cost),
                    COUNT(*),
                    NOW()
                FROM billing_usage_records
                GROUP BY
                    tenant_id,
                    workspace_id,
                    usage_date,
                    cloud,
                    sku_name,
                    billing_origin_product,
                    usage_unit,
                    COALESCE(record_type, 'ORIGINAL'),
                    COALESCE(cost_basis, 'LIST_PRICE_ESTIMATE'),
                    COALESCE(match_status, 'NO_PRICE'),
                    COALESCE(pricing_matched, FALSE),
                    currency
                ON CONFLICT DO NOTHING
                """
            )
        )
        op.execute(sa.text('ALTER TABLE "finops_daily_cost_rollups" ENABLE ROW LEVEL SECURITY'))
        op.execute(sa.text('ALTER TABLE "finops_daily_cost_rollups" FORCE ROW LEVEL SECURITY'))
        op.execute(
            sa.text('DROP POLICY IF EXISTS tenant_isolation_policy ON "finops_daily_cost_rollups"')
        )
        op.execute(
            sa.text(
                'CREATE POLICY tenant_isolation_policy ON "finops_daily_cost_rollups" '
                f"USING ({_FAIL_CLOSED_POLICY_EXPR}) "
                f"WITH CHECK ({_FAIL_CLOSED_POLICY_EXPR})"
            )
        )
        op.execute(
            sa.text(
                """
                DO $$
                BEGIN
                    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finops_app_runtime') THEN
                        GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE finops_daily_cost_rollups TO finops_app_runtime;
                    END IF;
                EXCEPTION WHEN insufficient_privilege THEN
                    NULL;
                END $$;
                """
            )
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("finops_daily_cost_rollups"):
        op.drop_table("finops_daily_cost_rollups")
    existing_indexes = {
        idx["name"] for idx in inspector.get_indexes("billing_usage_records") if idx.get("name")
    }
    if "ix_billing_usage_ws_date_unit" in existing_indexes:
        op.drop_index("ix_billing_usage_ws_date_unit", table_name="billing_usage_records")
