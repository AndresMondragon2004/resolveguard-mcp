# ADR-01: Explicit FastAPI State Machine vs. LangGraph

- **Status:** Accepted
- **Date:** 2026-12-23
- **Context:** ResolveGuard (`resolveguard-mcp`) — Bilingual E-Commerce Support Triage Platform

---

## Context

E-commerce support triage (returns, refunds, shipping delays, Marked-Delivered-Not-Received POD disputes, CFDI/tax billing, and warranties) requires:
1. **Deterministic ordering of compliance gates** (classify → retrieve policies → bounded read-only order lookup → validate citations & business rules → human approval if risky → deterministic action execution).
2. **Durable pause/resume** when a ticket stops at `NEEDS_HUMAN_APPROVAL` for minutes or hours until a supervisor clicks Approve or Reject (via Mission Control UI or Telegram/n8n).
3. **Full auditability** (every state transition persisted in PostgreSQL with `trace_id`, actor, latency, and metadata).
4. **Structural containment** so a jailbroken LLM can never skip a guardrail or trigger a refund.

A popular default in portfolio projects is wrapping the workflow inside an agent graph framework such as **LangGraph**.

---

## Decision

Implement an **explicit, PostgreSQL-persisted state machine in pure Python / FastAPI** (`backend/state_machine.py` + `backend/store.py`) with 11 named states:

```text
RECEIVED -> CLASSIFYING -> RETRIEVING_POLICY -> QUERYING_ORDER_MCP -> POLICY_VALIDATION
  -> [Safe grounded path] EXECUTING_ACTION -> COMPLETED
  -> [Risky / abstention / security] NEEDS_HUMAN_APPROVAL
       -> APPROVED -> EXECUTING_ACTION -> COMPLETED
       -> REJECTED -> COMPLETED   (EXECUTING_ACTION skipped)
  -> [Exhausted retries / fatal error] FAILED
```

Every transition updates `tickets.state` and appends a row to `ticket_state_transitions` inside a single PostgreSQL transaction.

---

## Consequences

### Positive
- **Predictable & auditable:** Transitions are explicit Python code paths with deterministic containment checks before any write action executes.
- **Trivial to unit & integration test:** All 11 state paths — including fault injection (malformed JSON, provider timeouts, jailbroken LLM overrides, double-click HITL approvals, and `REJECTED` skipping `EXECUTING_ACTION`) — run in Pytest in under 10 seconds.
- **Zero framework lock-in & minimal footprint:** Keeps the single Docker container lightweight (<250 MB RAM on \$0 free-tier hosting) without LangChain/LangGraph dependency churn.
- **Native PostgreSQL pause/resume:** Pausing at `NEEDS_HUMAN_APPROVAL` and resuming with `SELECT ... FOR UPDATE` row locking needs no extra checkpointer abstraction.

### Trade-offs
- **Not suited for open-ended cyclic research agents:** If ResolveGuard later needs multi-minute autonomous research loops with arbitrary dynamic sub-plans, a graph/agent runtime could be reconsidered for that isolated subsystem. For regulated customer-support operations, determinism is a feature, not a limitation.
