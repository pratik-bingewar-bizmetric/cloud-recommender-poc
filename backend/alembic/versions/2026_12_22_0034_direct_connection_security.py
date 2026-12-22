"""Phase R12: replace owner-based definer access with session-variable bypass.

Eliminates the ``definer_owner_access`` policies that checked
``current_user = table_owner`` — a predicate that grants unrestricted access when
the runtime login IS the table owner (the case in Azure ``direct_restricted`` mode
where the migration runner and the app login are the same role).

Replacement: ``definer_bypass`` policies that check
``current_setting('app.definer_bypass', true) = 'active'``.  This variable is set
only inside SECURITY DEFINER functions (transaction-local, exception-safe reset),
so the runtime login never bypasses tenant RLS during normal API queries.

All five SECURITY DEFINER functions are recreated as PL/pgSQL with proper bypass
variable management.  EXECUTE is granted to the current user (always) and
conditionally to ``finops_app_runtime`` (if the role exists).

Revision ID: 2026_12_22_0034
Revises: 2026_12_17_0033
"""

from __future__ import annotations

from alembic import op

revision = "2026_12_22_0034"
down_revision = "2026_12_17_0033"
branch_labels = None
depends_on = None

OLD_POLICY = "definer_owner_access"
NEW_POLICY = "definer_bypass"
BYPASS_PREDICATE = "current_setting('app.definer_bypass', true) = 'active'"

DEFINER_TABLES: tuple[str, ...] = (
    "app_user_sessions",
    "microsoft_oauth_states",
    "notification_events",
    "notification_device_subscriptions",
    "customer_refresh_settings",
    "finops_ingestion_jobs",
)

