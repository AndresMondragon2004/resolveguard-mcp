# ResolveGuard Operations Runbook

Practical guide for running locally, provisioning Neon Postgres, running benchmarks, deploying at **\$0/month**, and troubleshooting.

---

## 1. Local Development (Docker Postgres + FastAPI + Mission Control)

### Start PostgreSQL 16 (`pgvector`)
```powershell
docker compose up -d postgres
docker compose ps   # wait until status shows (healthy)
```

### Install & Verify Backend + SafePG-MCP
```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install -e ".[app,dev]"
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\pytest.exe -v
```

### Start FastAPI (+ Mounted SafePG-MCP) Locally
```powershell
.\.venv\Scripts\uvicorn.exe backend.app:create_app --factory --host 0.0.0.0 --port 8000
```
- OpenAPI docs: `http://localhost:8000/docs`
- Health check: `http://localhost:8000/health`

### Start Mission Control Frontend Locally
```powershell
cd frontend
npm install
npm run dev
```
- Open `http://localhost:5173` (Instant Replay Mode works immediately; Live API proxies `/api/*` → `http://localhost:8000`).

---

## 2. Production Neon Postgres Setup (\$0 Free Tier)

1. Create a **PostgreSQL 16** project in [Neon](https://neon.tech) (*"Just Postgres for now"*).
2. Generate `.env` with strong random passwords for `read_only_agent`, `mcp_audit_writer`, and `MCP_INTERNAL_HMAC_SECRET`:
   ```powershell
   .\.venv\Scripts\python.exe db\configure_env.py
   ```
3. Add your free Gemini API key from [Google AI Studio](https://aistudio.google.com) to `GEMINI_API_KEY` inside `.env`.
4. Apply idempotent SQL migrations (tables, `security_invoker` views, restricted SQL roles, fail-closed RLS, seed data):
   ```powershell
   .\.venv\Scripts\python.exe db\apply_migrations.py
   ```
5. Ingest the 18 bilingual policies (23 chunks) with `gemini-embedding-001` (768d L2-normalized):
   ```powershell
   .\.venv\Scripts\python.exe -m backend.rag.ingest
   ```
6. Verify all security invariants directly against Neon:
   ```powershell
   .\.venv\Scripts\pytest.exe -v
   ```

> **Security note on Neon roles:** Always create `read_only_agent` and `mcp_audit_writer` via `db/apply_migrations.py` (`003_roles_and_rls.sql`), **not** via the Neon Web Console — roles created in Neon's UI automatically inherit `neon_superuser`, whereas SQL-created roles enforce strict least privilege.

---

## 3. Running Reproducible Evaluations

```powershell
# Week 2 RAG Baseline vs. Hybrid RRF (15 cases — live Gemini embeddings + Neon)
.\.venv\Scripts\python.exe -m evals.run_rag_eval

# Week 4 Full 60-Case Golden Dataset (offline deterministic CI mode)
.\.venv\Scripts\python.exe -m evals.run_full_eval --mode offline

# Week 4 Full 60-Case Golden Dataset (live Gemini 3.5 Flash-Lite + Neon mode)
.\.venv\Scripts\python.exe -m evals.run_full_eval --mode live
```

Reports are written to `evals/reports/rag_baseline_vs_hybrid.md`, `evals/reports/golden_60_comparison.md`, and `evals/reports/golden_60_summary.json`.

---

## 4. \$0 Cloud Deployment (Render + Vercel)

### Backend + SafePG-MCP (Single Container on Render Free)
1. Push repository to GitHub (already includes `Dockerfile` and `render.yaml`).
2. In Render, create a new **Blueprint** or **Web Service (Docker)** pointing to `resolveguard-mcp`.
3. Configure secrets in Render Environment Variables:
   - `DATABASE_ADMIN_URL`, `DATABASE_READ_ONLY_URL`, `DATABASE_AUDIT_WRITER_URL` (from your local `.env`)
   - `MCP_INTERNAL_HMAC_SECRET` (auto-generated via `render.yaml`)
   - `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-3.5-flash-lite`, `GEMINI_EMBEDDING_MODEL=gemini-embedding-001`
4. Verify `GET https://<your-service>.onrender.com/health` returns `{"status":"ok","service":"resolveguard-api"}`.

### Frontend Mission Control (Vercel Free)
1. Import `resolveguard-mcp` in Vercel.
2. Set **Root Directory** to `frontend`.
3. *(Optional)* Set `VITE_API_BASE_URL=https://<your-service>.onrender.com` for Live Mode.
4. Deploy — **Instant Replay Mode** works in 0 ms even if the free-tier Render container is asleep.

---

## 5. Local `n8n` Edge Workflows (Docker)

```powershell
docker compose --profile n8n up -d
```
Open `http://localhost:5678`, import `n8n/01_inbound_ticket_webhook.json` and `n8n/02_telegram_hitl_callback.json`, attach your Telegram Bot credential + `TELEGRAM_OPERATOR_CHAT_ID`, and activate.

---

## 6. Troubleshooting

- **`401 Unauthorized` on `/internal/mcp`:** Expected when called without a valid, non-expired `X-ResolveGuard-Context` HMAC header. Ensure FastAPI and `SafePG-MCP` share the exact same `MCP_INTERNAL_HMAC_SECRET`.
- **Role password mismatch when switching between Neon and local Docker:** Local Docker uses `dev_read_only_pass` / `dev_audit_writer_pass`, whereas `.env` configured for Neon uses random passwords. Set all 5 `DATABASE_*` / `DB_*_PASSWORD` env vars consistently when targeting Docker.
- **`429 Too Many Requests` in Live Mode:** Expected after 5 requests/hour per IP or 50 global requests/day; switch to **Instant Replay Mode**.
- **Slow first Live request on Render Free:** Render free containers sleep after 15 minutes of inactivity (~30–50s cold start), while Neon auto-wakes in <1s. Instant Replay Mode prevents recruiters from ever hitting a cold start.
