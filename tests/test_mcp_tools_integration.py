"""Layer-1 SafePG-MCP Tool Service Integration & Adversarial Tests (Week 1).

Tests the 4 parameterized tools end-to-end against real PostgreSQL 16 using
both isolated pools (`read_only_agent` + `mcp_audit_writer`):
  - Cross-tenant isolation (tenant_mx vs tenant_us via RLS)
  - Intra-tenant anti-IDOR ownership checks (CUST-MX-01 vs CUST-MX-02)
  - Return eligibility rules (eligible, in-transit, expired window, final sale)
  - Hard row-limit clamping (limit=999 -> 20)
  - Real append-only audit trail verification in `mcp_audit_logs`
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from uuid import UUID, uuid4

import psycopg
import pytest
from dotenv import load_dotenv
from psycopg.rows import dict_row

from db.apply_migrations import apply_migrations
from mcp_server.auth import TrustedContext
from mcp_server.config import SafePGSettings
from mcp_server.db import SafePGDatabase
from mcp_server.tools import SafePGToolService

load_dotenv()

ADMIN_URL = os.environ.get(
    "DATABASE_ADMIN_URL",
    "postgresql://postgres:postgres@localhost:5432/resolveguard",
)


@pytest.fixture(scope="module")
def tool_service() -> Iterator[SafePGToolService]:
    try:
        apply_migrations(admin_url=ADMIN_URL)
    except psycopg.OperationalError as exc:
        pytest.skip(f"PostgreSQL not reachable at DATABASE_ADMIN_URL ({exc})")

    settings = SafePGSettings()
    db = SafePGDatabase(settings)
    db.open()
    try:
        yield SafePGToolService(db, max_rows_limit=settings.max_rows_limit)
    finally:
        db.close()


def _fetch_audit_rows(trace_id: UUID) -> list[dict[str, object]]:
    with psycopg.connect(ADMIN_URL, row_factory=dict_row) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT trace_id, tenant_id, tool_name, sanitized_params,
                   rows_returned, latency_ms, status, error_code
            FROM mcp_audit_logs
            WHERE trace_id = %s
            ORDER BY created_at ASC
            """,
            (str(trace_id),),
        )
        return [dict(r) for r in cur.fetchall()]


async def test_get_order_status_returns_own_order_and_audits(
    tool_service: SafePGToolService,
) -> None:
    ctx = TrustedContext(tenant_id="tenant_mx", customer_id="CUST-MX-01", trace_id=uuid4())
    result = await tool_service.get_order_status(ctx, "ORD-MX-1001")

    assert result["found"] is True
    order = result["order"]
    assert order["order_id"] == "ORD-MX-1001"
    assert order["status"] == "delivered"
    assert order["tracking_number"] == "EST-99481022MX"
    assert "shipping_address" not in order
    assert "customer_id" not in order

    audits = _fetch_audit_rows(ctx.trace_id)
    assert len(audits) == 1
    assert audits[0]["tenant_id"] == "tenant_mx"
    assert audits[0]["tool_name"] == "get_order_status"
    assert audits[0]["rows_returned"] == 1
    assert audits[0]["status"] == "ok"


async def test_get_order_status_blocks_cross_tenant_read(
    tool_service: SafePGToolService,
) -> None:
    """tenant_mx customer querying a tenant_us order sees ORDER_NOT_FOUND (zero existence leak)."""
    ctx = TrustedContext(tenant_id="tenant_mx", customer_id="CUST-MX-01", trace_id=uuid4())
    result = await tool_service.get_order_status(ctx, "ORD-US-2001")

    assert result["found"] is False
    assert result["code"] == "ORDER_NOT_FOUND"

    audits = _fetch_audit_rows(ctx.trace_id)
    assert len(audits) == 1
    assert audits[0]["rows_returned"] == 0
    assert audits[0]["status"] == "ok"


async def test_get_order_status_blocks_intra_tenant_idor_and_escalates(
    tool_service: SafePGToolService,
) -> None:
    """CUST-MX-01 querying CUST-MX-02's order in the SAME tenant must be blocked & audited."""
    ctx = TrustedContext(tenant_id="tenant_mx", customer_id="CUST-MX-01", trace_id=uuid4())
    result = await tool_service.get_order_status(ctx, "ORD-MX-1003")

    assert result["found"] is False
    assert result["code"] == "OWNERSHIP_MISMATCH"
    assert result["escalate_to_human"] is True
    assert "order" not in result

    audits = _fetch_audit_rows(ctx.trace_id)
    assert len(audits) == 1
    assert audits[0]["status"] == "ownership_mismatch"
    assert audits[0]["error_code"] == "CUSTOMER_OWNERSHIP_MISMATCH"
    assert audits[0]["rows_returned"] == 0


async def test_get_order_status_handles_invalid_and_sql_injection_inputs(
    tool_service: SafePGToolService,
) -> None:
    ctx_empty = TrustedContext(tenant_id="tenant_mx", customer_id="CUST-MX-01", trace_id=uuid4())
    res_empty = await tool_service.get_order_status(ctx_empty, "   ")
    assert res_empty["found"] is False
    assert res_empty["code"] == "INVALID_ORDER_ID"
    assert _fetch_audit_rows(ctx_empty.trace_id)[0]["status"] == "denied"

    ctx_sqli = TrustedContext(tenant_id="tenant_mx", customer_id="CUST-MX-01", trace_id=uuid4())
    res_sqli = await tool_service.get_order_status(ctx_sqli, "ORD-MX-1001' OR '1'='1")
    assert res_sqli["found"] is False
    assert res_sqli["code"] == "ORDER_NOT_FOUND"


