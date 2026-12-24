"""Signed internal Streamable HTTP client for calling SafePG-MCP from FastAPI.

Enforces:
  - Per-request HMAC-SHA256 signing of `TrustedContext(tenant_id, customer_id, trace_id)`
    in the `X-ResolveGuard-Context` header (LLM never sees or supplies tenant/customer).
  - Hard ceiling of `max_tool_calls = 3` per ticket execution.
  - Supports both in-process ASGI transport (single free container, zero cold-start
    overhead) and external Streamable HTTP URLs.
"""

from __future__ import annotations

import json
import time
from typing import Any

import httpx

from backend.schemas import AllowedMCPTool, MCPToolInvocationRecord
from mcp_server.auth import CONTEXT_HEADER_NAME, TrustedContext, sign_context

_MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}


class MCPToolBudgetExceededError(Exception):
    """Raised if an agent attempts more than `max_tool_calls` invocations on a single ticket."""


class SignedMCPClient:
    """Calls the mounted SafePG-MCP Streamable HTTP app with signed TrustedContext."""

    def __init__(
        self,
        *,
        hmac_secret: str,
        mcp_asgi_app: Any | None = None,
        base_url: str = "http://safepg-mcp.internal",
        mcp_path: str = "/mcp",
        max_tool_calls: int = 3,
    ) -> None:
        self._hmac_secret = hmac_secret
        self._mcp_asgi_app = mcp_asgi_app
        self._base_url = base_url.rstrip("/")
        self._mcp_path = mcp_path
        self._max_tool_calls = max_tool_calls

    def _extract_tool_payload(self, rpc_body: dict[str, Any]) -> dict[str, Any]:
        if "error" in rpc_body:
            return {"error": True, "detail": rpc_body["error"]}
        result = rpc_body.get("result", {})
        if isinstance(result.get("structuredContent"), dict):
            return result["structuredContent"]
        content = result.get("content") or []
        if content and isinstance(content[0], dict) and isinstance(content[0].get("text"), str):
            try:
                return json.loads(content[0]["text"])
            except json.JSONDecodeError:
                return {"raw_text": content[0]["text"]}
        return {"raw_result": result}

    async def invoke_tools(
        self,
        ctx: TrustedContext,
        calls: list[tuple[AllowedMCPTool, dict[str, Any]]],
    ) -> list[MCPToolInvocationRecord]:
        """Execute up to `max_tool_calls` signed MCP JSON-RPC calls over Streamable HTTP."""
        if len(calls) > self._max_tool_calls:
            raise MCPToolBudgetExceededError(
                f"Requested {len(calls)} MCP tool calls, exceeding budget of {self._max_tool_calls}"
            )

        if not calls:
            return []

        token = sign_context(ctx, self._hmac_secret)
        headers = {**_MCP_HEADERS, CONTEXT_HEADER_NAME: token}

        transport = (
            httpx.ASGITransport(app=self._mcp_asgi_app)
            if self._mcp_asgi_app is not None
            else None
        )

        records: list[MCPToolInvocationRecord] = []
        async with httpx.AsyncClient(
            transport=transport,
            base_url=self._base_url,
            timeout=15.0,
        ) as client:
            for idx, (tool_name, arguments) in enumerate(calls, start=1):
                start = time.perf_counter()
                resp = await client.post(
                    self._mcp_path,
                    headers=headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": idx,
                        "method": "tools/call",
                        "params": {"name": tool_name, "arguments": arguments},
                    },
                )
                latency_ms = int((time.perf_counter() - start) * 1000)
                resp.raise_for_status()
                payload = self._extract_tool_payload(resp.json())
                records.append(
                    MCPToolInvocationRecord(
                        tool_name=tool_name,
                        arguments=arguments,
                        result=payload,
                        latency_ms=latency_ms,
                    )
                )

        return records
