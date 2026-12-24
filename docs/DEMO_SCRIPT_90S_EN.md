# ResolveGuard — 90-Second English Demo Script & Interview Prep Pack

---

## 1. 90-Second Demo Video Script (Loom / YouTube — English)

**Setup before hitting Record:**
- Open Mission Control (`http://localhost:5173` or your live Vercel URL) in **Instant Replay Mode** at 100% zoom, clean dark browser window, bookmarks bar hidden.
- Start on Scenario #1 (**`HITL · POD` — "Paquete marcado entregado pero no llegó"**).

| Timestamp | Screen Action | Spoken Script (Clear, Natural Pace) |
| :--- | :--- | :--- |
| **0:00 – 0:15** | Show full Mission Control UI on Scenario 1 (`POD-MX`). | *"Hi, I'm Andrés. I built **ResolveGuard** — a bilingual Spanish/English e-commerce support triage platform engineered so AI can investigate orders and policies safely without ever hallucinating rules, leaking customer data, or issuing unauthorized refunds."* |
| **0:15 – 0:35** | Hover over the **State Machine timeline**, then scroll to **SafePG-MCP** & **Hybrid RAG Citations**. | *"Instead of an unpredictable agent loop, FastAPI runs an explicit, PostgreSQL-persisted state machine. Here, a buyer in Mexico says Estafeta marked order `ORD-MX-1001` delivered, but it never arrived. ResolveGuard retrieves the exact Proof-of-Delivery policy via Hybrid RAG (`pgvector` plus PostgreSQL full-text RRF), verifies both `POL-MX-ENV-02` chunk citations deterministically, and checks the order through **SafePG-MCP** — a read-only MCP server with HMAC-signed tenant context, PostgreSQL Row-Level Security, zero PII access, and an append-only audit log."* |
| **0:35 – 0:50** | Click **Approve & Execute** on the HITL panel; watch `APPROVED → EXECUTING_ACTION → COMPLETED` appear. | *"Notice the ticket automatically pauses at `NEEDS_HUMAN_APPROVAL`. Neither the LLM nor MCP has write permissions — only FastAPI executes the approved action after a human clicks Approve, protected by row-locked double idempotency so double-clicks or Telegram retries can never issue a refund twice."* |
| **0:50 – 1:10** | Click **Scenario 2 (`BLOCKED · INJECTION`)**, then **Scenario 3 (`BLOCKED · IDOR`)**. | *"Security is enforced structurally. When a ticket tries a prompt injection to force a \$5,000 refund — even if the LLM were jailbroken — deterministic Python guardrails override it and route to `security_flag`. And when customer Ana tries to inspect Carlos's order in the same store, SafePG-MCP blocks it with `OWNERSHIP_MISMATCH` and logs the attempt without leaking a single field."* |
| **1:10 – 1:30** | Expand the **Golden Dataset (60 Cases)** bar at the bottom. | *"Finally, I benchmarked ResolveGuard against a vector-only baseline across a 60-case bilingual Golden Dataset: overall pass rate jumped from **56.7% to 98.3%**, with **100% adversarial blocking**, **100% operational resilience**, **64 automated CI tests**, and an estimated cost of **\$0.28 per 1,000 tickets**. Thanks for watching — links to the live demo, ADRs, and Threat Model are in the README."* |

---

## 2. Ready-to-Use CV / Resume Bullets

### English (Recommended for Wizeline, Globant, IBM, Remote US/LatAm Startups)

**ResolveGuard (`resolveguard-mcp`) — Bilingual AI Support Triage & Safe-Data MCP Platform** *(Python, FastAPI, FastMCP, PostgreSQL/Neon, pgvector, React, TypeScript, Docker, n8n, GitHub Actions)*
- Architected an auditable ES-MX/EN-US e-commerce support triage platform using an **explicit PostgreSQL-persisted FastAPI state machine**, **Human-in-the-Loop (HITL)** approval queues, and **double idempotency** (`Idempotency-Key` + `SELECT ... FOR UPDATE`), keeping `n8n` strictly at the webhook/Telegram edge.
- Engineered **`SafePG-MCP`** (FastMCP over stateless Streamable HTTP) with 4 parameterized read-only tools, **HMAC-SHA256 server-side `(tenant_id, customer_id, trace_id)` injection**, intra-tenant IDOR ownership checks, and **2 isolated PostgreSQL roles** (`read_only_agent` on `security_invoker = true` views + fail-closed RLS + 2s timeout; `mcp_audit_writer` append-only `INSERT`).
- Built a **Hybrid RAG** pipeline (`pgvector` + bilingual `tsvector` with RRF) + deterministic citation verifier; reduced remote Neon retrieval p50 latency **4.2× (1,921 ms → 453 ms)** via `ConnectionPool` and improved out-of-scope abstention from **70% → 100%** by eliminating `fts_simple` stopword inflation.
- Validated against a **60-case bilingual Golden Dataset** comparing Baseline vs. v2 (**56.7% → 98.3% overall**, **100% adversarial block rate**, **100% resilience**, **\$0.28/1k tickets** est. cost) backed by **64 CI tests** on PostgreSQL 16 + React/Vite Mission Control UI with 0 ms Instant Replay.

