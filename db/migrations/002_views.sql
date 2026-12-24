-- =============================================================================
-- 002_views.sql — Safe Views for SafePG-MCP (WITH security_invoker = true)
--
-- SECURITY NOTE:
-- By default in PostgreSQL, views run with the view OWNER's permissions and
-- bypass Row-Level Security (RLS). Setting `security_invoker = true` guarantees
-- that queries executed by `read_only_agent` enforce RLS on the underlying
-- tables AND respect column-level grants (blocking PII at the DB engine level).
-- =============================================================================

-- 1. Safe Order View (Excludes shipping_address PII)
CREATE OR REPLACE VIEW v_orders_safe
WITH (security_invoker = true) AS
SELECT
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
FROM orders;

-- 2. Safe Customer Ticket History View
-- Excludes raw ticket `body` to prevent both PII leaks and second-order
-- (stored) prompt injection from historical customer messages.
CREATE OR REPLACE VIEW v_customer_tickets_safe
WITH (security_invoker = true) AS
SELECT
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
FROM tickets;

-- 3. Safe SLA Summary View (Pure aggregate metadata, no customer PII/text)
CREATE OR REPLACE VIEW v_sla_tickets_safe
WITH (security_invoker = true) AS
SELECT
    ticket_id,
    tenant_id,
    category,
    priority,
    state,
    sla_due_at,
    sla_breached,
    created_at,
    updated_at
FROM tickets;
