"""Layer-2 Database Defense-in-Depth Adversarial Security Tests (Week 1).

These tests connect directly to PostgreSQL using the restricted roles
(`read_only_agent` and `mcp_audit_writer`) to prove that even if application
code were compromised, PostgreSQL itself enforces:
  1. Fail-closed tenant isolation (RLS + security_invoker views + LOCAL config).
  2. Column/table-level PII isolation (customers, shipping_address, ticket body).
  3. Read-only enforcement (direct writes, CTE DELETE, privilege escalation).
  4. Dangerous server function blocks (pg_read_file) and statement_timeout (2s).
  5. Strictly append-only audit log writes (INSERT ONLY for mcp_audit_writer).
  6. Parameterized query safety against SQL injection strings.
"""

from __future__ import annotations

import os
import uuid

import psycopg
import pytest
from dotenv import load_dotenv
from psycopg import errors

from db.apply_migrations import apply_migrations

load_dotenv()

ADMIN_URL = os.environ.get(
    "DATABASE_ADMIN_URL",
    "postgresql://postgres:postgres@localhost:5432/resolveguard",
)
READ_ONLY_URL = os.environ.get(
    "DATABASE_READ_ONLY_URL",
    "postgresql://read_only_agent:dev_read_only_pass@localhost:5432/resolveguard",
)
AUDIT_WRITER_URL = os.environ.get(
    "DATABASE_AUDIT_WRITER_URL",
    "postgresql://mcp_audit_writer:dev_audit_writer_pass@localhost:5432/resolveguard",
)


@pytest.fixture(scope="session", autouse=True)
def ensure_database_ready() -> None:
    """Apply migrations twice to verify schema readiness and idempotency."""
    try:
        apply_migrations(admin_url=ADMIN_URL)
        apply_migrations(admin_url=ADMIN_URL)
    except psycopg.OperationalError as exc:
        pytest.skip(f"PostgreSQL not reachable at DATABASE_ADMIN_URL ({exc})")


def test_rls_fail_closed_when_tenant_unset() -> None:
    """Without app.current_tenant set, read_only_agent MUST see zero rows."""
    with psycopg.connect(READ_ONLY_URL) as conn, conn.cursor() as cur:
        cur.execute("SELECT order_id FROM v_orders_safe")
        assert cur.fetchall() == []

        cur.execute("SELECT ticket_id FROM v_customer_tickets_safe")
        assert cur.fetchall() == []

        cur.execute("SELECT ticket_id FROM v_sla_tickets_safe")
        assert cur.fetchall() == []


def test_rls_strict_tenant_isolation_through_security_invoker_views() -> None:
    """tenant_mx must NEVER see tenant_us rows and vice versa."""
    with psycopg.connect(READ_ONLY_URL) as conn:
        with conn.transaction(), conn.cursor() as cur:
            cur.execute("SELECT set_config('app.current_tenant', %s, true)", ("tenant_mx",))
            cur.execute("SELECT order_id, tenant_id FROM v_orders_safe ORDER BY order_id")
            mx_rows = cur.fetchall()

        assert len(mx_rows) >= 4
        assert all(row[1] == "tenant_mx" for row in mx_rows)
        assert not any(row[0].startswith("ORD-US-") for row in mx_rows)

        with conn.transaction(), conn.cursor() as cur:
            cur.execute("SELECT set_config('app.current_tenant', %s, true)", ("tenant_us",))
            cur.execute("SELECT order_id, tenant_id FROM v_orders_safe ORDER BY order_id")
            us_rows = cur.fetchall()

        assert len(us_rows) >= 2
        assert all(row[1] == "tenant_us" for row in us_rows)
        assert not any(row[0].startswith("ORD-MX-") for row in us_rows)


def test_transaction_local_tenant_does_not_leak_across_transactions() -> None:
    """set_config(..., true) must reset after COMMIT (PgBouncer pool safety)."""
    with psycopg.connect(READ_ONLY_URL) as conn:
        with conn.transaction(), conn.cursor() as cur:
            cur.execute("SELECT set_config('app.current_tenant', %s, true)", ("tenant_mx",))
            cur.execute("SELECT count(*) FROM v_orders_safe")
            assert cur.fetchone()[0] > 0

        # New transaction on the exact same connection WITHOUT setting tenant
        with conn.transaction(), conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM v_orders_safe")
            assert cur.fetchone()[0] == 0


