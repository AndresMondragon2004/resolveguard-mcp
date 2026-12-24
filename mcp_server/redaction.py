"""Defense-in-depth PII redaction for SafePG-MCP outputs and audit logs.

Primary PII isolation happens at the PostgreSQL privilege/view layer
(`customers` is completely inaccessible to `read_only_agent`, and
`orders.shipping_address` + `tickets.body` are excluded from column grants).

This module adds a second Python-layer guard to scrub accidental PII embedded
in free-text fields (emails, formatted and unformatted 10-digit MX/US phones,
and formatted or continuous 13-19 digit payment cards) before data reaches the
LLM or `mcp_audit_logs`.
"""

from __future__ import annotations

import re
from typing import Any

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

# Matches 13-19 digit payment cards both grouped (4111-2222-3333-4444) and continuous
# (4111222233334444), without clobbering 12-digit FedEx tracking numbers (784910293847)
# or alphanumeric tracking IDs (1Z999AA10123456784, EST-99481022MX).
_CARD_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"(?:\d{4}[\s-]){3}\d{1,7}"
    r"|\d{13,19}"
    r")(?![A-Za-z0-9])"
)

# Matches international (+52/+1), formatted ((512) 555-0148, 55-1234-5678), AND
# unformatted 10-digit MX/US phone numbers (5512345678, 5125550148) in free text.
_PHONE_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"\+\d{1,3}[\s.-]?(?:\(\d{2,3}\)[\s.-]?)?\d{2,4}[\s.-]?\d{3,4}[\s.-]?\d{3,4}"
    r"|\(\d{2,3}\)[\s.-]?\d{3,4}[\s.-]?\d{4}"
    r"|\d{2,3}[\s.-]\d{3,4}[\s.-]\d{4}"
    r"|\d{10}"
    r")(?![A-Za-z0-9])"
)


def redact_text(text: str) -> str:
    """Scrub emails, card numbers (formatted or continuous), and phones from free text."""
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
