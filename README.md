# ResolveGuard (`resolveguard-mcp`)

> **Bilingual E-Commerce Support Triage & Safe-Data MCP Platform** (ES-MX / EN-US)

Auditable AI support triage system powered by an **explicit FastAPI state machine**, **multi-tenant PostgreSQL Row-Level Security (RLS)** exposed exclusively via **`SafePG-MCP`**, **Hybrid RAG (`pgvector` + PostgreSQL FTS + RRF)** with deterministic citation checks and abstention, and **Human-in-the-Loop (HITL)** approval for high-risk actions.

---

## Architecture Overview

```mermaid
flowchart TD
    UI["Frontend 'Mission Control' (React + Vite + Tailwind en Vercel) — Replay + Live"] --> API["FastAPI Async (State Machine + Pydantic + Double Idempotency + trace_id)"]
    N8N["n8n (Local Docker — Edge Only: Webhooks, Telegram, Alerts)"] --> API
    API --> RAG["Hybrid RAG in Neon (pgvector + FTS tsvector es/en + RRF + Citation Verifier)"]
    API -->|"Internal Streamable HTTP + HMAC Header (tenant_id, customer_id, trace_id)"| MCP["SafePG-MCP (FastMCP — 4 Parameterized Tools, max_tool_calls=3)"]
    MCP -->|"Pool 1: read_only_agent (security_invoker Views + RLS + set_config LOCAL)"| PG["Neon Postgres (pgvector + auto-wake <1s)"]
    MCP -->|"Pool 2: mcp_audit_writer (INSERT append-only)"| PG
    API --> HITL["Human-in-the-Loop Queue (Deterministic Python Rules — Never LLM)"]
    API --> N8N
```

## Monorepo Layout

```text
resolveguard-mcp/
├── backend/                  # FastAPI async orchestrator, explicit state machine, Hybrid RAG, HITL
├── db/                       # SQL migrations (schema, security_invoker views, roles, RLS, seed) + runner
├── mcp_server/               # SafePG-MCP (FastMCP server, HMAC context auth, PII redaction, audit logs)
├── evals/                    # 60-case bilingual Golden Dataset, baseline vs. v2 comparison
├── n8n/                      # Exported n8n workflows (.json) for webhooks & Telegram alerts
├── frontend/                 # React + Vite + Tailwind ("Mission Control" — Replay + Live modes)
├── docs/                     # Blueprint v2.1, ADRs (01-03), Threat Model, Runbook
├── tests/                    # Unit & 2-layer adversarial security test suites (Pytest)
├── docker-compose.yml        # Local pgvector Postgres (+ n8n profile for Week 4)
└── .github/workflows/ci.yml  # Automated lint + DB adversarial security tests on pgvector:pg16
```

## Quickstart (Week 1 — Local Database & Security Tests)

1. Copy `.env.example` to `.env`.
2. Start local PostgreSQL (`pgvector/pgvector:pg16`) with Docker:
   ```powershell
   docker compose up -d postgres
   ```
   *(Or point `DATABASE_ADMIN_URL` in `.env` to your free Neon Postgres database and run `python db/apply_migrations.py`.)*
3. Install Python dependencies (recommended with `uv` or a virtual environment):
   ```powershell
   pip install -e ".[dev]"
   ```
4. Run the adversarial database security tests:
   ```powershell
   pytest -v
   ```

## Documentation

- [Blueprint Técnico v2.1](docs/blueprint-v2.1.md)
