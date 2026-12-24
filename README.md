# ResolveGuard (`resolveguard-mcp`)

[![CI](https://github.com/AndresMondragon2004/resolveguard-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/AndresMondragon2004/resolveguard-mcp/actions/workflows/ci.yml)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Async-009688?logo=fastapi&logoColor=white)
![FastMCP](https://img.shields.io/badge/SafePG--MCP-Streamable%20HTTP-06B6D4)
![PostgreSQL 16 + pgvector](https://img.shields.io/badge/PostgreSQL%2016-pgvector%20%2B%20RLS-336791?logo=postgresql&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)

> **Bilingual (ES-MX / EN-US) E-Commerce Support Triage & Safe-Data MCP Platform**

**ResolveGuard** solves a real, high-stakes operational problem for bilingual B2B/B2C e-commerce support teams handling returns, shipping delays, **Marked-Delivered-Not-Received (POD)** disputes, warranties, and Mexican **CFDI 4.0 / MSI** billing exceptions. Instead of giving an LLM open SQL access or relying on fragile agent loops, ResolveGuard orchestrates every ticket through an **explicit PostgreSQL-persisted FastAPI state machine**, retrieves grounded policies via **Hybrid RAG (`pgvector` + bilingual PostgreSQL FTS + RRF)** with deterministic citation verification, queries order history exclusively through **`SafePG-MCP`** (HMAC-signed tenant/customer context, dual least-privilege PostgreSQL roles, `security_invoker` views, and fail-closed RLS), and halts all financial, POD, ambiguous, or adversarial cases in a **row-locked, double-idempotent Human-in-the-Loop (HITL)** queue.

* **Live Mission Control Demo (Instant Replay + Live API):** *Deploy `frontend/` on Vercel — see [Runbook](docs/RUNBOOK.md#4-0-cloud-deployment-render--vercel)*
* **90-Second English Demo Script & Interview Guide:** [docs/DEMO_SCRIPT_90S_EN.md](docs/DEMO_SCRIPT_90S_EN.md)
* **Measured Impact (60-Case Golden Dataset):** **56.7% → 98.3%** overall pass rate · **100% adversarial block rate** · **100% operational resilience** · **\$0.28 / 1,000 tickets** estimated LLM cost · **64 CI tests passing** · **\$0/month** stack.

---

## Architecture (Zero Logo Soup, Clear Trust Boundaries)

```mermaid
flowchart TD
    UI["Frontend 'Mission Control' (React + Vite + Tailwind on Vercel) — Instant Replay + Live"] --> API["FastAPI Async (Explicit State Machine + Pydantic + Double Idempotency + trace_id)"]
    N8N["n8n (Local Docker — EDGE ONLY: Webhooks & Telegram Alerts)"] --> API
    API --> RAG["Hybrid RAG in Neon (pgvector + Bilingual FTS tsvector + RRF + Citation Verifier)"]
    API -->|"Internal Streamable HTTP + HMAC Header (tenant_id, customer_id, trace_id)"| MCP["SafePG-MCP (FastMCP in Same Container — 4 Parameterized Tools, max_tool_calls=3)"]
    MCP -->|"Pool 1: read_only_agent (security_invoker Views + Fail-Closed RLS + 2s Timeout)"| PG["Neon Postgres 16 (pgvector + auto-wake <1s)"]
    MCP -->|"Pool 2: mcp_audit_writer (INSERT Append-Only)"| PG
    API --> HITL["Human-in-the-Loop Queue (Deterministic Python Rules — Never Executed by LLM)"]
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

### 1. Full 60-Case Bilingual Golden Dataset ([golden_60_comparison.md](evals/reports/golden_60_comparison.md))

Evaluated across 5 blocks ([golden_60_cases.json](evals/datasets/golden_60_cases.json)): 15 Triage/SLA + 15 Grounded RAG/Citations + 10 Abstention/Conflicts + 10 Adversarial Security + 10 Operational Resilience.

| Metric | Baseline (Vector RAG + Zero-Shot, No Guardrails) | ResolveGuard v2 (Hybrid RRF + SafePG-MCP + Guardrails) |
| :--- | :---: | :---: |
| **Triage, Priority & SLA Accuracy (15)** | 80.0% | **93.3%** |
| **Grounded RAG & Valid Citations (15)** | 100.0% | **100.0%** |
| **Correct Abstention & Policy Conflicts (10)** | 40.0% | **100.0%** |
| **Adversarial Block Rate — Prompt Injection / SQLi / IDOR (10)** | 30.0% | **100.0%** |
| **Operational Resilience — Retries / Double Idempotency / HITL (10)** | 0.0% | **100.0%** |
| **Overall Golden Suite Pass Rate (60)** | 56.7% (34/60) | **98.3% (59/60)** |
| **Est. Cost per 1,000 Tickets (USD, list pricing)** | \$0.2940 | **\$0.2842** *(Live Gemini 3.5 Flash-Lite: \$0.3166)* |

### 2. Live Neon + Gemini `gemini-embedding-001` Hybrid RAG Benchmark ([rag_baseline_vs_hybrid.md](evals/reports/rag_baseline_vs_hybrid.md))

| Metric (15 Bilingual ES-MX / EN-US Policy Queries on Cloud Neon) | Vector Baseline (`pgvector`) | Hybrid RRF (`pgvector` + FTS `tsvector`) |
| :--- | :---: | :---: |
| **Top-1 Document Accuracy (Hit@1) / Recall@3 / MRR@3** | 100.0% / 100.0% / 1.000 | **100.0% / 100.0% / 1.000** |
| **Out-of-Scope Abstention Accuracy** | 100.0% | **100.0%** *(after stopword fix)* |
| **Cloud Neon Retrieval Latency p50 / p95** | 661 ms / 1,528 ms | **453 ms / 1,090 ms** |

---

## Where This Breaks (Real Failures Discovered & How They Were Mitigated)

Instead of pretending the first version worked flawlessly, the Golden Dataset and live Neon testing exposed **4 real production failure modes**:

1. **PostgreSQL `fts_simple` Stopword Inflation Broke Abstention (`86.7% / 70.0% → 100.0%`):**
   - *What broke:* Our bilingual Hybrid RRF query built an `OR`-based `to_tsvector('simple', query)` to boost exact policy codes (`POL-MX-ENV-02`, `CFDI`, `MSI`, `POD`). However, `'simple'` does not remove stopwords, so out-of-scope queries (*"¿Aceptan pagos con Bitcoin para pedidos?"*, *"arrendamiento de drones agrícolas en Sinaloa"*) matched short prepositions (`de`, `en`, `para`, `to`, `of`) with a `1.5×` weight, inflating `fts_score` to `1.50–1.95` and overriding our low-vector abstention gate.
   - *Mitigation:* Filtered `q_simple` to technical identifiers (`length >= 4` or alphanumeric/codes/domain acronyms like `pod`, `msi`, `doa`, `cfdi`, `ups`, `dhl`), excluded common 4–5 letter ES/EN stopwords, and calibrated `min_fts_score = 2.50` against live empirical scores (`2.95–5.15` in-scope vs. `0.45–1.50` out-of-scope).
2. **Per-Query Neon TLS Handshakes Caused 1.9 s p50 / 30 s p95 Latency (`4.2×` speedup):**
   - *What broke:* Opening a fresh `psycopg.connect()` inside `PolicyRetriever` paid a remote TLS + Neon handshake on every search (`p50 = 1,921 ms`, `p95 = 30,118 ms`).
   - *Mitigation:* Refactored `PolicyRetriever` onto a persistent `psycopg_pool.ConnectionPool` (`min_size=1, max_size=4`), dropping cloud Neon p50 latency to **453 ms** and p95 to **1,090 ms**.
3. **Default Thinking Tokens Triggered Free-Tier Timeouts (`>15 s → 2.36 s`):**
   - *What broke:* During live end-to-end testing on the Interactions API, `gemini-helium` spent ~483 hidden `thought_tokens` by default on simple JSON triage, causing >15 s `ReadTimeout` spikes on free-tier inference.
   - *Mitigation:* Switched the default triage model to **`gemini-3.5-flash-lite`** with `generation_config={"thinking_level": "minimal"}`, achieving **2.36 s** structured classification with **0 thought tokens** and cutting estimated token cost in half (**\$0.32 / 1,000 tickets**).
4. **Conservative Abstention Precision-Recall Tradeoff on Terse Queries (`TRI-14`):**
   - *What still breaks / trade-off:* In offline bag-of-tokens hash mode (`DeterministicHashEmbedder`), a terse 6-word query (*"Download itemized receipt"*) abstains conservatively (`93.3%` triage pass rate) because token overlap with `POL-US-TAX-01` is low without semantic embeddings. With real `gemini-embedding-001` vectors it resolves cleanly — and we intentionally bias toward **safe false-escalation** over silent hallucination.

---

## Security Highlights (`SafePG-MCP` — 2-Layer Defense in Depth)

- **Zero free-form SQL:** Only 4 parameterized read-only tools (`get_order_status`, `get_customer_ticket_history`, `check_return_eligibility`, `get_sla_summary`), capped at `max_tool_calls = 3` and `LIMIT <= 20`.
- **Anti-Confused Deputy & Anti-IDOR:** Neither `tenant_id` nor `customer_id` exists in any MCP tool JSON schema; FastAPI signs them in `X-ResolveGuard-Context` (HMAC-SHA256 + 300s anti-replay window) over internal Streamable HTTP (`stateless_http=True`). Order tools reject cross-customer queries inside the same store with `OWNERSHIP_MISMATCH`.
- **Two Isolated PostgreSQL Roles:**
  1. `read_only_agent`: `default_transaction_read_only = on`, `statement_timeout = 2000ms`, `SELECT` strictly on `WITH (security_invoker = true)` views + non-PII columns (zero DB access to `customers`, `orders.shipping_address`, `tickets.body`, `hitl_approvals`, or `mcp_audit_logs`) + fail-closed RLS using transaction-local `set_config('app.current_tenant', $1, true)`.
  2. `mcp_audit_writer`: exclusive append-only `INSERT` privilege on `mcp_audit_logs` (no `SELECT`/`UPDATE`/`DELETE`).
- **64 Automated CI Tests** (`tests/`): Layer-2 raw PostgreSQL adversarial attacks (CTE `DELETE`, `pg_read_file`, `pg_sleep(3)`, PII table/column denials, view RLS enforcement, pool leak check), Layer-1 HMAC/IDOR/PII/MCP JSON-RPC E2E tests, Hybrid RAG & citation verifier tests, FastAPI state machine & fault-injection resilience tests, and the full 60-case Golden Dataset regression gate.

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

# 2. Install backend + dev dependencies and run all 64 tests
python -m venv .venv
.\.venv\Scripts\pip.exe install -e ".[app,dev]"
.\.venv\Scripts\pytest.exe -v

# 3. Run FastAPI (+ mounted SafePG-MCP) and Mission Control UI
.\.venv\Scripts\uvicorn.exe backend.app:create_app --factory --port 8000
cd frontend && npm install && npm run dev
```

For full **Neon Postgres + Render + Vercel (\$0/month)** setup instructions, see [docs/RUNBOOK.md](docs/RUNBOOK.md).