FUNCTIONS: dict[str, str] = {
    "finops_app_session_lookup(text)": """
        CREATE OR REPLACE FUNCTION public.finops_app_session_lookup(p_token_hash text)
        RETURNS TABLE (session_id text, user_id text, username text, owner_key text,
                       csrf_token text, remember_me boolean, expires_at timestamptz)
        LANGUAGE plpgsql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, public, pg_temp
        AS $$
        BEGIN
            PERFORM set_config('app.definer_bypass', 'active', true);
            RETURN QUERY
                SELECT s.id::text, s.user_id::text, s.username::text, s.owner_key::text,
                       s.csrf_token::text, s.remember_me, s.expires_at
                  FROM public.app_user_sessions s
                 WHERE p_token_hash IS NOT NULL
                   AND length(p_token_hash) = 64
                   AND s.session_token_hash = p_token_hash
                   AND s.revoked_at IS NULL
                   AND s.expires_at > now()
                 LIMIT 1;
            PERFORM set_config('app.definer_bypass', '', true);
        EXCEPTION WHEN OTHERS THEN
            PERFORM set_config('app.definer_bypass', '', true);
            RAISE;
        END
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
            PERFORM set_config('app.definer_bypass', 'active', true);

            IF p_state IS NULL OR length(p_state) < 16 OR length(p_state) > 128 THEN
                PERFORM set_config('app.definer_bypass', '', true);
                RETURN;
            END IF;
            SELECT * INTO r FROM public.microsoft_oauth_states s
             WHERE s.state = p_state FOR UPDATE;
            IF NOT FOUND THEN
                PERFORM set_config('app.definer_bypass', '', true);
                RETURN;
            END IF;
            IF r.consumed_at IS NOT NULL THEN
                o_outcome := 'replay';
                PERFORM set_config('app.definer_bypass', '', true);
                RETURN NEXT;
                RETURN;
            END IF;
            UPDATE public.microsoft_oauth_states SET consumed_at = now() WHERE state = p_state;
            IF r.expires_at <= now() THEN
                o_outcome := 'expired';
                PERFORM set_config('app.definer_bypass', '', true);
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
            PERFORM set_config('app.definer_bypass', '', true);
            RETURN NEXT;
        EXCEPTION WHEN OTHERS THEN
            PERFORM set_config('app.definer_bypass', '', true);
            RAISE;
        END
        $$;
    """,
    "finops_claim_notification_outbox(integer)": """
        CREATE OR REPLACE FUNCTION public.finops_claim_notification_outbox(p_limit integer)
        RETURNS TABLE (event_id text, tenant_id text)
        LANGUAGE plpgsql VOLATILE SECURITY DEFINER
        SET search_path = pg_catalog, public, pg_temp
        AS $$
        BEGIN
            PERFORM set_config('app.definer_bypass', 'active', true);
            RETURN QUERY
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
                RETURNING e.id::text, split_part(e.owner_key, ':', 1);
            PERFORM set_config('app.definer_bypass', '', true);
        EXCEPTION WHEN OTHERS THEN
            PERFORM set_config('app.definer_bypass', '', true);
            RAISE;
        END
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
            PERFORM set_config('app.definer_bypass', 'active', true);

            IF caller_tenant = '' OR p_owner_key IS NULL
               OR lower(split_part(p_owner_key, ':', 1)) <> lower(caller_tenant)
               OR p_endpoint_hash IS NULL OR length(p_endpoint_hash) <> 64 THEN
                PERFORM set_config('app.definer_bypass', '', true);
                RETURN 0;
            END IF;
            UPDATE public.notification_device_subscriptions d
               SET enabled = false, revoked_at = now()
             WHERE d.endpoint_hash = p_endpoint_hash
               AND d.owner_key <> p_owner_key
               AND d.enabled;
            GET DIAGNOSTICS n = ROW_COUNT;
            PERFORM set_config('app.definer_bypass', '', true);
            RETURN n;
        EXCEPTION WHEN OTHERS THEN
            PERFORM set_config('app.definer_bypass', '', true);
            RAISE;
        END
        $$;
    """,
    "finops_schedulable_tenants()": """
        CREATE OR REPLACE FUNCTION public.finops_schedulable_tenants()
        RETURNS TABLE (tenant_id text)
        LANGUAGE plpgsql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, public, pg_temp
        AS $$
        BEGIN
            PERFORM set_config('app.definer_bypass', 'active', true);
            RETURN QUERY
                SELECT DISTINCT s.tenant_id::text
                  FROM public.customer_refresh_settings s
                 WHERE s.tenant_id IS NOT NULL AND s.tenant_id <> ''
                UNION
                SELECT DISTINCT j.tenant_id::text
                  FROM public.finops_ingestion_jobs j
                 WHERE j.tenant_id IS NOT NULL AND j.tenant_id <> ''
                   AND j.status <> 'DEAD_LETTER';
            PERFORM set_config('app.definer_bypass', '', true);
        EXCEPTION WHEN OTHERS THEN
            PERFORM set_config('app.definer_bypass', '', true);
            RAISE;
        END
        $$;
    """,
}


def _if_runtime(sql: str) -> str:
    return (
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finops_app_runtime') "
        f"THEN {sql} END IF; END $$;"
    )


def upgrade() -> None:
    for table in DEFINER_TABLES:
        op.execute(
            f"""
            DO $$
            BEGIN
                IF to_regclass('public.{table}') IS NOT NULL THEN
                    EXECUTE 'DROP POLICY IF EXISTS {OLD_POLICY} ON {table}';
                    EXECUTE $p$CREATE POLICY {NEW_POLICY} ON {table}
                        USING ({BYPASS_PREDICATE}) WITH CHECK ({BYPASS_PREDICATE})$p$;
                END IF;
            END
            $$;
            """
        )

    for signature, ddl in FUNCTIONS.items():
        op.execute(ddl)
        op.execute(f"REVOKE ALL ON FUNCTION public.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{signature} TO current_user")
        op.execute(
            _if_runtime(
                f"GRANT EXECUTE ON FUNCTION public.{signature} TO finops_app_runtime;"
            )
        )


def downgrade() -> None:
    for signature in FUNCTIONS:
        op.execute(f"DROP FUNCTION IF EXISTS public.{signature}")
    for table in DEFINER_TABLES:
        op.execute(
            f"DO $$ BEGIN IF to_regclass('public.{table}') IS NOT NULL THEN "
            f"EXECUTE 'DROP POLICY IF EXISTS {NEW_POLICY} ON {table}'; END IF; END $$;"
        )