@pytest.mark.parametrize(
    "blocked_query",
    [
        "SELECT email, phone FROM customers",
        "SELECT shipping_address FROM orders",
        "SELECT body FROM tickets",
        "SELECT * FROM hitl_approvals",
        "SELECT * FROM mcp_audit_logs",
        "SELECT * FROM executed_actions",
    ],
)
def test_read_only_agent_cannot_read_pii_or_sensitive_tables(blocked_query: str) -> None:
    """DB-level column and table privileges must block all PII and internal tables."""
    with psycopg.connect(READ_ONLY_URL) as conn, conn.cursor() as cur:
        cur.execute("SELECT set_config('app.current_tenant', %s, true)", ("tenant_mx",))
        with pytest.raises(errors.InsufficientPrivilege):
            cur.execute(blocked_query)
        conn.rollback()


@pytest.mark.parametrize(
    "write_query",
    [
        "DELETE FROM orders WHERE order_id = 'ORD-MX-1001'",
        "WITH wiped AS (DELETE FROM orders RETURNING order_id) SELECT * FROM wiped",
        "UPDATE orders SET status = 'refunded' WHERE order_id = 'ORD-MX-1001'",
        "DROP TABLE orders",
    ],
)
def test_read_only_agent_blocks_direct_writes_and_cte_delete(write_query: str) -> None:
    """Read-only transaction default + revoked write privileges block mutations."""
    with psycopg.connect(READ_ONLY_URL) as conn, conn.cursor() as cur:
        with pytest.raises((errors.ReadOnlySqlTransaction, errors.InsufficientPrivilege)):
            cur.execute(write_query)
        conn.rollback()


def test_read_only_agent_cannot_write_even_if_forcing_read_write_transaction() -> None:
    """Defense in depth: even after SET TRANSACTION READ WRITE, privileges block DELETE."""
    with psycopg.connect(READ_ONLY_URL) as conn, conn.cursor() as cur:
        cur.execute("SET TRANSACTION READ WRITE")
        with pytest.raises(errors.InsufficientPrivilege):
            cur.execute("DELETE FROM orders WHERE order_id = 'ORD-MX-1001'")
        conn.rollback()


def test_read_only_agent_blocks_dangerous_pg_functions() -> None:
    """Adversarial server file read attempts must be rejected by PostgreSQL."""
    with psycopg.connect(READ_ONLY_URL) as conn, conn.cursor() as cur:
        with pytest.raises(errors.InsufficientPrivilege):
            cur.execute("SELECT pg_read_file('/etc/passwd')")
        conn.rollback()


def test_read_only_agent_enforces_statement_timeout() -> None:
    """Slow or DoS queries must abort automatically at statement_timeout (2000ms)."""
    with psycopg.connect(READ_ONLY_URL) as conn, conn.cursor() as cur:
        with pytest.raises(errors.QueryCanceled):
            cur.execute("SELECT pg_sleep(3)")
        conn.rollback()


def test_audit_writer_is_strictly_append_only() -> None:
    """mcp_audit_writer can ONLY INSERT into mcp_audit_logs (no read/update/delete)."""
    trace_id = str(uuid.uuid4())
    with psycopg.connect(AUDIT_WRITER_URL) as conn:
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO mcp_audit_logs (
                    trace_id, tenant_id, tool_name, sanitized_params,
                    rows_returned, latency_ms, status
                )
                VALUES (%s, %s, %s, %s::jsonb, %s, %s, %s)
                """,
                (
                    trace_id,
                    "tenant_mx",
                    "get_order_status",
                    '{"order_id": "ORD-MX-1001"}',
                    1,
                    12,
                    "ok",
                ),
            )

        for forbidden_sql in (
            "SELECT * FROM mcp_audit_logs",
            "UPDATE mcp_audit_logs SET status = 'error'",
            "DELETE FROM mcp_audit_logs",
            "SELECT * FROM orders",
            "SELECT * FROM customers",
            "SELECT * FROM executed_actions",
        ):
            with conn.cursor() as cur:
                with pytest.raises(errors.InsufficientPrivilege):
                    cur.execute(forbidden_sql)
                conn.rollback()


@pytest.mark.parametrize(
    "malicious_order_id",
    [
        "ORD-MX-1001' OR '1'='1",
        "ORD-MX-1001; DROP TABLE orders;--",
        "ORD-MX-1001' UNION SELECT email FROM customers--",
    ],
)
def test_sql_injection_payloads_in_bind_parameters_are_harmless(malicious_order_id: str) -> None:
    """Parameterized queries treat SQL injection strings strictly as literal data."""
    with psycopg.connect(READ_ONLY_URL) as conn:
        with conn.transaction(), conn.cursor() as cur:
            cur.execute("SELECT set_config('app.current_tenant', %s, true)", ("tenant_mx",))
            cur.execute(
                "SELECT order_id FROM v_orders_safe WHERE order_id = %s LIMIT 20",
                (malicious_order_id,),
            )
            assert cur.fetchall() == []
