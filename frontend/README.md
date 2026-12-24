# ResolveGuard — Mission Control Frontend (React + TypeScript + Vite + Tailwind)

Single-screen observability and triage console designed for **\$0 Vercel hosting** with zero cold-start failures:
- **Instant Replay Mode (0 ms):** 6 immutable bilingual ES-MX / EN-US traces (including Estafeta POD, Prompt Injection containment, intra-tenant IDOR blocked by `SafePG-MCP`, Bitcoin out-of-scope abstention, DHL auto-reply, and NorthGear US multi-tenant POD) with interactive Approve/Reject HITL state transitions.
- **Live API Mode:** Sends real tickets to FastAPI (`POST /api/v1/tickets` with `Idempotency-Key` and 1,000-char limit) and executes real HITL decisions (`POST /api/v1/hitl/{ticket_id}/decision`).

## Local Development

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. (Start FastAPI locally on port `8000` if testing Live Mode.)

## Deploy to Vercel (\$0/month)

1. Import `AndresMondragon2004/resolveguard-mcp` in Vercel.
2. Set **Root Directory** to `frontend`.
3. *(Optional)* Add env var `VITE_API_BASE_URL=https://<your-render-service>.onrender.com` for Live Mode.
4. Click **Deploy** — Instant Replay Mode works immediately out of the box.
