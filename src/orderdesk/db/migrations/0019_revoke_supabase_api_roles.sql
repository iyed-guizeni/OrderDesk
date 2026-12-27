-- Supabase only: take every right on our tables away from its public API roles.
--
-- Supabase puts the tables of the `public` schema behind its Data API (REST), where the roles `anon` (anyone with the
-- project's public key) and `authenticated` act. Its default privileges grant them rights on every new table, so
-- tables without RLS (checkpoints with workflow states, usage counters, schema_migrations) would be readable there.
-- OrderDesk never uses that API: the app talks to Postgres directly, so these roles need nothing. The Data API is
-- also turned off in the project settings; this migration keeps the data safe even if someone turns it back on.
--
-- Elsewhere (local Docker, CI, RDS) the roles do not exist and nothing happens.

DO $$
DECLARE
    api_role TEXT;
BEGIN
    FOREACH api_role IN ARRAY ARRAY['anon', 'authenticated'] LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = api_role) THEN
            EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA public FROM %I', api_role);
            EXECUTE format('REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM %I', api_role);
            EXECUTE format('REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM %I', api_role);
            -- Tables created later by this role (the LangGraph checkpoint tables, future migrations) get no rights.
            EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM %I', api_role);
            EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM %I', api_role);
            EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON FUNCTIONS FROM %I', api_role);
        END IF;
    END LOOP;
END
$$;
