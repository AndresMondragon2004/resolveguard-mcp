-- =============================================================================
-- 005_executed_actions_and_trace_artifacts.sql
--
-- Adds:
--   1. `executed_actions` ledger table with UNIQUE(ticket_id) enforcing at the
--      PostgreSQL schema level that a ticket can NEVER execute a refund/action
--      more than once. Restricted roles (`read_only_agent`, `mcp_audit_writer`)
--      receive ZERO access.
--   2. `tickets.trace_artifacts` JSONB column persisting `retrieved_chunks`,
--      `mcp_tool_calls`, `verified_citations`, `draft_customer_reply`,
--      `token_usage`, and `total_latency_ms` so GET /tickets/{id} and
--      POST /hitl/{id}/decision always return full evidence.
-- =============================================================================

CREATE TABLE IF NOT EXISTS executed_actions (
    action_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id TEXT NOT NULL UNIQUE REFERENCES tickets(ticket_id),
    tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id),
    trace_id UUID NOT NULL,
    action_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'EXECUTED' CHECK (status IN ('EXECUTED')),
    approved_by TEXT,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    executed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_executed_actions_tenant ON executed_actions (tenant_id, executed_at DESC);

ALTER TABLE tickets
    ADD COLUMN IF NOT EXISTS trace_artifacts JSONB NOT NULL DEFAULT '{}'::jsonb;

-- Explicitly revoke any privileges on executed_actions from MCP roles + enable RLS
REVOKE ALL ON TABLE executed_actions FROM PUBLIC;
REVOKE ALL ON TABLE executed_actions FROM read_only_agent, mcp_audit_writer;

ALTER TABLE executed_actions ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS tenant_isolation_executed_actions ON executed_actions;
CREATE POLICY tenant_isolation_executed_actions ON executed_actions
    FOR SELECT
    TO read_only_agent
    USING (
        NULLIF(current_setting('app.current_tenant', true), '') IS NOT NULL
        AND tenant_id = current_setting('app.current_tenant', true)
    );
