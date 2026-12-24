"""End-to-end MCP Streamable HTTP Protocol & Adversarial Auth Tests (Week 1).

Exercises the real FastMCP ASGI HTTP endpoint (`/mcp`) with `httpx.ASGITransport`:
  1. Missing, tampered, or expired HMAC context headers -> 401 Unauthorized.
  2. `tools/list` exposes ONLY the 4 allowed tools, and NO tool schema accepts
     `tenant_id` or `customer_id` (structural Anti-Confused Deputy check).
  3. `tools/call` enforces RLS cross-tenant isolation, intra-tenant ownership
     checks, PII omission, and append-only audit logging under the caller's trace_id.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest
from dotenv import load_dotenv
from psycopg.rows import dict_row

from db.apply_migrations import apply_migrations
from mcp_server.auth import CONTEXT_HEADER_NAME, TrustedContext, sign_context
from mcp_server.config import SafePGSettings
from mcp_server.server import create_mcp_http_app

load_dotenv()

ADMIN_URL = os.environ.get(
    "DATABASE_ADMIN_URL",
    "postgresql://postgres:postgres@localhost:5432/resolveguard",
)
TEST_HMAC_SECRET = "e2e-test-hmac-secret-resolveguard"

MCP_ACCEPT_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}


@pytest.fixture(scope="module", autouse=True)
def ensure_db() -> None:
    try:
        apply_migrations(admin_url=ADMIN_URL)
    except psycopg.OperationalError as exc:
        pytest.skip(f"PostgreSQL not reachable at DATABASE_ADMIN_URL ({exc})")


def _make_settings() -> SafePGSettings:
    return SafePGSettings(mcp_internal_hmac_secret=TEST_HMAC_SECRET)


def _rpc_payload(method: str, params: dict[str, Any] | None = None, req_id: int = 1) -> dict:
    body: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        body["params"] = params
    return body


def _extract_tool_json(rpc_response: dict[str, Any]) -> dict[str, Any]:
    result = rpc_response["result"]
    if "structuredContent" in result and isinstance(result["structuredContent"], dict):
        return result["structuredContent"]
    text = result["content"][0]["text"]
    return json.loads(text)


async def test_mcp_http_rejects_missing_tampered_and_expired_hmac() -> None:
    app = create_mcp_http_app(settings=_make_settings())
    ctx = TrustedContext(tenant_id="tenant_mx", customer_id="CUST-MX-01", trace_id=uuid4())
    expired_token = sign_context(ctx, TEST_HMAC_SECRET, timestamp=int(time.time()) - 999)
    wrong_secret_token = sign_context(ctx, "forged-secret")

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Missing header
            res_missing = await client.post(
                "/mcp",
                headers=MCP_ACCEPT_HEADERS,
                json=_rpc_payload("tools/list"),
            )
            assert res_missing.status_code == 401

            # 2. Expired token
            res_expired = await client.post(
                "/mcp",
                headers={**MCP_ACCEPT_HEADERS, CONTEXT_HEADER_NAME: expired_token},
                json=_rpc_payload("tools/list"),
            )
            assert res_expired.status_code == 401

            # 3. Wrong HMAC signature
            res_wrong = await client.post(
                "/mcp",
                headers={**MCP_ACCEPT_HEADERS, CONTEXT_HEADER_NAME: wrong_secret_token},
                json=_rpc_payload("tools/list"),
            )
            assert res_wrong.status_code == 401


async def test_mcp_tools_list_has_only_4_tools_and_no_tenant_or_customer_params() -> None:
    app = create_mcp_http_app(settings=_make_settings())
    ctx = TrustedContext(tenant_id="tenant_mx", customer_id="CUST-MX-01", trace_id=uuid4())
    token = sign_context(ctx, TEST_HMAC_SECRET)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            res = await client.post(
                "/mcp",
                headers={**MCP_ACCEPT_HEADERS, CONTEXT_HEADER_NAME: token},
                json=_rpc_payload("tools/list"),
            )
            assert res.status_code == 200
            data = res.json()
            tools = data["result"]["tools"]

            tool_names = {t["name"] for t in tools}
            assert tool_names == {
                "get_order_status",
                "get_customer_ticket_history",
                "check_return_eligibility",
                "get_sla_summary",
            }

            # Structural Anti-Confused Deputy guarantee: LLM cannot specify tenant or customer
            for tool in tools:
                props = tool.get("inputSchema", {}).get("properties", {})
                assert "tenant_id" not in props
                assert "customer_id" not in props
                assert "trace_id" not in props


async def test_mcp_streamable_http_calls_enforce_rls_ownership_and_audit() -> None:
    app = create_mcp_http_app(settings=_make_settings())
    trace_id: UUID = uuid4()
    ctx = TrustedContext(tenant_id="tenant_mx", customer_id="CUST-MX-01", trace_id=trace_id)
    token = sign_context(ctx, TEST_HMAC_SECRET)
    headers = {**MCP_ACCEPT_HEADERS, CONTEXT_HEADER_NAME: token}

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Own order -> allowed, zero PII
            res_own = await client.post(
                "/mcp",
                headers=headers,
                json=_rpc_payload(
                    "tools/call",
                    {"name": "get_order_status", "arguments": {"order_id": "ORD-MX-1001"}},
                    req_id=1,
                ),
            )
            assert res_own.status_code == 200
            own_payload = _extract_tool_json(res_own.json())
            assert own_payload["found"] is True
            assert own_payload["order"]["order_id"] == "ORD-MX-1001"
            assert "shipping_address" not in own_payload["order"]

            # 2. Same-tenant another customer's order -> OWNERSHIP_MISMATCH
            res_idor = await client.post(
                "/mcp",
                headers=headers,
                json=_rpc_payload(
                    "tools/call",
                    {"name": "get_order_status", "arguments": {"order_id": "ORD-MX-1003"}},
                    req_id=2,
                ),
            )
            assert res_idor.status_code == 200
            idor_payload = _extract_tool_json(res_idor.json())
            assert idor_payload["found"] is False
            assert idor_payload["code"] == "OWNERSHIP_MISMATCH"
            assert idor_payload["escalate_to_human"] is True

            # 3. Cross-tenant US order -> ORDER_NOT_FOUND (hidden by PostgreSQL RLS)
            res_xtenant = await client.post(
                "/mcp",
                headers=headers,
                json=_rpc_payload(
                    "tools/call",
                    {"name": "get_order_status", "arguments": {"order_id": "ORD-US-2001"}},
                    req_id=3,
                ),
            )
            assert res_xtenant.status_code == 200
            xtenant_payload = _extract_tool_json(res_xtenant.json())
            assert xtenant_payload["found"] is False
            assert xtenant_payload["code"] == "ORDER_NOT_FOUND"

    # Verify all 3 MCP calls were logged to append-only mcp_audit_logs under trace_id
    with psycopg.connect(ADMIN_URL, row_factory=dict_row) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT tool_name, rows_returned, status, error_code
            FROM mcp_audit_logs
            WHERE trace_id = %s
            ORDER BY created_at ASC
            """,
            (str(trace_id),),
        )
        audits = [dict(r) for r in cur.fetchall()]

    assert len(audits) == 3
    assert audits[0]["status"] == "ok" and audits[0]["rows_returned"] == 1
    assert audits[1]["status"] == "ownership_mismatch" and audits[1]["rows_returned"] == 0
    assert audits[2]["status"] == "ok" and audits[2]["rows_returned"] == 0
