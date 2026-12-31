\set ON_ERROR_STOP on
-- CI-only: run AFTER Alembic migrations as postgres superuser.
-- Grants the finops_ci_app login role membership in finops_app_runtime
-- so SET SESSION ROLE succeeds during tests.

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finops_app_runtime')
       AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finops_ci_app') THEN
        GRANT finops_app_runtime TO finops_ci_app;
    END IF;
END $$;
