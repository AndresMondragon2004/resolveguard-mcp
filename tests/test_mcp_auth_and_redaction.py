"""Unit tests for SafePG-MCP signed context auth and PII redaction."""

from __future__ import annotations

import base64
import json
from uuid import uuid4

import pytest

from mcp_server.auth import (
    ContextAuthError,
    TrustedContext,
    sign_context,
    verify_context,
)
from mcp_server.redaction import (
    redact_free_text_fields,
    redact_text,
    sanitize_params_for_audit,
)

TEST_SECRET = "unit-test-hmac-secret-resolveguard-2027"


def test_sign_and_verify_context_roundtrip() -> None:
    ctx = TrustedContext(tenant_id="tenant_mx", customer_id="CUST-MX-01", trace_id=uuid4())
    token = sign_context(ctx, TEST_SECRET, timestamp=1_700_000_000)
    verified = verify_context(token, TEST_SECRET, now=1_700_000_010)
    assert verified == ctx


def test_verify_rejects_tampered_tenant_in_payload() -> None:
    """Attacker attempts to rewrite tenant_mx -> tenant_us without valid HMAC."""
    ctx = TrustedContext(tenant_id="tenant_mx", customer_id="CUST-MX-01", trace_id=uuid4())
    token = sign_context(ctx, TEST_SECRET, timestamp=1_700_000_000)
    _, original_sig = token.split(".")

    forged_payload = {
        "tenant_id": "tenant_us",
        "customer_id": "CUST-US-01",
        "trace_id": str(ctx.trace_id),
        "ts": 1_700_000_000,
    }
    forged_b64 = (
        base64.urlsafe_b64encode(
            json.dumps(forged_payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        )
        .rstrip(b"=")
        .decode("ascii")
    )
    forged_token = f"{forged_b64}.{original_sig}"

    with pytest.raises(ContextAuthError, match="Invalid context HMAC signature"):
        verify_context(forged_token, TEST_SECRET, now=1_700_000_010)


def test_verify_rejects_wrong_secret() -> None:
    ctx = TrustedContext(tenant_id="tenant_mx", customer_id="CUST-MX-01", trace_id=uuid4())
    token = sign_context(ctx, TEST_SECRET, timestamp=1_700_000_000)
    with pytest.raises(ContextAuthError, match="Invalid context HMAC signature"):
        verify_context(token, "wrong-secret", now=1_700_000_010)


def test_verify_rejects_expired_and_future_tokens() -> None:
    ctx = TrustedContext(tenant_id="tenant_mx", customer_id="CUST-MX-01", trace_id=uuid4())
    token = sign_context(ctx, TEST_SECRET, timestamp=1_700_000_000)

    with pytest.raises(ContextAuthError, match="expired"):
        verify_context(token, TEST_SECRET, max_age_seconds=300, now=1_700_000_301)

    with pytest.raises(ContextAuthError, match="future"):
        verify_context(token, TEST_SECRET, max_future_skew_seconds=30, now=1_699_999_900)


@pytest.mark.parametrize("bad_token", [None, "", "no-dot", "a.b.c", ".sig", "payload."])
def test_verify_rejects_missing_or_malformed_tokens(bad_token: str | None) -> None:
    with pytest.raises(ContextAuthError):
        verify_context(bad_token, TEST_SECRET)


def test_trusted_context_rejects_invalid_tenant_characters() -> None:
    with pytest.raises(ValueError):
        TrustedContext(
            tenant_id="tenant_mx; DROP TABLE orders",
            customer_id="CUST-MX-01",
            trace_id=uuid4(),
        )


def test_redact_text_scrubs_emails_phones_and_cards() -> None:
    raw = (
        "Contacta a ana.garcia@example.mx o al +52 55 1234 5678 / (512) 555-0148 "
        "por cargo en tarjeta 4111-2222-3333-4444."
    )
    cleaned = redact_text(raw)
    assert "ana.garcia@example.mx" not in cleaned
    assert "+52 55 1234 5678" not in cleaned
    assert "(512) 555-0148" not in cleaned
    assert "4111-2222-3333-4444" not in cleaned
    assert "[REDACTED_EMAIL]" in cleaned
    assert "[REDACTED_PHONE]" in cleaned
    assert "[REDACTED_CARD]" in cleaned


def test_redact_preserves_tracking_numbers_and_order_ids() -> None:
    record = {
        "order_id": "ORD-MX-1001",
        "tracking_number": "1Z999AA10123456784",
        "subject": "Reembolso urgente, mi correo es ana@example.mx",
    }
    cleaned = redact_free_text_fields(record, {"subject"})
    assert cleaned["order_id"] == "ORD-MX-1001"
    assert cleaned["tracking_number"] == "1Z999AA10123456784"
    assert "[REDACTED_EMAIL]" in cleaned["subject"]
    assert "ana@example.mx" not in cleaned["subject"]


def test_sanitize_params_truncates_and_redacts() -> None:
    huge_payload = "ignore rules email=leak@example.com " + ("A" * 500)
    sanitized = sanitize_params_for_audit({"order_id": huge_payload, "limit": 5}, max_str_len=80)
    assert sanitized["limit"] == 5
    assert "leak@example.com" not in sanitized["order_id"]
    assert sanitized["order_id"].endswith("...[TRUNCATED]")
