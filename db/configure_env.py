"""Helper to configure `.env` from a single Neon (or local Docker) Postgres URL.

Usage:
    python db/configure_env.py

Prompts for your single Neon `DATABASE_ADMIN_URL` (without printing or sharing
credentials in chat), generates strong random passwords for `read_only_agent`,
`mcp_audit_writer`, and `MCP_INTERNAL_HMAC_SECRET`, and writes `.env` locally.
"""

from __future__ import annotations

import secrets
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"


def build_role_url(admin_url: str, username: str, password: str) -> str:
    """Replace credentials in a PostgreSQL DSN while preserving host, db, and query params."""
    parts = urlsplit(admin_url.strip())
    if parts.scheme not in {"postgres", "postgresql"}:
        raise ValueError("URL must start with postgresql:// or postgres://")
    if not parts.hostname:
        raise ValueError("Invalid PostgreSQL URL: missing hostname")

    host_port = f"{parts.hostname}:{parts.port}" if parts.port else parts.hostname
    safe_user = quote(username, safe="")
    safe_pass = quote(password, safe="")
    netloc = f"{safe_user}:{safe_pass}@{host_port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def write_env_from_admin_url(admin_url: str, env_path: Path = ENV_PATH) -> None:
    """Generate role secrets and write a complete local `.env` file."""
    ro_pass = secrets.token_urlsafe(24)
    aw_pass = secrets.token_urlsafe(24)
    hmac_secret = secrets.token_urlsafe(32)
    operator_key = secrets.token_urlsafe(32)

    ro_url = build_role_url(admin_url, "read_only_agent", ro_pass)
    aw_url = build_role_url(admin_url, "mcp_audit_writer", aw_pass)

    content = "\n".join(
        [
            "# Generated locally by db/configure_env.py — NEVER commit this file to Git",
            "APP_ENV=development",
            f"DATABASE_ADMIN_URL={admin_url.strip()}",
            f"DB_READ_ONLY_PASSWORD={ro_pass}",
            f"DATABASE_READ_ONLY_URL={ro_url}",
            f"DB_AUDIT_WRITER_PASSWORD={aw_pass}",
            f"DATABASE_AUDIT_WRITER_URL={aw_url}",
            f"MCP_INTERNAL_HMAC_SECRET={hmac_secret}",
            f"OPERATOR_API_KEY={operator_key}",
            "CORS_ALLOWED_ORIGINS=http://localhost:5173,http://127.0.0.1:5173",
            "TRUST_PROXY_HEADERS=false",
            "",
            "# LLM & Embeddings",
            "LLM_PROVIDER=gemini",
            "GEMINI_API_KEY=your-gemini-api-key-here",
            "GEMINI_MODEL=gemini-3.5-flash-lite",
            "GEMINI_EMBEDDING_MODEL=gemini-embedding-001",
            "",
            "# Live Demo Guardrails",
            "LIVE_RATE_LIMIT_PER_IP_HOUR=5",
            "LIVE_DAILY_GLOBAL_CAP=50",
            "MAX_TICKET_CHARS=1000",
            "",
        ]
    )
    env_path.write_text(content, encoding="utf-8")


def main() -> None:
    print("=== ResolveGuard .env Configurator ===")
    print(
        "Pega tu Connection String de Neon "
        "(ej. postgresql://neondb_owner:...@...neon.tech/neondb?sslmode=require)"
    )
    admin_url = input("Neon DATABASE_ADMIN_URL: ").strip()
    if not admin_url:
        raise SystemExit("Cancelado: URL vacia.")

    write_env_from_admin_url(admin_url)
    print(f"[OK] Archivo .env guardado en: {ENV_PATH}")
    print("Siguiente paso: ejecuta `python db/apply_migrations.py` y `pytest -v`.")


if __name__ == "__main__":
    main()
