"""SafePG-MCP Streamable HTTP server with HMAC signed-context ASGI middleware.

Security design:
  - Exposes strictly 4 read-only parameterized tools on `/mcp`.
  - None of the 4 tool schemas accept `tenant_id` or `customer_id`.
  - Every HTTP request MUST carry a valid, non-expired HMAC-SHA256
    `X-ResolveGuard-Context` header signed by FastAPI (returns 401 otherwise).
  - Runs with `stateless_http=True` so no MCP session state can leak across tenants.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastmcp import FastMCP
from starlette.middleware import Middleware
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from mcp_server.auth import (
    CONTEXT_HEADER_NAME,
    ContextAuthError,
    current_trusted_context,
    require_trusted_context,
    verify_context,
)
from mcp_server.config import SafePGSettings, get_settings
from mcp_server.db import SafePGDatabase
from mcp_server.tools import SafePGToolService

_CONTEXT_HEADER_BYTES = CONTEXT_HEADER_NAME.lower().encode("ascii")


class SignedContextASGIMiddleware:
    """Pure ASGI middleware enforcing HMAC-signed caller context on every HTTP request."""

    def __init__(self, app: ASGIApp, settings: SafePGSettings) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        token: str | None = None
        for header_name, header_value in scope.get("headers", []):
            if header_name.lower() == _CONTEXT_HEADER_BYTES:
                token = header_value.decode("latin-1")
                break

        try:
            ctx = verify_context(
                token,
                self.settings.mcp_internal_hmac_secret,
                max_age_seconds=self.settings.hmac_max_age_seconds,
                max_future_skew_seconds=self.settings.hmac_max_future_skew_seconds,
            )
        except ContextAuthError as exc:
            response = JSONResponse(
                status_code=401,
                content={"error": "unauthorized", "detail": str(exc)},
            )
            await response(scope, receive, send)
            return

        ctx_token = current_trusted_context.set(ctx)
        try:
            await self.app(scope, receive, send)
        finally:
            current_trusted_context.reset(ctx_token)


def build_mcp_server(
    settings: SafePGSettings | None = None,
    db: SafePGDatabase | None = None,
) -> tuple[FastMCP, SafePGDatabase]:
    """Create the FastMCP server bound to the 4 parameterized read-only tools."""
    cfg = settings or get_settings()
    database = db or SafePGDatabase(cfg)
    service = SafePGToolService(
        database,
        max_rows_limit=cfg.max_rows_limit,
        max_tool_calls_per_trace=cfg.max_tool_calls_per_trace,
    )

    mcp = FastMCP(
        name="SafePG-MCP",
        instructions=(
            "Read-only e-commerce support data server. All tenant and customer "
            "scoping is enforced server-side via signed context and PostgreSQL RLS."
        ),
    )

    @mcp.tool()
    async def get_order_status(order_id: str) -> dict[str, Any]:
        """Look up status, carrier, tracking number, and return metadata for a customer order."""
        ctx = require_trusted_context()
        return await service.get_order_status(ctx, order_id=order_id)

    @mcp.tool()
    async def get_customer_ticket_history(limit: int = 5) -> dict[str, Any]:
        """Retrieve recent sanitized support ticket summaries for the authenticated customer."""
        ctx = require_trusted_context()
        return await service.get_customer_ticket_history(ctx, limit=limit)

    @mcp.tool()
    async def check_return_eligibility(order_id: str) -> dict[str, Any]:
        """Evaluate whether a customer's order is eligible for return based on dates and rules."""
        ctx = require_trusted_context()
        return await service.check_return_eligibility(ctx, order_id=order_id)

    @mcp.tool()
    async def get_sla_summary(days: int = 7) -> dict[str, Any]:
        """Return aggregate SLA health metrics for the current store over the past N days."""
        ctx = require_trusted_context()
        return await service.get_sla_summary(ctx, days=days)

    return mcp, database


def create_mcp_http_app(
    settings: SafePGSettings | None = None,
    db: SafePGDatabase | None = None,
    *,
    path: str = "/mcp",
) -> ASGIApp:
    """Create the stateless Streamable HTTP ASGI app with HMAC auth and DB pool lifespan."""
    cfg = settings or get_settings()
    mcp, database = build_mcp_server(settings=cfg, db=db)

    http_app = mcp.http_app(
        path=path,
        middleware=[Middleware(SignedContextASGIMiddleware, settings=cfg)],
        json_response=True,
        stateless_http=True,
        transport="streamable-http",
    )

    inner_lifespan = http_app.router.lifespan_context

    @asynccontextmanager
    async def combined_lifespan(app: Any) -> AsyncIterator[None]:
        database.open()
        try:
            async with inner_lifespan(app):
                yield
        finally:
            database.close()

    http_app.router.lifespan_context = combined_lifespan
    return http_app


def create_app() -> ASGIApp:
    """Uvicorn factory entry point: `uvicorn mcp_server.server:create_app --factory`."""
    return create_mcp_http_app()
