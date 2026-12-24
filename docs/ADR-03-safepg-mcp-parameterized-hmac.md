# ADR-03: Parameterized `SafePG-MCP` Tools + HMAC Context + Dual Postgres Roles (No Free-Form SQL / No `sqlglot`)

- **Status:** Accepted
- **Date:** 2026-12-23
- **Context:** ResolveGuard (`resolveguard-mcp`) — Safe-Data Operations Boundary

---

## Context

Allowing an LLM agent to inspect order history in PostgreSQL introduces major security risks:
1. **Arbitrary SQL & CTE mutations:** Regex filters or naive `SELECT`-prefix checks on free-form text-to-SQL fail against writeable CTEs (`WITH wiped AS (DELETE FROM orders RETURNING *) SELECT * FROM wiped`), comments, `UNION SELECT`, and dangerous built-ins (`pg_read_file`).
2. **Confused Deputy via Prompt Injection:** Even with parameterized tools, if `tenant_id` or `customer_id` is exposed as an LLM tool parameter, a prompt injection inside a customer ticket can trick the LLM into passing another store's `tenant_id` or another buyer's `customer_id`.
3. **PostgreSQL View RLS Bypass:** By default, PostgreSQL `VIEW`s execute as the view owner and **bypass Row-Level Security (RLS)** on underlying tables unless created with `WITH (security_invoker = true)`.
4. **Connection Pool Tenant Leaks:** Using session-level `SET app.current_tenant` with PgBouncer / Neon transaction pooling leaks tenant context across concurrent requests.
5. **Audit Log Permission Conflict:** A truly read-only database role (`default_transaction_read_only = on`) cannot write rows to `mcp_audit_logs`.

---

## Decision

1. **Eliminate free-form SQL completely (drop `sqlglot` AST parsing):** Expose strictly **4 parameterized read-only MCP tools** (`mcp_server/tools.py`):
   - `get_order_status(order_id)`
   - `get_customer_ticket_history(limit=5)`
   - `check_return_eligibility(order_id)`
   - `get_sla_summary(days=7)`
   During `QUERYING_ORDER_MCP`, the LLM dynamically chooses *which* of the 4 tools to invoke, with `max_tool_calls = 3` enforced **both** in the FastAPI client and server-side inside `SafePGToolService` per `trace_id`, while the same `SafePG-MCP` server remains reusable by any standard MCP client.
2. **Anti-Confused Deputy, Anti-IDOR & Zero Public MCP Exposure (`mcp_server/auth.py`):**
   - Neither `tenant_id`, `customer_id`, nor `trace_id` appears in ANY MCP tool JSON schema (asserted automatically in `tests/test_mcp_protocol_e2e.py`).
   - FastAPI invokes `SafePG-MCP` **strictly in-process** via `httpx.ASGITransport` over Streamable HTTP (`stateless_http=True`), signing `{tenant_id, customer_id, trace_id, ts}` with HMAC-SHA256 in `X-ResolveGuard-Context`. `SafePG-MCP` is **not** mounted on any public FastAPI route (`/internal/mcp` returns `404`), and direct calls without a valid, non-expired (<=300s) HMAC token return `401 Unauthorized`.
   - Order tools verify `order.customer_id == ctx.customer_id` inside the same tenant; mismatches return `OWNERSHIP_MISMATCH` (zero fields leaked) and escalate to `security_flag`.
3. **Two Isolated PostgreSQL Roles / Pools (`db/migrations/003_roles_and_rls.sql`, `005_executed_actions_and_trace_artifacts.sql`, `mcp_server/db.py`):**
   - **Pool 1 — `read_only_agent`:** `default_transaction_read_only = on`, `statement_timeout = 2000ms`, `SELECT` granted exclusively on `WITH (security_invoker = true)` safe views and non-PII columns (zero access to `customers`, `orders.shipping_address`, `tickets.body`, `hitl_approvals`, `executed_actions`, or `mcp_audit_logs`). Every read runs inside an explicit transaction after `SELECT set_config('app.current_tenant', $1, true)` (`LOCAL` = safe under Neon/PgBouncer pooling) with fail-closed RLS.
   - **Pool 2 — `mcp_audit_writer`:** Strictly append-only `INSERT` privilege on `mcp_audit_logs` ONLY (cannot `SELECT`, `UPDATE`, or `DELETE` audit logs or touch business tables).

---

## Consequences

### Positive
- **Defense in depth verified by 2-layer automated Pytest suites:** Even if application Python code were compromised and sent raw `WITH ... DELETE` or `pg_read_file()` under `read_only_agent`, PostgreSQL itself blocks the attack (`tests/test_db_security_adversarial.py`).
- **Zero PII & Zero Stored Prompt Injection leakage:** `customers` (email/phone/address), `orders.shipping_address`, and historical `tickets.body` are unreachable at the DB privilege layer, reinforced by Python regex redaction on free-text fields (`mcp_server/redaction.py`).
- **Single-container \$0 hosting without public MCP surface:** Invoking `SafePG-MCP` strictly in-process over ASGI Streamable HTTP inside FastAPI avoids multi-container cold starts, removes public `/internal/mcp` exposure, and preserves the full MCP JSON-RPC + HMAC boundary.

### Trade-offs
- Adding a brand-new read query pattern requires adding a reviewed, parameterized tool and test case rather than letting an LLM invent arbitrary ad-hoc SQL — an intentional safety trade-off for customer support operations.
