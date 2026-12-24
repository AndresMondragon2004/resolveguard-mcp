"""Signed internal context authentication for SafePG-MCP (Anti-Confused Deputy).

SECURITY INVARIANT:
  Neither `tenant_id` nor `customer_id` is ever exposed as an LLM tool parameter.
  FastAPI signs `{tenant_id, customer_id, trace_id, ts}` with HMAC-SHA256 and
  sends it in the `X-ResolveGuard-Context` HTTP header on internal MCP calls.
  SafePG-MCP verifies the signature and timestamp window before executing any tool.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
from contextvars import ContextVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator

CONTEXT_HEADER_NAME = "X-ResolveGuard-Context"
_TENANT_ID_RE = re.compile(r"^[a-z0-9_-]{2,64}$")
_CUSTOMER_ID_RE = re.compile(r"^[A-Za-z0-9_-]{2,64}$")


class ContextAuthError(Exception):
    """Raised when the signed internal context header is missing, invalid, or expired."""


class TrustedContext(BaseModel):
    """Verified server-side caller identity bound to a single MCP request."""

    model_config = ConfigDict(frozen=True)

    tenant_id: str
    customer_id: str
    trace_id: UUID

    @field_validator("tenant_id")
    @classmethod
    def validate_tenant_id(cls, value: str) -> str:
        if not _TENANT_ID_RE.match(value):
            raise ValueError("Invalid tenant_id format")
        return value

    @field_validator("customer_id")
    @classmethod
    def validate_customer_id(cls, value: str) -> str:
        if not _CUSTOMER_ID_RE.match(value):
            raise ValueError("Invalid customer_id format")
        return value


current_trusted_context: ContextVar[TrustedContext | None] = ContextVar(
    "current_trusted_context",
    default=None,
)


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode(encoded + padding)


def sign_context(
    ctx: TrustedContext,
    secret: str,
    timestamp: int | None = None,
) -> str:
    """Create an HMAC-SHA256 signed token carrying TrustedContext and Unix timestamp."""
    if not secret:
        raise ValueError("HMAC secret must not be empty")

    ts = int(time.time()) if timestamp is None else int(timestamp)
    payload = {
        "tenant_id": ctx.tenant_id,
        "customer_id": ctx.customer_id,
        "trace_id": str(ctx.trace_id),
        "ts": ts,
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = _b64url_encode(payload_bytes)
    signature = hmac.new(
        secret.encode("utf-8"),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return f"{payload_b64}.{signature}"


def verify_context(
    token: str | None,
    secret: str,
    *,
    max_age_seconds: int = 300,
    max_future_skew_seconds: int = 30,
    now: int | None = None,
) -> TrustedContext:
    """Verify HMAC signature, replay timestamp window, and payload schema."""
    if not token or not isinstance(token, str):
        raise ContextAuthError("Missing X-ResolveGuard-Context header")

    parts = token.strip().split(".")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise ContextAuthError("Malformed signed context token")

    payload_b64, provided_sig = parts
    expected_sig = hmac.new(
        secret.encode("utf-8"),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(provided_sig, expected_sig):
        raise ContextAuthError("Invalid context HMAC signature")

    try:
        decoded = _b64url_decode(payload_b64)
        data = json.loads(decoded.decode("utf-8"))
    except Exception as exc:
        raise ContextAuthError("Corrupted signed context payload") from exc

    if not isinstance(data, dict) or not isinstance(data.get("ts"), int):
        raise ContextAuthError("Missing or invalid timestamp in context payload")

    current_ts = int(time.time()) if now is None else int(now)
    age = current_ts - data["ts"]
    if age > max_age_seconds:
        raise ContextAuthError("Signed context token has expired")
    if age < -max_future_skew_seconds:
        raise ContextAuthError("Signed context token timestamp is too far in the future")

    try:
        return TrustedContext(
            tenant_id=data["tenant_id"],
            customer_id=data["customer_id"],
            trace_id=data["trace_id"],
        )
    except Exception as exc:
        raise ContextAuthError(f"Invalid context fields: {exc}") from exc


def require_trusted_context() -> TrustedContext:
    """Fetch the verified TrustedContext bound to the current async execution."""
    ctx = current_trusted_context.get()
    if ctx is None:
        raise ContextAuthError("No verified TrustedContext bound to this request")
    return ctx
