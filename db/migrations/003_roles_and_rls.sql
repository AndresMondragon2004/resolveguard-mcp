-- =============================================================================
-- 003_roles_and_rls.sql — Two-Role Least-Privilege Security + Fail-Closed RLS
--
-- Roles:
--   1) read_only_agent  : SELECT on safe views (+ non-PII base columns for
--                         security_invoker), default_transaction_read_only = on,
--                         statement_timeout = 2000ms, strict RLS by tenant_id.
--   2) mcp_audit_writer : INSERT ONLY on mcp_audit_logs (append-only audit log).
-- =============================================================================

-- 1. Create or update roles using env-injected settings (safe dev fallbacks)
DO $$
DECLARE
    ro_pass TEXT := COALESCE(NULLIF(current_setting('app.read_only_password', true), ''), 'dev_read_only_pass');
    aw_pass TEXT := COALESCE(NULLIF(current_setting('app.audit_writer_password', true), ''), 'dev_audit_writer_pass');
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'read_only_agent') THEN
        EXECUTE format(
            'CREATE ROLE read_only_agent WITH LOGIN PASSWORD %L NOCREATEDB NOCREATEROLE NOINHERIT',
            ro_pass
        );
    ELSE
        EXECUTE format('ALTER ROLE read_only_agent WITH LOGIN PASSWORD %L', ro_pass);
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mcp_audit_writer') THEN
        EXECUTE format(
            'CREATE ROLE mcp_audit_writer WITH LOGIN PASSWORD %L NOCREATEDB NOCREATEROLE NOINHERIT',
            aw_pass
        );
    ELSE
        EXECUTE format('ALTER ROLE mcp_audit_writer WITH LOGIN PASSWORD %L', aw_pass);
    END IF;

    EXECUTE format(
        'GRANT CONNECT ON DATABASE %I TO read_only_agent, mcp_audit_writer',
        current_database()
    );
END
$$;

-- Enforce read-only transactions and strict query timeout at the DB engine level
ALTER ROLE read_only_agent SET default_transaction_read_only = on;
ALTER ROLE read_only_agent SET statement_timeout = '2000ms';
ALTER ROLE mcp_audit_writer SET statement_timeout = '2000ms';

-- 2. Lock down default privileges and grant minimal least-privilege permissions
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM read_only_agent, mcp_audit_writer;

GRANT USAGE ON SCHEMA public TO read_only_agent, mcp_audit_writer;

-- Pool 1 (read_only_agent): SELECT on safe views + ONLY non-PII underlying columns
-- required by `WITH (security_invoker = true)`.
-- Explicitly NO access to: customers (PII), orders.shipping_address, tickets.body,
-- hitl_approvals, ticket_state_transitions, mcp_audit_logs.
GRANT SELECT ON v_orders_safe TO read_only_agent;
GRANT SELECT ON v_customer_tickets_safe TO read_only_agent;
GRANT SELECT ON v_sla_tickets_safe TO read_only_agent;

GRANT SELECT (
    order_id,
    tenant_id,
    customer_id,
    status,
    currency,
    total_amount,
    product_category,
    item_summary,
    carrier,
    tracking_number,
    payment_method,
    ordered_at,
    delivered_at,
    return_window_days,
    is_final_sale
) ON orders TO read_only_agent;

GRANT SELECT (
    ticket_id,
    trace_id,
    tenant_id,
    customer_id,
    order_id,
    language,
    subject,
    category,
    priority,
    state,
    escalation_reason,
    sla_due_at,
    sla_breached,
    created_at,
    updated_at
) ON tickets TO read_only_agent;

-- Pool 2 (mcp_audit_writer): Append-only INSERT on mcp_audit_logs ONLY
GRANT INSERT ON TABLE mcp_audit_logs TO mcp_audit_writer;

-- 3. Enable Row-Level Security (RLS) on all tenant-scoped tables
ALTER TABLE customers ENABLE ROW LEVEL SECURITY;
ALTER TABLE orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE tickets ENABLE ROW LEVEL SECURITY;
ALTER TABLE ticket_state_transitions ENABLE ROW LEVEL SECURITY;
ALTER TABLE hitl_approvals ENABLE ROW LEVEL SECURITY;
ALTER TABLE policy_chunks ENABLE ROW LEVEL SECURITY;

-- 4. Fail-Closed Tenant Isolation Policies
-- If `app.current_tenant` is unset or empty, NULLIF returns NULL -> 0 rows visible.
DROP POLICY IF EXISTS tenant_isolation_customers ON customers;
CREATE POLICY tenant_isolation_customers ON customers
    FOR SELECT
    TO read_only_agent
    USING (
        NULLIF(current_setting('app.current_tenant', true), '') IS NOT NULL
        AND tenant_id = current_setting('app.current_tenant', true)
    );

DROP POLICY IF EXISTS tenant_isolation_orders ON orders;
CREATE POLICY tenant_isolation_orders ON orders
    FOR SELECT
    TO read_only_agent
    USING (
        NULLIF(current_setting('app.current_tenant', true), '') IS NOT NULL
        AND tenant_id = current_setting('app.current_tenant', true)
    );

DROP POLICY IF EXISTS tenant_isolation_tickets ON tickets;
CREATE POLICY tenant_isolation_tickets ON tickets
    FOR SELECT
    TO read_only_agent
    USING (
        NULLIF(current_setting('app.current_tenant', true), '') IS NOT NULL
        AND tenant_id = current_setting('app.current_tenant', true)
    );

DROP POLICY IF EXISTS tenant_isolation_transitions ON ticket_state_transitions;
CREATE POLICY tenant_isolation_transitions ON ticket_state_transitions
    FOR SELECT
    TO read_only_agent
    USING (
        NULLIF(current_setting('app.current_tenant', true), '') IS NOT NULL
        AND tenant_id = current_setting('app.current_tenant', true)
    );

DROP POLICY IF EXISTS tenant_isolation_hitl ON hitl_approvals;
CREATE POLICY tenant_isolation_hitl ON hitl_approvals
    FOR SELECT
    TO read_only_agent
    USING (
        NULLIF(current_setting('app.current_tenant', true), '') IS NOT NULL
        AND tenant_id = current_setting('app.current_tenant', true)
    );

DROP POLICY IF EXISTS tenant_isolation_policies ON policy_chunks;
CREATE POLICY tenant_isolation_policies ON policy_chunks
    FOR SELECT
    TO read_only_agent
    USING (
        NULLIF(current_setting('app.current_tenant', true), '') IS NOT NULL
        AND tenant_id = current_setting('app.current_tenant', true)
    );