### Español (Para vacantes LatAm / MX)
- Diseñé **ResolveGuard**, plataforma bilingüe (ES-MX/EN) de triaje de soporte e-commerce con **máquina de estados explícita en FastAPI**, aprobación **Human-in-the-Loop**, **doble idempotencia** y workflows de **`n8n`** únicamente en el borde (webhooks + alertas Telegram).
- Construí **`SafePG-MCP`** con 4 herramientas parametrizadas, contexto firmado con **HMAC-SHA256** (sin exponer `tenant_id` ni `customer_id` al LLM), **2 roles aislados en PostgreSQL/Neon** (`read_only_agent` con vistas `security_invoker`, RLS *fail-closed* y timeout 2 s; `mcp_audit_writer` *append-only*) y verificación anti-IDOR intra-tenant.
- Implementé **RAG Híbrido** (`pgvector` + FTS `tsvector` bilingüe con RRF) y verificador determinístico de citas, logrando **98.3% (59/60)** vs. **56.7%** en Baseline sobre un Golden Dataset de 60 casos (**100% bloqueo adversarial**, **\$0.28 USD / 1,000 tickets**, **64 pruebas en CI**) + dashboard **Mission Control** en React/Vite/Tailwind.

---

## 3. Top 6 Tough Interview Questions (and Sharp 30-Second Answers)

1. **"Why didn't you use LangGraph for the agent workflow?"**
   *Answer:* Support triage has deterministic compliance gates — classify, retrieve policy, inspect order, validate citations, pause for human sign-off on financial risk. An explicit FastAPI state machine persisted in Postgres is easier to audit, debug, pause/resume with `FOR UPDATE` locks, and test in Pytest without framework bloat.
2. **"If the state machine is deterministic, why build an MCP server instead of calling Python DB functions?"**
   *Answer:* Two reasons: inside `QUERYING_ORDER_MCP`, the LLM dynamically selects which of the 4 read-only tools it needs (capped at 3 calls), AND wrapping our dual-pool Postgres + HMAC + RLS + PII-redaction boundary as a standard Streamable HTTP MCP server means any other MCP client (internal tools, Claude Desktop, IDE agents) can reuse the exact same security guarantees.
3. **"Wait — if an attacker injects a prompt asking for `tenant_us`, doesn't RLS fail if the LLM passes `tenant_id`?"**
   *Answer:* Exactly — that's why neither `tenant_id` nor `customer_id` exists in any MCP tool schema (verified automatically in CI). FastAPI signs them in an HMAC-SHA256 HTTP header, `SafePG-MCP` verifies the signature + 300s replay window, and runs `set_config('app.current_tenant', $1, true)` (`LOCAL`) inside each transaction.
4. **"How does `read_only_agent` enforce RLS through views and still log to `mcp_audit_logs`?"**
   *Answer:* Two key Postgres details: (1) all safe views use `WITH (security_invoker = true)` so Postgres doesn't bypass RLS as the view owner, plus column-level `SELECT` grants that block PII columns (`customers`, `shipping_address`, `tickets.body`); (2) `SafePG-MCP` uses a second isolated connection pool (`mcp_audit_writer`) with exclusive `INSERT` permission on `mcp_audit_logs` (append-only, no read/update/delete).
5. **"Isn't PostgreSQL `ts_rank_cd` not technically BM25?"**
   *Answer:* Correct — native Postgres FTS doesn't compute corpus-wide IDF saturation like Okapi BM25, which is why I explicitly document it as **PostgreSQL FTS (`tsvector` + `ts_rank_cd` across `spanish`/`english`/`simple`) + `pgvector` fused via RRF**. It keeps retrieval 100% inside Neon with zero extra container RAM.
6. **"Tell me about a real failure you discovered with your evals."**
   *Answer:* Two concrete ones: first, our `fts_simple` OR-query was matching short Spanish/English prepositions (`de`, `en`, `para`, `to`), inflating lexical scores on out-of-scope Bitcoin/drone queries and dropping abstention accuracy to 70% — filtering `q_simple` to technical codes/acronyms brought abstention to 100%. Second, per-query Neon TLS connections gave ~1.9s p50 latency — switching to `ConnectionPool` cut it 4.2× to 453 ms.
