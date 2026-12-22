"""Phase 05.8-H.2: RLS for the last six tables, narrow SECURITY DEFINER paths, definer owner access.

Classification (the tenant of every row is the prefix of its ``owner_key`` = ``"<tenant>:<user>"``,
which is derived from the validated identity, never from request input):

| table                              | class                          | runtime access                          |
|------------------------------------|--------------------------------|-----------------------------------------|
| app_user_sessions                  | user-scoped, pre-auth lookup   | RLS; cookie lookup only via             |
|                                    |                                | ``finops_app_session_lookup(hash)``     |
| microsoft_oauth_states             | user-scoped, pre-auth consume  | RLS; callback only via                  |
|                                    |                                | ``finops_consume_oauth_state(state)``   |
| notification_events                | user-scoped outbox             | RLS; cross-tenant worker claims via     |
|                                    |                                | ``finops_claim_notification_outbox(n)`` |
|                                    |                                | then works under per-tenant context     |
| notification_device_subscriptions  | user-scoped                    | RLS; cross-tenant endpoint revocation   |
|                                    |                                | via ``finops_revoke_push_endpoint_...`` |
| notification_preferences           | user-scoped                    | RLS only                                |
| access_requests                    | tenant-scoped                  | RLS only (approval is an authenticated, |
|                                    |                                | same-tenant flow)                       |

SECURITY DEFINER review (also fixes 0032): tables use FORCE ROW LEVEL SECURITY, which applies to
the table owner too. In production the schema owner is the unprivileged ``finops_migrator``
(NOBYPASSRLS), so a definer function owned by it would see zero rows (``finops_schedulable_tenants``
returned nothing outside superuser-migrated test databases). ``definer_owner_access`` policies let
only the *table owner* role pass RLS; the runtime role is never a member of the owner, so it gains
nothing. Every definer function has a fixed ``search_path = pg_catalog, public, pg_temp``, fully
qualified references, ``REVOKE ALL FROM PUBLIC`` and ``EXECUTE`` for ``finops_app_runtime`` only,
and returns the minimal columns its caller needs.

Revision ID: 2026_12_17_0033
Revises: 2026_12_17_0032
"""

from __future__ import annotations

from alembic import op

revision = "2026_12_17_0033"
down_revision = "2026_12_17_0032"
branch_labels = None
depends_on = None

_SETTING = "COALESCE(current_setting('app.current_tenant_id', true), '')"
POLICY = "tenant_isolation_policy"
OWNER_POLICY = "definer_owner_access"

# table -> tenant expression
TENANT_EXPR: dict[str, str] = dict.fromkeys(
    (
        "app_user_sessions",
        "microsoft_oauth_states",
        "notification_events",
        "notification_device_subscriptions",
        "notification_preferences",
        "access_requests",
    ),
    "split_part(owner_key, ':', 1)",
)

# Tables read or written by a SECURITY DEFINER function (incl. 0032's scheduler directory).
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
            -- Only the caller's own (tenant-bound) owner key may trigger revocation, and it only
            -- ever disables other owners' subscriptions for the same browser endpoint.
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
}


def _if_runtime(sql: str) -> str:
    return (
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finops_app_runtime') "
        f"THEN {sql} END IF; END $$;"
    )


def _owner_predicate(table: str) -> str:
    # True only while running as the table's owner role, i.e. inside a SECURITY DEFINER function
    # owned by the schema owner. Evaluated once per statement (uncorrelated InitPlan).
    return (
        "current_user = (SELECT r.rolname FROM pg_catalog.pg_class c "
        "JOIN pg_catalog.pg_roles r ON r.oid = c.relowner "
        f"WHERE c.oid = 'public.{table}'::regclass)"
    )


def upgrade() -> None:
    for table, expr in TENANT_EXPR.items():
        predicate = f"{_SETTING} <> '' AND lower({expr}) = lower({_SETTING})"
        op.execute(
            f"""
            DO $$
            BEGIN
                IF to_regclass('public.{table}') IS NOT NULL THEN
                    EXECUTE 'ALTER TABLE {table} ENABLE ROW LEVEL SECURITY';
                    EXECUTE 'ALTER TABLE {table} FORCE ROW LEVEL SECURITY';
                    EXECUTE 'DROP POLICY IF EXISTS {POLICY} ON {table}';
                    EXECUTE $p$CREATE POLICY {POLICY} ON {table}
                        USING ({predicate}) WITH CHECK ({predicate})$p$;
                    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finops_app_runtime') THEN
                        EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {table} TO finops_app_runtime';
                    END IF;
                END IF;
            END
            $$;
            """
        )

    for table in DEFINER_TABLES:
        pred = _owner_predicate(table)
        op.execute(
            f"""
            DO $$
            BEGIN
                IF to_regclass('public.{table}') IS NOT NULL THEN
                    EXECUTE 'DROP POLICY IF EXISTS {OWNER_POLICY} ON {table}';
                    EXECUTE $p$CREATE POLICY {OWNER_POLICY} ON {table}
                        USING ({pred}) WITH CHECK ({pred})$p$;
                END IF;
            END
            $$;
            """
        )

    for signature, ddl in FUNCTIONS.items():
        op.execute(ddl)
        op.execute(f"REVOKE ALL ON FUNCTION public.{signature} FROM PUBLIC")
        op.execute(
            _if_runtime(f"GRANT EXECUTE ON FUNCTION public.{signature} TO finops_app_runtime;")
        )

    # Re-assert the 0032 directory function's grants (reviewed: definer, fixed search_path,
    # identifiers only). Its RLS visibility under a non-superuser owner is fixed by the
    # definer_owner_access policies on customer_refresh_settings and finops_ingestion_jobs above.
    op.execute("REVOKE ALL ON FUNCTION public.finops_schedulable_tenants() FROM PUBLIC")
    op.execute(
        _if_runtime(
            "GRANT EXECUTE ON FUNCTION public.finops_schedulable_tenants() TO finops_app_runtime;"
        )
    )


def downgrade() -> None:
    for signature in FUNCTIONS:
        op.execute(f"DROP FUNCTION IF EXISTS public.{signature}")
    for table in DEFINER_TABLES:
        op.execute(
            f"DO $$ BEGIN IF to_regclass('public.{table}') IS NOT NULL THEN "
            f"EXECUTE 'DROP POLICY IF EXISTS {OWNER_POLICY} ON {table}'; END IF; END $$;"
        )
    for table in TENANT_EXPR:
        op.execute(
            f"""
            DO $$
            BEGIN
                IF to_regclass('public.{table}') IS NOT NULL THEN
                    EXECUTE 'DROP POLICY IF EXISTS {POLICY} ON {table}';
                    EXECUTE 'ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY';
                    EXECUTE 'ALTER TABLE {table} DISABLE ROW LEVEL SECURITY';
                END IF;
            END
            $$;
            """
        )
