# n8n Edge Workflows (ADR-02)

Per **ADR-02**, `n8n` lives strictly at the integration edge (webhooks + Telegram alerts). All state transitions, security rules, double idempotency, and PostgreSQL access remain owned exclusively by FastAPI and `SafePG-MCP`.

## Exported Workflows

1. **`01_inbound_ticket_webhook.json`**
   - Receives external support webhooks (`POST /webhook/resolveguard-inbound`).
   - Normalizes payload and builds a deterministic `Idempotency-Key`.
   - Forwards to FastAPI `POST /api/v1/tickets`.
   - If FastAPI returns `state == "NEEDS_HUMAN_APPROVAL"`, sends an interactive **Telegram** alert with inline **Approve / Reject** buttons carrying `ticket_id` and `trace_id`.
2. **`02_telegram_hitl_callback.json`**
   - Listens for operator clicks on Telegram inline Approve/Reject buttons.
   - Generates a deterministic `Idempotency-Key` (`tg-cb-<callback_query_id>`) so Telegram retries never double-execute refunds.
   - Calls FastAPI `POST /api/v1/hitl/{ticket_id}/decision` and replies with confirmation.

## Running n8n Locally in Docker

```powershell
# Start n8n alongside Postgres
docker compose --profile n8n up -d

# Start FastAPI locally on port 8000
.\.venv\Scripts\uvicorn.exe backend.app:create_app --factory --host 0.0.0.0 --port 8000
```

Then open `http://localhost:5678`, import both `.json` files from `n8n/`, configure your Telegram Bot credential + `TELEGRAM_OPERATOR_CHAT_ID` env var, and activate!
