# ADR-02: `n8n` Strictly at the Integration Edge

- **Status:** Accepted
- **Date:** 2026-12-23
- **Context:** ResolveGuard (`resolveguard-mcp`) — Bilingual E-Commerce Support Triage Platform

---

## Context

In AI Automation Engineer workflows, visual orchestrators like `n8n` are widely used to connect external channels (support webhooks, Slack/Telegram alerts, CRM triggers). However, putting core business rules, database queries, LLM prompts, and retry/state logic directly inside visual `n8n` nodes creates severe operational pain:
- **Split source of truth:** Business rules diverge between API endpoints and visual workflows.
- **Poor testability & code review:** Diffing monolithic workflow JSON blobs in Git pull requests is brittle; running automated security/adversarial tests against visual nodes is hard.
- **Duplicate execution bugs:** Webhook retries or double-clicked Telegram buttons can double-issue refunds unless state locking and idempotency live in a transactional backend.

---

## Decision

Keep **`n8n` strictly at the integration edge** (`n8n/01_inbound_ticket_webhook.json`, `n8n/02_telegram_hitl_callback.json`, local Docker Compose profile `n8n`):
- **`n8n` owns ONLY:**
  1. Receiving external webhooks (`POST /webhook/resolveguard-inbound`), deriving a deterministic `Idempotency-Key`, and forwarding to `POST /api/v1/tickets`.
  2. Sending interactive **Telegram** operator alerts with inline Approve / Reject buttons when FastAPI returns `state == "NEEDS_HUMAN_APPROVAL"`.
  3. Receiving Telegram callback button clicks, attaching `Idempotency-Key: tg-cb-<callback_query_id>`, and forwarding to `POST /api/v1/hitl/{ticket_id}/decision`.
- **`FastAPI` owns 100% of:** state persistence, RAG retrieval, citation checks, `SafePG-MCP` calls, structural containment, row-locked double idempotency, and action execution.

---

## Consequences

### Positive
- **Single source of truth:** Every channel (Mission Control UI, n8n webhook, future Zendesk/WhatsApp adapter) hits the exact same FastAPI contract and passes through the exact same guardrails.
- **Zero 24/7 free-tier RAM waste:** Because `n8n` is decoupled from the core app, the live public demo on Vercel + Render never depends on hosting a heavy `n8n` container 24/7 on a \$0 tier.
- **End-to-end idempotency:** Both `n8n` edge workflows propagate deterministic `Idempotency-Key` headers backed by PostgreSQL unique constraints and `SELECT ... FOR UPDATE` locks.

### Trade-offs
- Requires running FastAPI alongside `docker compose --profile n8n up -d` locally when demonstrating live Telegram alerts.
