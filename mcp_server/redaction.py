"""Defense-in-depth PII redaction for SafePG-MCP outputs and audit logs.

Primary PII isolation happens at the PostgreSQL privilege/view layer
(`customers` is completely inaccessible to `read_only_agent`, and
`orders.shipping_address` + `tickets.body` are excluded from column grants).

This module adds a second Python-layer guard to scrub accidental PII embedded
in free-text fields (e.g., ticket subjects or order item summaries) before data
ever reaches the LLM or `mcp_audit_logs`.
"""

from __future__ import annotations

import re
from typing import Any

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

# Matches international/MX/US phone numbers with separators or country code
# without clobbering alphanumeric carrier tracking IDs like 1Z999AA10123456784.
_PHONE_RE = re.compile(
    r"(?<!\w)(?:"
    r"\+\d{1,3}[\s.-]?(?:\(\d{2,3}\)[\s.-]?)?\d{2,4}[\s.-]?\d{3,4}[\s.-]?\d{3,4}"
    r"|\(\d{2,3}\)[\s.-]?\d{3,4}[\s.-]?\d{4}"
    r"|\d{2,3}[\s-]\d{3,4}[\s-]\d{4}"
    r")(?!\w)"
)

# Matches 13-19 digit payment card sequences separated by spaces or dashes
_CARD_RE = re.compile(r"(?<!\w)(?:\d{4}[\s-]){3}\d{1,7}(?!\w)")


def redact_text(text: str) -> str:
    """Scrub emails, phone numbers, and card-like sequences from free text."""
    redacted = _EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    redacted = _CARD_RE.sub("[REDACTED_CARD]", redacted)
    redacted = _PHONE_RE.sub("[REDACTED_PHONE]", redacted)
    return redacted


def redact_free_text_fields(record: dict[str, Any], fields: set[str]) -> dict[str, Any]:
    """Return a shallow copy of `record` with PII redacted on specified free-text keys."""
    sanitized = dict(record)
    for key in fields:
        value = sanitized.get(key)
        if isinstance(value, str):
            sanitized[key] = redact_text(value)
    return sanitized


def sanitize_params_for_audit(params: dict[str, Any], max_str_len: int = 200) -> dict[str, Any]:
    """Sanitize and bound tool parameters before inserting into `mcp_audit_logs`."""
    cleaned: dict[str, Any] = {}
    for key, value in params.items():
        if isinstance(value, str):
            scrubbed = redact_text(value)
            if len(scrubbed) > max_str_len:
                scrubbed = scrubbed[:max_str_len] + "...[TRUNCATED]"
            cleaned[key] = scrubbed
        elif isinstance(value, (int, float, bool)) or value is None:
            cleaned[key] = value
        else:
            cleaned[key] = redact_text(str(value))[:max_str_len]
    return cleaned
