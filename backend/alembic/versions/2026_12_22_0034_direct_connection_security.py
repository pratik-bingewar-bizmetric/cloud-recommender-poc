"""Phase R12: secure direct_restricted mode via non-owner API login provisioning.

Corrects the broken ``definer_bypass`` approach (a caller-controlled session variable
cannot authorize RLS bypass). Restores ``definer_owner_access`` policies from migration
0033, which are secure when the application login is not the table owner.

Architecture: migrations run as the schema owner (e.g. ``unifiedcloudfinops_rw``); the
application connects as a separate non-owner login (e.g. ``finops_api``) that has only
explicit DML grants.  ``definer_owner_access`` policies match only inside SECURITY DEFINER
functions (which run as the function owner = table owner), never during normal API queries
(where ``current_user`` is the non-owner login).

Adds ``finops_grant_api_access(text)`` — a one-call provisioning helper so the DBA action
is two SQL statements total: ``CREATE ROLE ... LOGIN`` then ``SELECT finops_grant_api_access('...')``.

Revision ID: 2026_12_22_0034
Revises: 2026_12_17_0033
"""

from __future__ import annotations

from alembic import op

revision = "2026_12_22_0034"
down_revision = "2026_12_17_0033"
branch_labels = None
depends_on = None

OWNER_POLICY = "definer_owner_access"
BROKEN_POLICY = "definer_bypass"

DEFINER_TABLES: tuple[str, ...] = (
    "app_user_sessions",
    "microsoft_oauth_states",
    "notification_events",
    "notification_device_subscriptions",
    "customer_refresh_settings",
    "finops_ingestion_jobs",
)

FUNCTIONS_0033: dict[str, str] = {
    "finops_app_session_lookup(text)": """
        CREATE OR REPLACE FUNCTION public.finops_app_session_lookup(p_token_hash text)
        RETURNS TABLE (session_id text, user_id text, username text, owner_key text,
                       csrf_token text, remember_me boolean, expires_at timestamptz)
        LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, public, pg_temp
        AS $$
            SELECT s.id::text, s.user_id::text, s.username::text, s.owner_key::text,
                   s.csrf_token::text, s.remember_me, s.expires_at
              FROM public.app_user_sessions s
             WHERE p_token_hash IS NOT NULL
               AND length(p_token_hash) = 64
               AND s.session_token_hash = p_token_hash
               AND s.revoked_at IS NULL
               AND s.expires_at > now()
             LIMIT 1
        $$;
    """,
    "finops_consume_oauth_state(text)": """
        CREATE OR REPLACE FUNCTION public.finops_consume_oauth_state(p_state text)
        RETURNS TABLE (o_outcome text, o_nonce text, o_code_verifier text, o_owner_key text,
                       o_finops_user_id text, o_finops_tenant_id text, o_return_to text,
                       o_pending_context text)
        LANGUAGE plpgsql VOLATILE SECURITY DEFINER
        SET search_path = pg_catalog, public, pg_temp
        AS $$
        DECLARE
            r public.microsoft_oauth_states%ROWTYPE;
        BEGIN
            IF p_state IS NULL OR length(p_state) < 16 OR length(p_state) > 128 THEN
                RETURN;
            END IF;
            SELECT * INTO r FROM public.microsoft_oauth_states s
             WHERE s.state = p_state FOR UPDATE;
            IF NOT FOUND THEN
                RETURN;
            END IF;
            IF r.consumed_at IS NOT NULL THEN
                o_outcome := 'replay';
                RETURN NEXT;
                RETURN;
            END IF;
            UPDATE public.microsoft_oauth_states SET consumed_at = now() WHERE state = p_state;
            IF r.expires_at <= now() THEN
                o_outcome := 'expired';
                RETURN NEXT;
                RETURN;
            END IF;
            o_outcome := 'ok';
            o_nonce := r.nonce;
            o_code_verifier := r.code_verifier;
            o_owner_key := r.owner_key;
            o_finops_user_id := r.finops_user_id;
            o_finops_tenant_id := r.finops_tenant_id;
            o_return_to := r.return_to;
            o_pending_context := r.pending_request_context_json::text;
            RETURN NEXT;
        END
        $$;
    """,
    "finops_claim_notification_outbox(integer)": """
        CREATE OR REPLACE FUNCTION public.finops_claim_notification_outbox(p_limit integer)
        RETURNS TABLE (event_id text, tenant_id text)
        LANGUAGE sql VOLATILE SECURITY DEFINER
        SET search_path = pg_catalog, public, pg_temp
        AS $$
            UPDATE public.notification_events e
               SET outbox_status = 'processing'
             WHERE e.id IN (
                   SELECT c.id FROM public.notification_events c
                    WHERE c.outbox_status = 'pending'
                      AND c.cancelled_at IS NULL
                      AND c.deliver_after <= now()
                    ORDER BY c.deliver_after
                    LIMIT GREATEST(1, LEAST(COALESCE(p_limit, 20), 100))
                    FOR UPDATE SKIP LOCKED)
            RETURNING e.id::text, split_part(e.owner_key, ':', 1)
        $$;
    """,
    "finops_revoke_push_endpoint_elsewhere(text, text)": """
        CREATE OR REPLACE FUNCTION public.finops_revoke_push_endpoint_elsewhere(
            p_endpoint_hash text, p_owner_key text)
        RETURNS integer
        LANGUAGE plpgsql VOLATILE SECURITY DEFINER
        SET search_path = pg_catalog, public, pg_temp
        AS $$
        DECLARE
            n integer := 0;
            caller_tenant text := COALESCE(current_setting('app.current_tenant_id', true), '');
        BEGIN
            IF caller_tenant = '' OR p_owner_key IS NULL
               OR lower(split_part(p_owner_key, ':', 1)) <> lower(caller_tenant)
               OR p_endpoint_hash IS NULL OR length(p_endpoint_hash) <> 64 THEN
                RETURN 0;
            END IF;
            UPDATE public.notification_device_subscriptions d
               SET enabled = false, revoked_at = now()
             WHERE d.endpoint_hash = p_endpoint_hash
               AND d.owner_key <> p_owner_key
               AND d.enabled;
            GET DIAGNOSTICS n = ROW_COUNT;
            RETURN n;
        END
        $$;
    """,
    "finops_schedulable_tenants()": """
        CREATE OR REPLACE FUNCTION public.finops_schedulable_tenants()
        RETURNS TABLE (tenant_id text)
        LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, public, pg_temp
        AS $$
            SELECT DISTINCT s.tenant_id::text
              FROM public.customer_refresh_settings s
             WHERE s.tenant_id IS NOT NULL AND s.tenant_id <> ''
            UNION
            SELECT DISTINCT j.tenant_id::text
              FROM public.finops_ingestion_jobs j
             WHERE j.tenant_id IS NOT NULL AND j.tenant_id <> ''
               AND j.status <> 'DEAD_LETTER'
        $$;
    """,
}

