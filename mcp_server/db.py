"""Dual-pool PostgreSQL layer for SafePG-MCP (hardened for Neon serverless auto-suspend).

Pool 1 (`read_only_agent`):
  - Enforces `default_transaction_read_only = on`, `statement_timeout = 2000ms`,
    column-level PII blocks, `security_invoker = true` views, and RLS.
  - Every query executes inside an explicit transaction after setting
    `SELECT set_config('app.current_tenant', %s, true)` (transaction-local,
    safe with PgBouncer / Neon transaction pooling).

Pool 2 (`mcp_audit_writer`):
  - Strictly append-only (`INSERT` on `mcp_audit_logs` ONLY).
  - Completely isolated from business tables and read queries.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from psycopg_pool import ConnectionPool

from db.pool import create_resilient_pool, run_with_db_retry
from mcp_server.config import SafePGSettings


class SafePGDatabase:
    """Manages isolated read-only and append-only audit connection pools."""

    def __init__(self, settings: SafePGSettings) -> None:
        self._settings = settings
        self._read_only_pool: ConnectionPool | None = None
        self._audit_writer_pool: ConnectionPool | None = None

    def open(self) -> None:
        """Initialize both isolated PostgreSQL connection pools with stale-socket checks."""
        if self._read_only_pool is None:
            self._read_only_pool = create_resilient_pool(
                self._settings.database_read_only_url,
                min_size=1,
                max_size=5,
                use_dict_row=True,
            )
        if self._audit_writer_pool is None:
            self._audit_writer_pool = create_resilient_pool(
                self._settings.database_audit_writer_url,
                min_size=1,
                max_size=3,
                use_dict_row=False,
            )

    def close(self) -> None:
        """Gracefully close both connection pools."""
        if self._read_only_pool is not None:
            self._read_only_pool.close()
            self._read_only_pool = None
        if self._audit_writer_pool is not None:
            self._audit_writer_pool.close()
            self._audit_writer_pool = None

    def _ensure_open(self) -> None:
        if self._read_only_pool is None or self._audit_writer_pool is None:
            self.open()

    def execute_tenant_read(
        self,
        tenant_id: str,
        query: str,
        params: tuple[Any, ...] = (),
    ) -> list[dict[str, Any]]:
        """Run a parameterized read query under `read_only_agent` with LOCAL tenant RLS."""
        self._ensure_open()
        assert self._read_only_pool is not None
        pool = self._read_only_pool

        def _op() -> list[dict[str, Any]]:
            with pool.connection() as conn:
                with conn.transaction(), conn.cursor() as cur:
                    # Transaction-local (`true`) prevents tenant leaks across pooled connections
                    cur.execute("SELECT set_config('app.current_tenant', %s, true)", (tenant_id,))
                    cur.execute(query, params)
                    rows = cur.fetchall()
                    return [dict(row) for row in rows]

        return run_with_db_retry(_op)

    def write_audit_log(
        self,
        *,
        trace_id: UUID,
        tenant_id: str,
        tool_name: str,
        sanitized_params: dict[str, Any],
        rows_returned: int,
        latency_ms: int,
        status: str,
        error_code: str | None = None,
    ) -> None:
        """Append one audit record using the dedicated `mcp_audit_writer` pool."""
        self._ensure_open()
        assert self._audit_writer_pool is not None
        pool = self._audit_writer_pool

        def _op() -> None:
            with pool.connection() as conn:
                with conn.transaction(), conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO mcp_audit_logs (
                            trace_id,
                            tenant_id,
                            tool_name,
                            sanitized_params,
                            rows_returned,
                            latency_ms,
                            status,
                            error_code
                        )
                        VALUES (%s, %s, %s, %s::jsonb, %s, %s, %s, %s)
                        """,
                        (
                            str(trace_id),
                            tenant_id,
                            tool_name,
                            json.dumps(sanitized_params),
                            max(0, rows_returned),
                            max(0, latency_ms),
                            status,
                            error_code,
                        ),
                    )

        run_with_db_retry(_op)
