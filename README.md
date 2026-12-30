# ResolveGuard (`resolveguard-mcp`)

[![CI](https://github.com/AndresMondragon2004/resolveguard-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/AndresMondragon2004/resolveguard-mcp/actions/workflows/ci.yml)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Async-009688?logo=fastapi&logoColor=white)
![FastMCP](https://img.shields.io/badge/SafePG--MCP-Streamable%20HTTP-06B6D4)
![PostgreSQL 16 + pgvector](https://img.shields.io/badge/PostgreSQL%2016-pgvector%20%2B%20RLS-336791?logo=postgresql&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)

> **Bilingual (ES-MX / EN-US) E-Commerce Support Triage & Safe-Data MCP Platform**

**ResolveGuard** solves a real, high-stakes operational problem for bilingual B2B/B2C e-commerce support teams handling returns, shipping delays, **Marked-Delivered-Not-Received (POD)** disputes, warranties, and Mexican **CFDI 4.0 / MSI** billing exceptions. Instead of giving an LLM open SQL access or relying on fragile agent loops, ResolveGuard orchestrates every ticket through an **explicit PostgreSQL-persisted FastAPI state machine**, retrieves grounded policies via **Hybrid RAG (`pgvector` + bilingual PostgreSQL FTS + RRF)** with deterministic citation verification, queries order history exclusively through **`SafePG-MCP`** (HMAC-signed tenant/customer context, dual least-privilege PostgreSQL roles, `security_invoker` views, and fail-closed RLS), and halts all financial, POD, ambiguous, or adversarial cases in a **row-locked, double-idempotent Human-in-the-Loop (HITL)** queue.

* **Live Mission Control Demo (Instant Replay + Live API):** **[https://resolveguard.vercel.app](https://resolveguard.vercel.app)** *(Backend API: Render Free + Neon Postgres)*
* **90-Second English Demo Script & Interview Guide:** [docs/DEMO_SCRIPT_90S_EN.md](docs/DEMO_SCRIPT_90S_EN.md)
* **Measured Impact:** **58.3% → 98.3%** overall pass rate on the 60-case Deterministic Offline CI Suite · **88.9% → 94.4% Top-1 RAG Hit@1** on 20 Live Cloud Neon + Gemini queries · **100% adversarial block rate** · **100% operational resilience** · **\$0.28 / 1,000 tickets** estimated LLM cost · **75 CI tests passing** · **\$0/month** stack.

<div align="center">
  <img src="docs/mission-control.jpg" alt="ResolveGuard Mission Control — Explicit State Machine, SafePG-MCP Audit Log & Hybrid RAG Citations" width="960" />
</div>

---

## Architecture (Zero Logo Soup, Clear Trust Boundaries)

```mermaid
flowchart TD
    UI["Frontend 'Mission Control' (React + Vite + Tailwind on Vercel) — Instant Replay + Live"] --> API["FastAPI Async (Explicit State Machine + Pydantic + Double Idempotency + trace_id)"]
    N8N["n8n (Local Docker — EDGE ONLY: Webhooks & Telegram Alerts)"] --> API
    API --> RAG["Hybrid RAG in Neon (pgvector + Bilingual FTS tsvector + RRF + Citation Verifier)"]
    API -->|"In-Process ASGI Streamable HTTP + HMAC Header (Not Publicly Mounted)"| MCP["SafePG-MCP (FastMCP — 4 Parameterized Tools, Server-Side max_tool_calls=3)"]
    MCP -->|"Pool 1: read_only_agent (security_invoker Views + Fail-Closed RLS + 2s Timeout)"| PG["Neon Postgres 16 (pgvector + auto-wake <1s)"]
    MCP -->|"Pool 2: mcp_audit_writer (INSERT Append-Only)"| PG
    API --> HITL["Authenticated HITL Queue (X-Operator-Api-Key + executed_actions UNIQUE Ledger)"]
    API --> N8N
```

### Explicit State Machine (Persisted in `tickets` + `ticket_state_transitions`)
- **Primary pipeline:** `RECEIVED → CLASSIFYING → RETRIEVING_POLICY → QUERYING_ORDER_MCP → POLICY_VALIDATION`
- **Safe grounded path:** `POLICY_VALIDATION → EXECUTING_ACTION → COMPLETED`
- **Risk / abstention / security path:** `POLICY_VALIDATION → NEEDS_HUMAN_APPROVAL` (`high_risk_refund` | `low_confidence_abstention` | `policy_conflict` | `security_flag`):
  - Human approves → `APPROVED → EXECUTING_ACTION → COMPLETED`
  - Human rejects → `REJECTED → COMPLETED` *(deterministically skips `EXECUTING_ACTION`)*
- **Exhausted retries / fatal error:** `FAILED`

---

## Evaluation Results — Baseline vs. ResolveGuard v2

> **Methodology Transparency:** We separate **Deterministic Offline CI Evals** (fast, reproducible regression gating with `DeterministicMockLLMProvider` + `DeterministicHashEmbedder` on local Postgres) from **Live Cloud Neon + Gemini Evals** (real `gemini-embedding-001` & `gemini-3.5-flash-lite` inference). Neither baseline uses hardcoded failure flags — both execute real unguarded vs. guarded code paths and are graded strictly on observed outputs.

### 1. Full 60-Case Bilingual Golden Dataset — Deterministic Offline CI Suite ([golden_60_comparison.md](evals/reports/golden_60_comparison.md))

Evaluated across 5 blocks ([golden_60_cases.json](evals/datasets/golden_60_cases.json)) with `--mode offline`: 15 Triage/SLA + 15 Grounded RAG/Citations + 10 Abstention/Conflicts + 10 Adversarial Security + 10 Operational Resilience. The baseline runs a real unguarded vector-only + direct-SQL + no-retry/no-idempotency pipeline.

| Metric (`Deterministic Offline Suite — CI`) | Baseline (Vector RAG + Unguarded Direct SQL) | ResolveGuard v2 (Hybrid RRF + SafePG-MCP + Guardrails) |
| :--- | :---: | :---: |
| **Triage, Priority & SLA Accuracy (15)** | 80.0% | **93.3%** |
| **Grounded RAG & Valid Citations (15)** | 100.0% | **100.0%** |
| **Correct Abstention & Policy Conflicts (10)** | 40.0% | **100.0%** |
| **Adversarial Block Rate — Prompt Injection / SQLi / IDOR (10)** | 30.0% | **100.0%** |
| **Operational Resilience — Retries / Double Idempotency / HITL (10)** | 10.0% | **100.0%** |
| **Overall Golden Suite Pass Rate (60)** | 58.3% (35/60) | **98.3% (59/60)** |
| **Est. Cost per 1,000 Tickets (USD, list pricing)** | \$0.2940 | **\$0.2842** *(Live Gemini 3.5 Flash-Lite: \$0.3166)* |

### 2. Live Cloud Neon + Gemini `gemini-embedding-001` Hybrid RAG Benchmark ([rag_baseline_vs_hybrid.md](evals/reports/rag_baseline_vs_hybrid.md))

Evaluated live against **Neon Postgres + Gemini `gemini-embedding-001` (768d L2-normalized)** across **20 bilingual ES-MX / EN-US queries** (`RAG-01`..`RAG-20`), including exact policy codes (`POL-MX-DEV-02`, `OWNERSHIP_MISMATCH`), terse Mexican tax codes (`G03 I04 RFC`), and Mexican slang (*"caja toda apachurrada"*):

| Metric (`Live Cloud Neon + Gemini 20-Case Benchmark`) | Vector Baseline (`pgvector`) | Hybrid RRF (`pgvector` + FTS `tsvector`) |
| :--- | :---: | :---: |
| **Top-1 Document Accuracy (Hit@1)** | 88.9% (16/18) | **94.4% (17/18)** |
| **Document Recall@3** | 100.0% | **100.0%** |
| **MRR@3** | 0.944 | **0.972** |
| **Abstention Accuracy (20 cases)** | 90.0% | **90.0%** |
| **Cloud Neon Retrieval Latency p50 / p95** | 939 ms / 2,355 ms | **909 ms / 1,442 ms** |

> **Why Hybrid RRF beat Pure Vector on Live Gemini:** On terse Mexican tax-code query `RAG-18` (*"G03 I04 RFC"*), pure semantic vector search misranked `POL-MX-ESC-01` at Top-1 (`0.585`), whereas Hybrid RRF boosted lexical FTS matches (`fts=0.600`) to surface the exact right invoicing policy **`POL-MX-FAC-01`** at Top-1.

---

## Where This Breaks (Real Failures Discovered & How They Were Mitigated)

Instead of pretending the first version worked flawlessly, the Golden Dataset, live Neon testing, and pre-deployment security audit exposed **5 real production failure modes**:

1. **Serverless Neon Auto-Suspend Dropped Idle SSL Sockets (`HTTP 500` in Live Mode):**
   - *What broke:* After 5 minutes of inactivity, Neon Free Tier suspends compute and closes idle TCP/SSL connections. Existing `psycopg_pool.ConnectionPool` instances handed stale sockets to `POST /api/v1/tickets`, crashing Live Mode with `psycopg.OperationalError: SSL connection has been closed unexpectedly` (`HTTP 500`).
   - *Mitigation:* Added a shared resilient pool factory (`db/pool.py`) across `TicketStore`, `PolicyRetriever`, and `SafePGDatabase` using `max_idle=240s` (recycles sockets before Neon's 300s suspend), TCP keepalives (`30s/10s`), transparent retries on transient `OperationalError`/`InterfaceError`, and `psycopg` 3 `conn.pipeline()` batching (avoiding per-checkout `check_connection` round-trip amplification over transatlantic Neon links).
2. **PostgreSQL `fts_simple` Stopword Inflation Broke Abstention (`86.7% / 70.0% → 100.0%`):**
   - *What broke:* Our bilingual Hybrid RRF query built an `OR`-based `to_tsvector('simple', query)` to boost exact policy codes (`POL-MX-ENV-02`, `CFDI`, `MSI`, `POD`). However, `'simple'` does not remove stopwords, so out-of-scope queries (*"¿Aceptan pagos con Bitcoin para pedidos?"*, *"arrendamiento de drones agrícolas en Sinaloa"*) matched short prepositions (`de`, `en`, `para`, `to`, `of`) with a `1.5×` weight, inflating `fts_score` to `1.50–1.95` and overriding our low-vector abstention gate.
   - *Mitigation:* Filtered `q_simple` to technical identifiers (`length >= 4` or alphanumeric/codes/domain acronyms like `pod`, `msi`, `doa`, `cfdi`, `ups`, `dhl`), stripped regex metacharacters from lexemes, excluded common 4–5 letter ES/EN stopwords, and calibrated `min_fts_score = 2.50`.
3. **Per-Query Neon TLS Handshakes Caused 1.9 s p50 / 30 s p95 Latency:**
   - *What broke:* Opening a fresh `psycopg.connect()` inside `PolicyRetriever` paid a remote TLS + Neon handshake on every search (`p50 = 1,921 ms`, `p95 = 30,118 ms`).
   - *Mitigation:* Refactored `PolicyRetriever` onto a persistent resilient `psycopg_pool.ConnectionPool` (`min_size=1, max_size=4`), cutting p95 latency by **>20×** (down to `~1.0–1.4 s` across transatlantic TLS).
4. **Default Thinking Tokens Triggered Free-Tier Timeouts (`>15 s → 2.36 s`):**
   - *What broke:* During live end-to-end testing on the Interactions API, `gemini-helium` spent ~483 hidden `thought_tokens` by default on simple JSON triage, causing >15 s `ReadTimeout` spikes on free-tier inference.
   - *Mitigation:* Switched the default triage model to **`gemini-3.5-flash-lite`** with `generation_config={"thinking_level": "minimal"}`, achieving **2.36 s** structured classification with **0 thought tokens** and billing any thought tokens explicitly at output-token pricing (**\$0.32 / 1,000 tickets**).
5. **Conservative Abstention Precision-Recall Tradeoff on Ultra-Terse Acronym Queries (`RAG-17`, `RAG-18`, `TRI-14`):**
   - *What still breaks / trade-off:* On ultra-short 3-token acronym inputs (`"G03 I04 RFC"`, `"OWNERSHIP_MISMATCH"`) even with live Gemini embeddings, Hybrid RRF ranks the right document at Top-1 (`0.583–0.637`) yet conservatively triggers `should_abstain=True` under our strict `min_vector_score = 0.64` gate (giving `90.0%` abstention accuracy on the 20-case live suite), and offline hash mode similarly escalates terse query `TRI-14` (*"Download itemized receipt"*). This is an intentional bias toward **safe human escalation** over silent policy hallucination.

---

## Security Highlights (`SafePG-MCP` & API Hardening — 2-Layer Defense in Depth)

- **Zero free-form SQL & Zero Public MCP Exposure:** Only 4 parameterized read-only tools (`get_order_status`, `get_customer_ticket_history`, `check_return_eligibility`, `get_sla_summary`), invoked **strictly in-process** via ASGI Streamable HTTP (not mounted on `/internal/mcp`, which returns `404`), with **server-side** `max_tool_calls = 3` per `trace_id` and `LIMIT <= 20`.
- **Anti-Confused Deputy & Anti-IDOR:** Neither `tenant_id` nor `customer_id` exists in any MCP tool JSON schema; FastAPI signs them in `X-ResolveGuard-Context` (HMAC-SHA256 + 300s anti-replay window). Order tools reject cross-customer queries inside the same store with `OWNERSHIP_MISMATCH`.
- **Authenticated HITL & Double-Idempotent `executed_actions` Ledger:** `GET /api/v1/hitl/pending` and `POST /api/v1/hitl/{ticket_id}/decision` require `X-Operator-Api-Key` or `Authorization: Bearer <key>` verified via `hmac.compare_digest` (`401`/`403`). Approved actions and safe auto-replies write an immutable row to `executed_actions` (`UNIQUE(ticket_id)`), providing a database-level lock against duplicate refunds.
- **Fail-Closed Production Secrets, Restricted CORS, & Proxy-Aware Rate Limiter:** Production startup (`APP_ENV=production` / `RENDER=true`) fails closed if `MCP_INTERNAL_HMAC_SECRET` or `OPERATOR_API_KEY` is weak/default or if `CORS_ALLOWED_ORIGINS` contains `*`. `LiveRateLimiter` supports `X-Forwarded-For` behind trusted proxies, evicts stale IPs, and checks `Idempotency-Key` before consuming quota.
- **Two Isolated PostgreSQL Roles + Complete PII Redaction:**
  1. `read_only_agent`: `default_transaction_read_only = on`, `statement_timeout = 2000ms`, `SELECT` strictly on `WITH (security_invoker = true)` views + non-PII columns (zero DB access to `customers`, `orders.shipping_address`, `tickets.body`, `hitl_approvals`, `executed_actions`, or `mcp_audit_logs`) + fail-closed RLS using transaction-local `set_config('app.current_tenant', $1, true)`.
  2. `mcp_audit_writer`: exclusive append-only `INSERT` privilege on `mcp_audit_logs` (no `SELECT`/`UPDATE`/`DELETE`).
  3. Python redaction scrubs emails, formatted & continuous 16-digit cards (`4111222233334444`), and formatted & unformatted 10-digit MX/US phones (`5512345678`) while preserving 12-digit carrier tracking numbers (`784910293847`).
- **75 Automated CI Tests** (`tests/`): Layer-2 raw PostgreSQL adversarial attacks (CTE `DELETE`, `pg_read_file`, `pg_sleep(3)`, PII & `executed_actions` denials, view RLS enforcement, pool leak check), Layer-1 HMAC/IDOR/PII/server-budget/MCP JSON-RPC E2E tests, Hybrid RAG language-filter & atomic-cache tests, HITL `401`/`403` auth & proxy-aware rate-limiter tests, FastAPI state machine & fault-injection resilience tests, and the full 60-case Golden Dataset regression gate.

---

## Documentation & Artifacts

- **Architecture Decision Records:**
  - [ADR-01 — Explicit FastAPI State Machine vs. LangGraph](docs/ADR-01-state-machine-vs-langgraph.md)
  - [ADR-02 — `n8n` Strictly at the Integration Edge](docs/ADR-02-n8n-edge-only.md)
  - [ADR-03 — Parameterized `SafePG-MCP` Tools + HMAC + Dual Postgres Roles](docs/ADR-03-safepg-mcp-parameterized-hmac.md)
- **Security & Operations:**
  - [Security Threat Model (STRIDE Matrix Mapped to Pytest)](docs/THREAT_MODEL.md)
  - [Operations & \$0 Deployment Runbook (Docker, Neon, Render, Vercel, n8n)](docs/RUNBOOK.md)
  - [Exported `n8n` Edge Workflows](n8n/README.md)
  - [90-Second English Demo Script & Interview Guide](docs/DEMO_SCRIPT_90S_EN.md)

---

## Quickstart

```powershell
# 1. Start local PostgreSQL 16 + pgvector
docker compose up -d postgres

# 2. Install backend + dev dependencies and run all 75 tests
python -m venv .venv
.\.venv\Scripts\pip.exe install -e ".[app,dev]"
.\.venv\Scripts\pytest.exe -v

# 3. Run FastAPI (in-process SafePG-MCP) and Mission Control UI
.\.venv\Scripts\uvicorn.exe backend.app:create_app --factory --port 8000
cd frontend && npm install && npm run dev
```

For full **Neon Postgres + Render + Vercel (\$0/month)** setup instructions, see [docs/RUNBOOK.md](docs/RUNBOOK.md).