PROVISIONING_FUNCTION = """
CREATE OR REPLACE FUNCTION public.finops_grant_api_access(p_role_name text)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $$
BEGIN
    IF p_role_name IS NULL OR length(trim(p_role_name)) = 0 THEN
        RAISE EXCEPTION 'role name must not be empty';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = p_role_name) THEN
        RAISE EXCEPTION 'role % does not exist — create it first with CREATE ROLE ... LOGIN', p_role_name;
    END IF;

    EXECUTE format('GRANT USAGE ON SCHEMA public TO %I', p_role_name);
    EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO %I', p_role_name);
    EXECUTE format('GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO %I', p_role_name);
    EXECUTE format('GRANT EXECUTE ON FUNCTION public.finops_app_session_lookup(text) TO %I', p_role_name);
    EXECUTE format('GRANT EXECUTE ON FUNCTION public.finops_consume_oauth_state(text) TO %I', p_role_name);
    EXECUTE format('GRANT EXECUTE ON FUNCTION public.finops_claim_notification_outbox(integer) TO %I', p_role_name);
    EXECUTE format('GRANT EXECUTE ON FUNCTION public.finops_revoke_push_endpoint_elsewhere(text, text) TO %I', p_role_name);
    EXECUTE format('GRANT EXECUTE ON FUNCTION public.finops_schedulable_tenants() TO %I', p_role_name);
END
$$;
"""


def _owner_predicate(table: str) -> str:
    return (
        "current_user = (SELECT r.rolname FROM pg_catalog.pg_class c "
        "JOIN pg_catalog.pg_roles r ON r.oid = c.relowner "
        f"WHERE c.oid = 'public.{table}'::regclass)"
    )


def _if_runtime(sql: str) -> str:
    return (
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finops_app_runtime') "
        f"THEN {sql} END IF; END $$;"
    )


def upgrade() -> None:
    for table in DEFINER_TABLES:
        pred = _owner_predicate(table)
        op.execute(
            f"""
            DO $$
            BEGIN
                IF to_regclass('public.{table}') IS NOT NULL THEN
                    EXECUTE 'DROP POLICY IF EXISTS {BROKEN_POLICY} ON {table}';
                    EXECUTE 'DROP POLICY IF EXISTS {OWNER_POLICY} ON {table}';
                    EXECUTE $p$CREATE POLICY {OWNER_POLICY} ON {table}
                        USING ({pred}) WITH CHECK ({pred})$p$;
                END IF;
            END
            $$;
            """
        )

    for signature, ddl in FUNCTIONS_0033.items():
        op.execute(ddl)
        op.execute(f"REVOKE ALL ON FUNCTION public.{signature} FROM PUBLIC")
        op.execute(
            _if_runtime(
                f"GRANT EXECUTE ON FUNCTION public.{signature} TO finops_app_runtime;"
            )
        )

    op.execute("REVOKE ALL ON FUNCTION public.finops_schedulable_tenants() FROM PUBLIC")
    op.execute(
        _if_runtime(
            "GRANT EXECUTE ON FUNCTION public.finops_schedulable_tenants() TO finops_app_runtime;"
        )
    )

    op.execute(PROVISIONING_FUNCTION)
    op.execute("REVOKE ALL ON FUNCTION public.finops_grant_api_access(text) FROM PUBLIC")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS public.finops_grant_api_access(text)")
    for table in DEFINER_TABLES:
        op.execute(
            f"DO $$ BEGIN IF to_regclass('public.{table}') IS NOT NULL THEN "
            f"EXECUTE 'DROP POLICY IF EXISTS {BROKEN_POLICY} ON {table}'; END IF; END $$;"
        )
