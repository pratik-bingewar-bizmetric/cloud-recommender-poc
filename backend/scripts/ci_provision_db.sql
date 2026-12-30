\set ON_ERROR_STOP on
-- CI-only database provisioning: disposable restricted identities.
-- Run once as the postgres superuser BEFORE Alembic migrations.
-- Never used in production. Never connects to production databases.

-- 1. Schema-owner role for Alembic migrations.
--    Can create roles (needed by migration 0026/0027 to CREATE ROLE finops_app_runtime)
--    and owns tables (needed to ALTER TABLE ... ENABLE/FORCE ROW LEVEL SECURITY).
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finops_ci_migration') THEN
        CREATE ROLE finops_ci_migration LOGIN PASSWORD 'ci_migration_pass'
            NOSUPERUSER NOBYPASSRLS NOCREATEDB CREATEROLE;
    END IF;
END $$;

-- Grant full access to the test database schema.
GRANT ALL ON DATABASE cloud_recommender_test TO finops_ci_migration;
GRANT ALL ON SCHEMA public TO finops_ci_migration;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT ALL ON TABLES TO finops_ci_migration;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT ALL ON SEQUENCES TO finops_ci_migration;

-- 2. Restricted application login role for pytest runtime.
--    Mirrors the production API login (not the runtime SET ROLE target).
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finops_ci_app') THEN
        CREATE ROLE finops_ci_app LOGIN PASSWORD 'ci_app_pass'
            NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
    END IF;
END $$;

GRANT USAGE ON SCHEMA public TO finops_ci_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO finops_ci_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO finops_ci_app;
ALTER DEFAULT PRIVILEGES FOR ROLE finops_ci_migration IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO finops_ci_app;
ALTER DEFAULT PRIVILEGES FOR ROLE finops_ci_migration IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO finops_ci_app;
