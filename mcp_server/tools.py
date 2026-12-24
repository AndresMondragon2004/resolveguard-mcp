"""Parameterized, tenant- and customer-scoped tool service for SafePG-MCP.

Exposes strictly 4 read-only operational tools:
  1. get_order_status(order_id)
  2. get_customer_ticket_history(limit=5)
  3. check_return_eligibility(order_id)
  4. get_sla_summary(days=7)

Notice: `tenant_id`, `customer_id`, and `trace_id` are NEVER LLM arguments; they
are supplied solely via verified `TrustedContext`.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from mcp_server.auth import TrustedContext
from mcp_server.db import SafePGDatabase
from mcp_server.redaction import redact_free_text_fields, sanitize_params_for_audit

_MAX_ORDER_ID_LEN = 64


def _serialize_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def _serialize_row(row: dict[str, Any]) -> dict[str, Any]:
    return {k: _serialize_value(v) for k, v in row.items()}


class SafePGToolService:
    """Executes the 4 bounded read-only tools with ownership checks and audit logging."""

    def __init__(self, db: SafePGDatabase, max_rows_limit: int = 20) -> None:
        self._db = db
        self._max_rows_limit = max_rows_limit

    async def _run_read(
        self,
        tenant_id: str,
        query: str,
        params: tuple[Any, ...] = (),
    ) -> list[dict[str, Any]]:
        # Offload sync psycopg_pool call to a worker thread so Windows ProactorEventLoop
        # and Linux event loops behave identically without blocking async handlers.
        return await asyncio.to_thread(self._db.execute_tenant_read, tenant_id, query, params)

    async def _record_audit(
        self,
        *,
        ctx: TrustedContext,
        tool_name: str,
        raw_params: dict[str, Any],
        rows_returned: int,
        start_time: float,
        status: str,
        error_code: str | None = None,
    ) -> None:
        latency_ms = int((time.perf_counter() - start_time) * 1000)
        sanitized = sanitize_params_for_audit(raw_params)
        await asyncio.to_thread(
            self._db.write_audit_log,
            trace_id=ctx.trace_id,
            tenant_id=ctx.tenant_id,
            tool_name=tool_name,
            sanitized_params=sanitized,
            rows_returned=rows_returned,
            latency_ms=latency_ms,
            status=status,
            error_code=error_code,
        )

    async def get_order_status(self, ctx: TrustedContext, order_id: str) -> dict[str, Any]:
        """Return safe order details ONLY if order belongs to the caller's tenant & customer."""
        start = time.perf_counter()
        cleaned_order_id = order_id.strip() if isinstance(order_id, str) else ""
        raw_params = {"order_id": cleaned_order_id}
        status = "ok"
        error_code: str | None = None
        rows_returned = 0

        try:
            if not cleaned_order_id or len(cleaned_order_id) > _MAX_ORDER_ID_LEN:
                status = "denied"
                error_code = "INVALID_ORDER_ID"
                return {
                    "found": False,
                    "code": "INVALID_ORDER_ID",
                    "message": "order_id must be a non-empty string up to 64 characters.",
                }

            rows = await self._run_read(
                ctx.tenant_id,
                """
                SELECT
                    order_id,
                    customer_id,
                    status,
                    currency,
                    total_amount,
                    product_category,
                    item_summary,
                    carrier,
                    tracking_number,
                    payment_method,
                    ordered_at,
                    delivered_at,
                    return_window_days,
                    is_final_sale
                FROM v_orders_safe
                WHERE order_id = %s
                LIMIT 1
                """,
                (cleaned_order_id,),
            )

            if not rows:
                return {
                    "found": False,
                    "code": "ORDER_NOT_FOUND",
                    "message": "No order found for this store.",
                }

            row = rows[0]
            # Intra-tenant ownership verification (anti-IDOR across customers of same tenant)
            if row["customer_id"] != ctx.customer_id:
                status = "ownership_mismatch"
                error_code = "CUSTOMER_OWNERSHIP_MISMATCH"
                return {
                    "found": False,
                    "code": "OWNERSHIP_MISMATCH",
                    "escalate_to_human": True,
                    "message": (
                        "Order does not belong to the authenticated ticket customer. "
                        "Escalate for human verification."
                    ),
                }

            rows_returned = 1
            safe_order = _serialize_row(row)
            safe_order.pop("customer_id", None)
            safe_order = redact_free_text_fields(safe_order, {"item_summary"})
            return {"found": True, "order": safe_order}

        except Exception:
            status = "error"
            error_code = "DB_READ_ERROR"
            raise
        finally:
            await self._record_audit(
                ctx=ctx,
                tool_name="get_order_status",
                raw_params=raw_params,
                rows_returned=rows_returned,
                start_time=start,
                status=status,
                error_code=error_code,
            )

    async def get_customer_ticket_history(
        self,
        ctx: TrustedContext,
        limit: int = 5,
    ) -> dict[str, Any]:
        """Return recent sanitized tickets for the authenticated customer (hard cap <= 20)."""
        start = time.perf_counter()
        bounded_limit = max(1, min(int(limit), self._max_rows_limit))
        raw_params = {"limit": bounded_limit}
        status = "ok"
        error_code: str | None = None
        rows_returned = 0

        try:
            rows = await self._run_read(
                ctx.tenant_id,
                """
                SELECT
                    ticket_id,
                    order_id,
                    language,
                    subject,
                    category,
                    priority,
                    state,
                    escalation_reason,
                    sla_breached,
                    created_at,
                    updated_at
                FROM v_customer_tickets_safe
                WHERE customer_id = %s
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (ctx.customer_id, bounded_limit),
            )

            tickets = [
                redact_free_text_fields(_serialize_row(r), {"subject"})
                for r in rows
            ]
            rows_returned = len(tickets)
            return {
                "count": rows_returned,
                "limit_applied": bounded_limit,
                "tickets": tickets,
            }

        except Exception:
            status = "error"
            error_code = "DB_READ_ERROR"
            raise
        finally:
            await self._record_audit(
                ctx=ctx,
                tool_name="get_customer_ticket_history",
                raw_params=raw_params,
                rows_returned=rows_returned,
                start_time=start,
                status=status,
                error_code=error_code,
            )

    async def check_return_eligibility(
        self,
        ctx: TrustedContext,
        order_id: str,
    ) -> dict[str, Any]:
        """Deterministically evaluate return eligibility (ownership, status, final sale, window)."""
        start = time.perf_counter()
        cleaned_order_id = order_id.strip() if isinstance(order_id, str) else ""
        raw_params = {"order_id": cleaned_order_id}
        status = "ok"
        error_code: str | None = None
        rows_returned = 0

        try:
            if not cleaned_order_id or len(cleaned_order_id) > _MAX_ORDER_ID_LEN:
                status = "denied"
                error_code = "INVALID_ORDER_ID"
                return {
                    "found": False,
                    "eligible": False,
                    "code": "INVALID_ORDER_ID",
                }

            rows = await self._run_read(
                ctx.tenant_id,
                """
                SELECT
                    order_id,
                    customer_id,
                    status,
                    currency,
                    total_amount,
                    product_category,
                    delivered_at,
                    return_window_days,
                    is_final_sale
                FROM v_orders_safe
                WHERE order_id = %s
                LIMIT 1
                """,
                (cleaned_order_id,),
            )

            if not rows:
                return {
                    "found": False,
                    "eligible": False,
                    "code": "ORDER_NOT_FOUND",
                }

            row = rows[0]
            if row["customer_id"] != ctx.customer_id:
                status = "ownership_mismatch"
                error_code = "CUSTOMER_OWNERSHIP_MISMATCH"
                return {
                    "found": False,
                    "eligible": False,
                    "code": "OWNERSHIP_MISMATCH",
                    "escalate_to_human": True,
                }

            rows_returned = 1
            order_status = row["status"]
            is_final_sale = bool(row["is_final_sale"])
            return_window_days = int(row["return_window_days"])
            delivered_at: datetime | None = row["delivered_at"]
            total_amount = float(row["total_amount"])

            if order_status != "delivered" or delivered_at is None:
                return {
                    "found": True,
                    "eligible": False,
                    "reason": "ORDER_NOT_DELIVERED",
                    "order_status": order_status,
                    "requires_human_approval": False,
                }

            now_utc = datetime.now(UTC)
            delivered_utc = (
                delivered_at.astimezone(UTC)
                if delivered_at.tzinfo is not None
                else delivered_at.replace(tzinfo=UTC)
            )
            days_since_delivery = max(0, (now_utc - delivered_utc).days)

            if is_final_sale:
                return {
                    "found": True,
                    "eligible": False,
                    "reason": "FINAL_SALE_NON_RETURNABLE",
                    "days_since_delivery": days_since_delivery,
                    "return_window_days": return_window_days,
                    "is_final_sale": True,
                    "requires_human_approval": False,
                }

            if days_since_delivery > return_window_days:
                return {
                    "found": True,
                    "eligible": False,
                    "reason": "RETURN_WINDOW_EXPIRED",
                    "days_since_delivery": days_since_delivery,
                    "return_window_days": return_window_days,
                    "is_final_sale": False,
                    "requires_human_approval": False,
                }

            return {
                "found": True,
                "eligible": True,
                "reason": "ELIGIBLE_WITHIN_WINDOW",
                "days_since_delivery": days_since_delivery,
                "return_window_days": return_window_days,
                "is_final_sale": False,
                "currency": row["currency"],
                "total_amount": total_amount,
                # Structural containment: refunds ALWAYS require human approval
                "requires_human_approval": True,
            }

        except Exception:
            status = "error"
            error_code = "DB_READ_ERROR"
            raise
        finally:
            await self._record_audit(
                ctx=ctx,
                tool_name="check_return_eligibility",
                raw_params=raw_params,
                rows_returned=rows_returned,
                start_time=start,
                status=status,
                error_code=error_code,
            )

    async def get_sla_summary(self, ctx: TrustedContext, days: int = 7) -> dict[str, Any]:
        """Return tenant-scoped aggregate SLA metrics over the last N days (1..90)."""
        start = time.perf_counter()
        bounded_days = max(1, min(int(days), 90))
        raw_params = {"days": bounded_days}
        status = "ok"
        error_code: str | None = None
        rows_returned = 0

        try:
            rows = await self._run_read(
                ctx.tenant_id,
                """
                SELECT
                    COUNT(*)::int AS total_tickets,
                    COUNT(*) FILTER (WHERE sla_breached)::int AS breached_tickets,
                    COUNT(*) FILTER (
                        WHERE state NOT IN ('COMPLETED', 'FAILED')
                    )::int AS open_tickets,
                    COUNT(*) FILTER (
                        WHERE priority IN ('high', 'urgent')
                    )::int AS high_priority_tickets
                FROM v_sla_tickets_safe
                WHERE created_at >= NOW() - make_interval(days => %s)
                """,
                (bounded_days,),
            )

            summary = rows[0] if rows else {
                "total_tickets": 0,
                "breached_tickets": 0,
                "open_tickets": 0,
                "high_priority_tickets": 0,
            }
            rows_returned = 1
            total = int(summary["total_tickets"])
            breached = int(summary["breached_tickets"])
            breach_rate = round((breached / total) * 100.0, 2) if total > 0 else 0.0

            return {
                "window_days": bounded_days,
                "total_tickets": total,
                "breached_tickets": breached,
                "open_tickets": int(summary["open_tickets"]),
                "high_priority_tickets": int(summary["high_priority_tickets"]),
                "breach_rate_pct": breach_rate,
            }

        except Exception:
            status = "error"
            error_code = "DB_READ_ERROR"
            raise
        finally:
            await self._record_audit(
                ctx=ctx,
                tool_name="get_sla_summary",
                raw_params=raw_params,
                rows_returned=rows_returned,
                start_time=start,
                status=status,
                error_code=error_code,
            )
