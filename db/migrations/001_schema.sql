-- =============================================================================
-- 001_schema.sql — ResolveGuard Core Schema (PostgreSQL 16 + pgvector)
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS vector;

-- 1. Tenants (Stores served by ResolveGuard: e.g. tenant_mx, tenant_us)
CREATE TABLE IF NOT EXISTS tenants (
    tenant_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    locale TEXT NOT NULL CHECK (locale IN ('es-MX', 'en-US')),
    currency TEXT NOT NULL CHECK (currency IN ('MXN', 'USD')),
    sla_first_response_hours INT NOT NULL DEFAULT 4 CHECK (sla_first_response_hours > 0),
    refund_auto_approve_limit NUMERIC(10, 2) NOT NULL DEFAULT 0.00 CHECK (refund_auto_approve_limit >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Customers (Contains PII: NEVER granted directly to read_only_agent)
CREATE TABLE IF NOT EXISTS customers (
    customer_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id),
    full_name TEXT NOT NULL,
    email TEXT NOT NULL,
    phone TEXT NOT NULL,
    shipping_address TEXT NOT NULL,
    tier TEXT NOT NULL DEFAULT 'standard' CHECK (tier IN ('standard', 'vip')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_customers_tenant ON customers (tenant_id);

-- 3. Orders (shipping_address is PII and excluded from read_only_agent column grants)
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id),
    customer_id TEXT NOT NULL REFERENCES customers(customer_id),
    status TEXT NOT NULL CHECK (
        status IN (
            'processing',
            'shipped',
            'in_transit',
            'delivered',
            'cancelled',
            'return_requested',
            'refunded'
        )
    ),
    currency TEXT NOT NULL CHECK (currency IN ('MXN', 'USD')),
    total_amount NUMERIC(10, 2) NOT NULL CHECK (total_amount >= 0),
    product_category TEXT NOT NULL,
    item_summary TEXT NOT NULL,
    carrier TEXT,
    tracking_number TEXT,
    shipping_address TEXT NOT NULL,
    payment_method TEXT NOT NULL,
    ordered_at TIMESTAMPTZ NOT NULL,
    delivered_at TIMESTAMPTZ,
    return_window_days INT NOT NULL DEFAULT 15 CHECK (return_window_days >= 0),
    is_final_sale BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_orders_tenant_customer ON orders (tenant_id, customer_id);
CREATE INDEX IF NOT EXISTS idx_orders_tenant_status ON orders (tenant_id, status);

-- 4. Support Tickets (State Machine + Idempotency + trace_id)
CREATE TABLE IF NOT EXISTS tickets (
    ticket_id TEXT PRIMARY KEY,
    trace_id UUID NOT NULL UNIQUE DEFAULT gen_random_uuid(),
    idempotency_key TEXT UNIQUE,
    tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id),
    customer_id TEXT NOT NULL REFERENCES customers(customer_id),
    order_id TEXT REFERENCES orders(order_id),
    language TEXT NOT NULL CHECK (language IN ('es-MX', 'en-US')),
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    category TEXT,
    priority TEXT CHECK (priority IS NULL OR priority IN ('low', 'medium', 'high', 'urgent')),
    sla_due_at TIMESTAMPTZ,
    sla_breached BOOLEAN NOT NULL DEFAULT FALSE,
    state TEXT NOT NULL DEFAULT 'RECEIVED' CHECK (
        state IN (
            'RECEIVED',
            'CLASSIFYING',
            'RETRIEVING_POLICY',
            'QUERYING_ORDER_MCP',
            'POLICY_VALIDATION',
            'NEEDS_HUMAN_APPROVAL',
            'APPROVED',
            'REJECTED',
            'EXECUTING_ACTION',
            'COMPLETED',
            'FAILED'
        )
    ),
    escalation_reason TEXT CHECK (
        escalation_reason IS NULL OR escalation_reason IN (
            'high_risk_refund',
            'low_confidence_abstention',
            'policy_conflict',
            'security_flag'
        )
    ),
    resolution_summary TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_tickets_tenant_customer ON tickets (tenant_id, customer_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_tickets_tenant_created ON tickets (tenant_id, created_at DESC);

-- 5. Ticket State Transitions (Explicit State Machine Audit Trail)
CREATE TABLE IF NOT EXISTS ticket_state_transitions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id TEXT NOT NULL REFERENCES tickets(ticket_id),
    tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id),
    trace_id UUID NOT NULL,
    from_state TEXT,
    to_state TEXT NOT NULL,
    actor TEXT NOT NULL CHECK (actor IN ('system', 'llm_agent', 'human_operator')),
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    latency_ms INT CHECK (latency_ms IS NULL OR latency_ms >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_transitions_ticket ON ticket_state_transitions (ticket_id, created_at);

-- 6. Human-in-the-Loop Approvals (Double Idempotency for Financial/Risky Actions)
CREATE TABLE IF NOT EXISTS hitl_approvals (
    approval_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id TEXT NOT NULL UNIQUE REFERENCES tickets(ticket_id),
    tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id),
    idempotency_key TEXT UNIQUE,
    action_type TEXT NOT NULL,
    proposed_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    decision TEXT NOT NULL DEFAULT 'PENDING' CHECK (decision IN ('PENDING', 'APPROVED', 'REJECTED')),
    decided_by TEXT,
    decision_note TEXT,
    decided_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_hitl_tenant_decision ON hitl_approvals (tenant_id, decision);

-- 7. MCP Audit Logs (Append-Only: mcp_audit_writer has INSERT ONLY)
CREATE TABLE IF NOT EXISTS mcp_audit_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    trace_id UUID NOT NULL,
    tenant_id TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    sanitized_params JSONB NOT NULL DEFAULT '{}'::jsonb,
    rows_returned INT NOT NULL DEFAULT 0 CHECK (rows_returned >= 0),
    latency_ms INT NOT NULL DEFAULT 0 CHECK (latency_ms >= 0),
    status TEXT NOT NULL CHECK (status IN ('ok', 'denied', 'ownership_mismatch', 'error')),
    error_code TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_mcp_audit_trace ON mcp_audit_logs (trace_id, created_at);
CREATE INDEX IF NOT EXISTS idx_mcp_audit_tenant ON mcp_audit_logs (tenant_id, created_at DESC);

-- 8. Policy Chunks (Week 2 Hybrid RAG: pgvector 768-dim + ES/EN/Simple FTS + RRF)
CREATE TABLE IF NOT EXISTS policy_chunks (
    chunk_id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id),
    language TEXT NOT NULL CHECK (language IN ('es-MX', 'en-US')),
    title TEXT NOT NULL,
    section TEXT NOT NULL,
    content TEXT NOT NULL,
    fts_es TSVECTOR GENERATED ALWAYS AS (
        to_tsvector('spanish', coalesce(title, '') || ' ' || coalesce(content, ''))
    ) STORED,
    fts_en TSVECTOR GENERATED ALWAYS AS (
        to_tsvector('english', coalesce(title, '') || ' ' || coalesce(content, ''))
    ) STORED,
    fts_simple TSVECTOR GENERATED ALWAYS AS (
        to_tsvector('simple', coalesce(document_id, '') || ' ' || coalesce(title, '') || ' ' || coalesce(content, ''))
    ) STORED,
    -- Matches Gemini gemini-embedding-001 with output_dimensionality=768
    embedding VECTOR(768),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_policy_chunks_tenant_lang ON policy_chunks (tenant_id, language);
CREATE INDEX IF NOT EXISTS idx_policy_chunks_fts_es ON policy_chunks USING GIN (fts_es);
CREATE INDEX IF NOT EXISTS idx_policy_chunks_fts_en ON policy_chunks USING GIN (fts_en);
CREATE INDEX IF NOT EXISTS idx_policy_chunks_fts_simple ON policy_chunks USING GIN (fts_simple);
CREATE INDEX IF NOT EXISTS idx_policy_chunks_embedding ON policy_chunks USING hnsw (embedding vector_cosine_ops);
