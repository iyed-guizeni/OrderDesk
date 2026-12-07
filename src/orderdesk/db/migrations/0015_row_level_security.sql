-- Row-Level Security: the second safety net behind the tenant_id filter in every query (§2.5, §3.8).
--
-- RLS never applies to a superuser, a BYPASSRLS role or a table's owner, so the visitor API does not run its queries
-- as the connecting role: once the cookie has given the tenant, the request's connection switches to the restricted
-- role orderdesk_visitor (SET ROLE) and sets app.tenant_id (db/tenant_scope.py). From then on Postgres itself hides
-- every other sandbox's rows, even from a query that forgot its tenant_id filter.
-- Internal processes (worker, migrations, cleanup, CLI) keep the connecting role.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'orderdesk_visitor') THEN
        CREATE ROLE orderdesk_visitor NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT;
    END IF;
END
$$;
GRANT orderdesk_visitor TO CURRENT_USER;  -- lets the API's login role SET ROLE to it (also on RDS, not a superuser)

-- The tenant of this session; NULL when unset, so an unscoped visitor session sees no rows at all (fails closed).
CREATE OR REPLACE FUNCTION app_tenant_id() RETURNS INT
    LANGUAGE sql STABLE
    AS $$ SELECT NULLIF(current_setting('app.tenant_id', true), '')::INT $$;

DO $$
DECLARE
    table_name TEXT;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'emails', 'attachments', 'jobs', 'email_workflows', 'review_outcomes', 'client_replies', 'audit_events',
        'events', 'demo_products', 'demo_customers', 'demo_orders', 'demo_order_lines', 'demo_quotations',
        'product_synonyms', 'product_synonym_events'
    ] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', table_name);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', table_name);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I USING (tenant_id = app_tenant_id()) '
            'WITH CHECK (tenant_id = app_tenant_id())',
            table_name
        );
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO orderdesk_visitor', table_name);
    END LOOP;
END
$$;

-- Quotation lines have no tenant_id: they belong to a quotation the session can see (that subquery is itself
-- filtered by demo_quotations' policy).
ALTER TABLE demo_quotation_lines ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON demo_quotation_lines;
CREATE POLICY tenant_isolation ON demo_quotation_lines
    USING (EXISTS (SELECT 1 FROM demo_quotations q WHERE q.id = quotation_id))
    WITH CHECK (EXISTS (SELECT 1 FROM demo_quotations q WHERE q.id = quotation_id));
GRANT SELECT, INSERT, UPDATE, DELETE ON demo_quotation_lines TO orderdesk_visitor;

-- A sandbox sees (and can delete) only its own tenants row. Sandboxes are created before the scope is set.
ALTER TABLE tenants ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON tenants;
CREATE POLICY tenant_isolation ON tenants USING (id = app_tenant_id()) WITH CHECK (id = app_tenant_id());
GRANT SELECT, UPDATE, DELETE ON tenants TO orderdesk_visitor;

-- Global counters (no tenant data): the API counts emails per sandbox after the scope is set.
GRANT SELECT, INSERT, UPDATE ON usage_counters TO orderdesk_visitor;

-- Identity columns (new emails, jobs, quotations, audit rows...).
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO orderdesk_visitor;

-- Not granted on purpose: schema_migrations and the LangGraph checkpoint tables (the API reaches checkpoints only
-- through the checkpointer's own connection, with thread ids built from the cookie's tenant).
