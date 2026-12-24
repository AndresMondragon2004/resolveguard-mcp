"""PostgreSQL state store for ResolveGuard tickets, transitions, executed actions, and idempotency.

Manages:
  - Serverless-resilient ConnectionPool (check_connection + keepalives + retry on Neon SSL drop).
  - Idempotent ticket creation (`Idempotency-Key` on inbound webhooks) + fast pre-check before
    rate-limit consumption.
  - Atomic state transitions (`tickets` + `ticket_state_transitions`).
  - Persisted `tickets.trace_artifacts` JSONB (`retrieved_chunks`, `mcp_tool_calls`, `token_usage`,
    `total_latency_ms`) so GET /tickets/{id} and HITL decisions never lose evidence.
  - Real `executed_actions` ledger table with `UNIQUE(ticket_id)` preventing double refunds at DB.
  - Row-locked (`SELECT ... FOR UPDATE`) idempotent Human-in-the-Loop approvals.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from psycopg_pool import ConnectionPool

from backend.schemas import (
    EscalationReason,
    ExecutedActionRecord,
    HITLApprovalRecord,
    MCPAuditRecord,
    StateTransitionRecord,
    TicketCreateRequest,
    TicketState,
)
from db.pool import create_resilient_pool, run_with_db_retry


class CustomerNotFoundError(Exception):
    """Raised when `(tenant_id, customer_id)` does not exist."""


class TicketNotFoundError(Exception):
    """Raised when `ticket_id` does not exist."""


class HITLConflictError(Exception):
    """Raised when attempting a conflicting decision on an already-decided HITL ticket."""


class TicketStore:
    """Thread-safe pooled persistence layer for the explicit state machine."""

    def __init__(self, admin_dsn: str) -> None:
        self._dsn = admin_dsn
        self._pool: ConnectionPool | None = None

    def open(self) -> None:
        if self._pool is None:
            self._pool = create_resilient_pool(
                self._dsn,
                min_size=1,
                max_size=5,
                use_dict_row=True,
            )

    def close(self) -> None:
        if self._pool is not None:
            self._pool.close()
            self._pool = None

    def _get_pool(self) -> ConnectionPool:
        if self._pool is None:
            self.open()
        assert self._pool is not None
        return self._pool

    def find_ticket_id_by_idempotency_key(self, idempotency_key: str) -> str | None:
        """Fast lookup used before consuming rate-limit quota on duplicate webhook retries."""
        pool = self._get_pool()

        def _op() -> str | None:
            with pool.connection() as conn, conn.cursor() as cur:
                cur.execute(
                    "SELECT ticket_id FROM tickets WHERE idempotency_key = %s",
                    (idempotency_key,),
                )
                row = cur.fetchone()
                return str(row["ticket_id"]) if row is not None else None

        return run_with_db_retry(_op)

    def create_or_get_ticket_idempotent(
        self,
        req: TicketCreateRequest,
        *,
        idempotency_key: str | None = None,
    ) -> tuple[dict[str, Any], bool]:
        """Insert a new ticket in `RECEIVED` state or return the existing row on duplicate key."""
        pool = self._get_pool()

        def _op() -> tuple[dict[str, Any], bool]:
            with pool.connection() as conn:
                with conn.transaction(), conn.cursor() as cur:
                    if idempotency_key:
                        cur.execute(
                            "SELECT * FROM tickets WHERE idempotency_key = %s",
                            (idempotency_key,),
                        )
                        existing = cur.fetchone()
                        if existing is not None:
                            return dict(existing), True

                    cur.execute(
                        """
                        SELECT customer_id FROM customers
                        WHERE customer_id = %s AND tenant_id = %s
                        """,
                        (req.customer_id, req.tenant_id),
                    )
                    if cur.fetchone() is None:
                        raise CustomerNotFoundError(
                            f"Customer {req.customer_id} not found for tenant {req.tenant_id}"
                        )

                    valid_fk_order_id: str | None = None
                    if req.order_id:
                        cur.execute(
                            """
                            SELECT order_id FROM orders
                            WHERE order_id = %s AND tenant_id = %s
                            """,
                            (req.order_id.strip(), req.tenant_id),
                        )
                        if cur.fetchone() is not None:
                            valid_fk_order_id = req.order_id.strip()

                    suffix = "MX" if req.tenant_id == "tenant_mx" else "US"
                    ticket_id = f"TKT-{suffix}-{uuid4().hex[:8].upper()}"
                    trace_id = uuid4()

                    cur.execute(
                        """
                        INSERT INTO tickets (
                            ticket_id,
                            trace_id,
                            idempotency_key,
                            tenant_id,
                            customer_id,
                            order_id,
                            language,
                            subject,
                            body,
                            state
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'RECEIVED')
                        ON CONFLICT (idempotency_key) DO NOTHING
                        RETURNING *
                        """,
                        (
                            ticket_id,
                            str(trace_id),
                            idempotency_key,
                            req.tenant_id,
                            req.customer_id,
                            valid_fk_order_id,
                            req.language,
                            req.subject,
                            req.body,
                        ),
                    )
                    inserted = cur.fetchone()
                    if inserted is None and idempotency_key:
                        cur.execute(
                            "SELECT * FROM tickets WHERE idempotency_key = %s",
                            (idempotency_key,),
                        )
                        existing_race = cur.fetchone()
                        assert existing_race is not None
                        return dict(existing_race), True

                    assert inserted is not None
                    row = dict(inserted)

                    cur.execute(
                        """
                        INSERT INTO ticket_state_transitions (
                            ticket_id, tenant_id, trace_id, from_state, to_state,
                            actor, metadata, latency_ms
                        )
                        VALUES (%s, %s, %s, NULL, 'RECEIVED', 'system', %s::jsonb, 0)
                        """,
                        (
                            row["ticket_id"],
                            row["tenant_id"],
                            str(row["trace_id"]),
                            json.dumps(
                                {
                                    "idempotency_key": idempotency_key,
                                    "requested_order_id": req.order_id,
                                }
                            ),
                        ),
                    )
                    return row, False

        return run_with_db_retry(_op)

    def record_transition(
        self,
        *,
        ticket_id: str,
        tenant_id: str,
        trace_id: UUID,
        from_state: TicketState | None,
        to_state: TicketState,
        actor: str,
        metadata: dict[str, Any] | None = None,
        latency_ms: int | None = None,
        category: str | None = None,
        priority: str | None = None,
        sla_due_at: datetime | None = None,
        escalation_reason: EscalationReason | None = None,
        resolution_summary: str | None = None,
    ) -> None:
        """Atomically persist a state change and append its transition audit row."""
        pool = self._get_pool()

        def _op() -> None:
            with pool.connection() as conn:
                with conn.pipeline(), conn.transaction(), conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE tickets
                        SET
                            state = %s,
                            category = COALESCE(%s, category),
                            priority = COALESCE(%s, priority),
                            sla_due_at = COALESCE(%s, sla_due_at),
                            escalation_reason = COALESCE(%s, escalation_reason),
                            resolution_summary = COALESCE(%s, resolution_summary),
                            updated_at = NOW()
                        WHERE ticket_id = %s
                        """,
                        (
                            to_state,
                            category,
                            priority,
                            sla_due_at,
                            escalation_reason,
                            resolution_summary,
                            ticket_id,
                        ),
                    )
                    cur.execute(
                        """
                        INSERT INTO ticket_state_transitions (
                            ticket_id, tenant_id, trace_id, from_state, to_state,
                            actor, metadata, latency_ms
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s)
                        """,
                        (
                            ticket_id,
                            tenant_id,
                            str(trace_id),
                            from_state,
                            to_state,
                            actor,
                            json.dumps(metadata or {}, default=str),
                            latency_ms,
                        ),
                    )

        run_with_db_retry(_op)

    def save_trace_artifacts(self, ticket_id: str, artifacts: dict[str, Any]) -> None:
        """Persist retrieved chunks, MCP tool calls, tokens, and latency on the ticket."""
        pool = self._get_pool()

        def _op() -> None:
            with pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE tickets
                        SET trace_artifacts = %s::jsonb, updated_at = NOW()
                        WHERE ticket_id = %s
                        """,
                        (json.dumps(artifacts, default=str), ticket_id),
                    )
                conn.commit()

        run_with_db_retry(_op)

    def record_executed_action(
        self,
        *,
        ticket_id: str,
        tenant_id: str,
        trace_id: UUID,
        action_type: str,
        approved_by: str | None,
        payload: dict[str, Any],
    ) -> ExecutedActionRecord:
        """Insert a unique ledger row into `executed_actions` (DB-enforced at-most-once)."""
        pool = self._get_pool()

        def _op() -> ExecutedActionRecord:
            with pool.connection() as conn:
                with conn.transaction(), conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO executed_actions (
                            ticket_id, tenant_id, trace_id, action_type,
                            status, approved_by, payload
                        )
                        VALUES (%s, %s, %s, %s, 'EXECUTED', %s, %s::jsonb)
                        ON CONFLICT (ticket_id) DO NOTHING
                        RETURNING *
                        """,
                        (
                            ticket_id,
                            tenant_id,
                            str(trace_id),
                            action_type,
                            approved_by,
                            json.dumps(payload, default=str),
                        ),
                    )
                    row = cur.fetchone()
                    if row is None:
                        cur.execute(
                            "SELECT * FROM executed_actions WHERE ticket_id = %s",
                            (ticket_id,),
                        )
                        row = cur.fetchone()
                    assert row is not None
                    return ExecutedActionRecord.model_validate(dict(row))

        return run_with_db_retry(_op)

    def create_hitl_approval(
        self,
        *,
        ticket_id: str,
        tenant_id: str,
        action_type: str,
        proposed_payload: dict[str, Any],
    ) -> HITLApprovalRecord:
        """Create a PENDING Human-in-the-Loop approval item for a paused ticket."""
        pool = self._get_pool()

        def _op() -> HITLApprovalRecord:
            with pool.connection() as conn:
                with conn.transaction(), conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO hitl_approvals (
                            ticket_id, tenant_id, action_type, proposed_payload, decision
                        )
                        VALUES (%s, %s, %s, %s::jsonb, 'PENDING')
                        ON CONFLICT (ticket_id) DO NOTHING
                        RETURNING *
                        """,
                        (
                            ticket_id,
                            tenant_id,
                            action_type,
                            json.dumps(proposed_payload, default=str),
                        ),
                    )
                    row = cur.fetchone()
                    if row is None:
                        cur.execute(
                            "SELECT * FROM hitl_approvals WHERE ticket_id = %s",
                            (ticket_id,),
                        )
                        row = cur.fetchone()
                    assert row is not None
                    return HITLApprovalRecord.model_validate(dict(row))

        return run_with_db_retry(_op)

    def decide_hitl_idempotent(
        self,
        *,
        ticket_id: str,
        decision: str,
        operator_id: str,
        note: str | None,
        idempotency_key: str | None = None,
    ) -> tuple[dict[str, Any], HITLApprovalRecord, bool]:
        """Row-locked idempotent HITL decision (prevents double refund on double click)."""
        pool = self._get_pool()

        def _op() -> tuple[dict[str, Any], HITLApprovalRecord, bool]:
            with pool.connection() as conn:
                with conn.transaction(), conn.cursor() as cur:
                    cur.execute(
                        "SELECT * FROM tickets WHERE ticket_id = %s FOR UPDATE",
                        (ticket_id,),
                    )
                    ticket_row = cur.fetchone()
                    if ticket_row is None:
                        raise TicketNotFoundError(f"Ticket {ticket_id} not found")

                    cur.execute(
                        "SELECT * FROM hitl_approvals WHERE ticket_id = %s FOR UPDATE",
                        (ticket_id,),
                    )
                    approval_row = cur.fetchone()
                    if approval_row is None:
                        raise HITLConflictError(
                            f"Ticket {ticket_id} does not have a Human-in-the-Loop approval record"
                        )

                    current_decision = approval_row["decision"]
                    if current_decision != "PENDING":
                        if current_decision == decision or (
                            idempotency_key and approval_row["idempotency_key"] == idempotency_key
                        ):
                            return (
                                dict(ticket_row),
                                HITLApprovalRecord.model_validate(dict(approval_row)),
                                True,
                            )
                        raise HITLConflictError(
                            f"Ticket {ticket_id} was already decided as {current_decision}"
                        )

                    cur.execute(
                        """
                        UPDATE hitl_approvals
                        SET
                            decision = %s,
                            decided_by = %s,
                            decision_note = %s,
                            decided_at = NOW(),
                            idempotency_key = COALESCE(%s, idempotency_key)
                        WHERE ticket_id = %s
                        RETURNING *
                        """,
                        (decision, operator_id, note, idempotency_key, ticket_id),
                    )
                    updated = cur.fetchone()
                    assert updated is not None
                    return (
                        dict(ticket_row),
                        HITLApprovalRecord.model_validate(dict(updated)),
                        False,
                    )

        return run_with_db_retry(_op)

    def get_ticket_bundle(
        self,
        ticket_id: str,
    ) -> tuple[
        dict[str, Any],
        list[StateTransitionRecord],
        list[MCPAuditRecord],
        HITLApprovalRecord | None,
        ExecutedActionRecord | None,
    ]:
        """Load persisted ticket, transitions, MCP audits, HITL record, and executed action."""
        pool = self._get_pool()

        def _op() -> tuple[
            dict[str, Any],
            list[StateTransitionRecord],
            list[MCPAuditRecord],
            HITLApprovalRecord | None,
            ExecutedActionRecord | None,
        ]:
            with pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT * FROM tickets WHERE ticket_id = %s", (ticket_id,))
                    ticket_row = cur.fetchone()
                if ticket_row is None:
                    raise TicketNotFoundError(f"Ticket {ticket_id} not found")
                ticket = dict(ticket_row)

                # Pipeline all 4 dependent reads into a single network round-trip
                with conn.pipeline():
                    c_trans = conn.cursor()
                    c_audits = conn.cursor()
                    c_hitl = conn.cursor()
                    c_exec = conn.cursor()
                    c_trans.execute(
                        """
                        SELECT from_state, to_state, actor, metadata, latency_ms, created_at
                        FROM ticket_state_transitions
                        WHERE ticket_id = %s
                        ORDER BY created_at ASC, id ASC
                        """,
                        (ticket_id,),
                    )
                    c_audits.execute(
                        """
                        SELECT tool_name, sanitized_params, rows_returned, latency_ms,
                               status, error_code, created_at
                        FROM mcp_audit_logs
                        WHERE trace_id = %s
                        ORDER BY created_at ASC
                        """,
                        (str(ticket["trace_id"]),),
                    )
                    c_hitl.execute(
                        "SELECT * FROM hitl_approvals WHERE ticket_id = %s",
                        (ticket_id,),
                    )
                    c_exec.execute(
                        "SELECT * FROM executed_actions WHERE ticket_id = %s",
                        (ticket_id,),
                    )
                    transitions = [
                        StateTransitionRecord.model_validate(dict(r)) for r in c_trans.fetchall()
                    ]
                    audits = [MCPAuditRecord.model_validate(dict(r)) for r in c_audits.fetchall()]
                    hitl_raw = c_hitl.fetchone()
                    hitl = HITLApprovalRecord.model_validate(dict(hitl_raw)) if hitl_raw else None
                    act_raw = c_exec.fetchone()
                    executed = (
                        ExecutedActionRecord.model_validate(dict(act_raw)) if act_raw else None
                    )
                    c_trans.close()
                    c_audits.close()
                    c_hitl.close()
                    c_exec.close()

                return ticket, transitions, audits, hitl, executed

        return run_with_db_retry(_op)

    def list_pending_hitl(self, tenant_id: str | None = None) -> list[HITLApprovalRecord]:
        """Return all pending Human-in-the-Loop approvals, optionally filtered by tenant."""
        pool = self._get_pool()

        def _op() -> list[HITLApprovalRecord]:
            with pool.connection() as conn, conn.cursor() as cur:
                if tenant_id:
                    cur.execute(
                        """
                        SELECT * FROM hitl_approvals
                        WHERE decision = 'PENDING' AND tenant_id = %s
                        ORDER BY created_at DESC
                        """,
                        (tenant_id,),
                    )
                else:
                    cur.execute(
                        """
                        SELECT * FROM hitl_approvals
                        WHERE decision = 'PENDING'
                        ORDER BY created_at DESC
                        """
                    )
                return [HITLApprovalRecord.model_validate(dict(r)) for r in cur.fetchall()]

        return run_with_db_retry(_op)