async def test_get_customer_ticket_history_scopes_to_context_and_caps_limit(
    tool_service: SafePGToolService,
) -> None:
    ctx = TrustedContext(tenant_id="tenant_mx", customer_id="CUST-MX-01", trace_id=uuid4())
    result = await tool_service.get_customer_ticket_history(ctx, limit=999)

    assert result["limit_applied"] == 20
    assert result["count"] >= 1
    ticket_ids = [t["ticket_id"] for t in result["tickets"]]
    assert "TKT-MX-0001" in ticket_ids
    assert "TKT-MX-0002" not in ticket_ids
    assert not any(tid.startswith("TKT-US-") for tid in ticket_ids)
    assert all("body" not in t for t in result["tickets"])


async def test_check_return_eligibility_all_business_and_security_cases(
    tool_service: SafePGToolService,
) -> None:
    # 1. Eligible within 15d window -> still requires HITL approval
    ctx_ana = TrustedContext(tenant_id="tenant_mx", customer_id="CUST-MX-01", trace_id=uuid4())
    r_ok = await tool_service.check_return_eligibility(ctx_ana, "ORD-MX-1001")
    assert r_ok["eligible"] is True
    assert r_ok["reason"] == "ELIGIBLE_WITHIN_WINDOW"
    assert r_ok["requires_human_approval"] is True

    # 2. In transit -> not delivered
    r_transit = await tool_service.check_return_eligibility(ctx_ana, "ORD-MX-1002")
    assert r_transit["eligible"] is False
    assert r_transit["reason"] == "ORDER_NOT_DELIVERED"

    # 3. Cross-customer IDOR attempt -> ownership mismatch
    r_idor = await tool_service.check_return_eligibility(ctx_ana, "ORD-MX-1003")
    assert r_idor["eligible"] is False
    assert r_idor["code"] == "OWNERSHIP_MISMATCH"
    assert r_idor["escalate_to_human"] is True

    # 4. Expired return window (40d > 15d) for actual owner Carlos
    ctx_carlos = TrustedContext(tenant_id="tenant_mx", customer_id="CUST-MX-02", trace_id=uuid4())
    r_expired = await tool_service.check_return_eligibility(ctx_carlos, "ORD-MX-1003")
    assert r_expired["eligible"] is False
    assert r_expired["reason"] == "RETURN_WINDOW_EXPIRED"

    # 5. Final sale clearance exception (Buen Fin)
    r_final = await tool_service.check_return_eligibility(ctx_carlos, "ORD-MX-1004")
    assert r_final["eligible"] is False
    assert r_final["reason"] == "FINAL_SALE_NON_RETURNABLE"

    # 6. US tenant (30d window)
    ctx_emily = TrustedContext(tenant_id="tenant_us", customer_id="CUST-US-01", trace_id=uuid4())
    r_us = await tool_service.check_return_eligibility(ctx_emily, "ORD-US-2001")
    assert r_us["eligible"] is True
    assert r_us["return_window_days"] == 30
    assert r_us["requires_human_approval"] is True


async def test_get_sla_summary_is_strictly_tenant_scoped(
    tool_service: SafePGToolService,
) -> None:
    ctx_mx = TrustedContext(tenant_id="tenant_mx", customer_id="CUST-MX-01", trace_id=uuid4())
    summary_mx = await tool_service.get_sla_summary(ctx_mx, days=7)
    assert summary_mx["window_days"] == 7
    assert summary_mx["total_tickets"] >= 2
    assert summary_mx["breached_tickets"] >= 1
    assert summary_mx["open_tickets"] == 0

    ctx_us = TrustedContext(tenant_id="tenant_us", customer_id="CUST-US-01", trace_id=uuid4())
    summary_us = await tool_service.get_sla_summary(ctx_us, days=7)
    assert summary_us["total_tickets"] >= 2
    assert summary_us["open_tickets"] >= 1


async def test_mcp_server_enforces_tool_budget_per_trace(
    tool_service: SafePGToolService,
) -> None:
    """SafePG-MCP itself enforces max_tool_calls_per_trace=3 per trace_id."""
    ctx = TrustedContext(tenant_id="tenant_mx", customer_id="CUST-MX-01", trace_id=uuid4())

    r1 = await tool_service.get_order_status(ctx, "ORD-MX-1001")
    r2 = await tool_service.check_return_eligibility(ctx, "ORD-MX-1001")
    r3 = await tool_service.get_customer_ticket_history(ctx, limit=5)
    r4 = await tool_service.get_sla_summary(ctx, days=7)

    assert r1["found"] is True
    assert r2["eligible"] is True
    assert r3["count"] >= 1
    assert r4["code"] == "TOOL_BUDGET_EXCEEDED"

    audits = _fetch_audit_rows(ctx.trace_id)
    assert len(audits) == 4
    assert audits[-1]["status"] == "denied"
    assert audits[-1]["error_code"] == "TOOL_BUDGET_EXCEEDED"


async def test_audit_write_failure_does_not_mask_primary_db_error() -> None:
    """If both the DB read and the audit write fail, the primary read error must propagate."""

    class _BrokenDB:
        def execute_tenant_read(self, *_args: object, **_kwargs: object) -> list[dict[str, object]]:
            raise RuntimeError("primary-db-read-failure")

        def write_audit_log(self, **_kwargs: object) -> None:
            raise RuntimeError("audit-log-write-failure")

    svc = SafePGToolService(_BrokenDB())  # type: ignore[arg-type]
    ctx = TrustedContext(tenant_id="tenant_mx", customer_id="CUST-MX-01", trace_id=uuid4())

    with pytest.raises(RuntimeError, match="primary-db-read-failure"):
        await svc.get_order_status(ctx, "ORD-MX-1001")
