# n8n Edge Workflows (ADR-02)

Per **ADR-02**, `n8n` lives strictly at the integration edge (webhooks + Telegram alerts). All state transitions, security rules, double idempotency, operator auth, and PostgreSQL access remain owned exclusively by FastAPI and `SafePG-MCP`.

## Exported Workflows

1. **`01_inbound_ticket_webhook.json`**
   - Receives external support webhooks (`POST /webhook/resolveguard-inbound`).
   - Normalizes payload and builds a deterministic `Idempotency-Key`.
   - Forwards to FastAPI `POST /api/v1/tickets`.
   - If FastAPI returns `state == "NEEDS_HUMAN_APPROVAL"`, HTML-escapes dynamic fields (`&`, `<`, `>`) to prevent Telegram `400` parse errors on underscores/brackets and sends an interactive **Telegram** HTML alert with inline **Approve / Reject** buttons.
2. **`02_telegram_hitl_callback.json`**
   - Listens for operator clicks on Telegram inline Approve/Reject buttons.
   - Strictly validates `callback_query.data` matches `/^(approve|reject):TKT-(MX|US)-[A-Z0-9]{4,16}$/` (dismisses malformed payloads via `answerCallbackQuery`).
   - Sends `Idempotency-Key: tg-cb-<callback_query_id>` AND **`X-Operator-Api-Key: {{ $env.RESOLVEGUARD_OPERATOR_API_KEY }}`** to FastAPI `POST /api/v1/hitl/{ticket_id}/decision`.
   - Calls Telegram **`answerCallbackQuery`** to clear the loading spinner immediately and posts an HTML confirmation message.

## Running n8n Locally in Docker

```powershell
# Start n8n alongside Postgres
docker compose --profile n8n up -d

# Start FastAPI locally on port 8000
.\.venv\Scripts\uvicorn.exe backend.app:create_app --factory --host 0.0.0.0 --port 8000
```

Configure `TELEGRAM_OPERATOR_CHAT_ID`, `RESOLVEGUARD_OPERATOR_API_KEY` (matching your `.env`), and your Telegram Bot credential in n8n, import both `.json` files, and activate.
