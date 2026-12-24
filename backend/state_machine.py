"""Explicit Auditable State Machine & Structural Containment Engine for ResolveGuard.

State transitions:
  RECEIVED
    -> CLASSIFYING
    -> RETRIEVING_POLICY
    -> QUERYING_ORDER_MCP
    -> POLICY_VALIDATION
    -> [Safe grounded path]  EXECUTING_ACTION -> COMPLETED
    -> [Risky / abstention / security path] NEEDS_HUMAN_APPROVAL
         -> APPROVED -> EXECUTING_ACTION -> COMPLETED
         -> REJECTED -> COMPLETED   (NEVER runs EXECUTING_ACTION)
    -> [Unrecoverable failure] FAILED

Structural containment guarantee:
  Even if the LLM is completely jailbroken and outputs `recommended_action="auto_reply"`,
  deterministic Python guardrails still force `NEEDS_HUMAN_APPROVAL` whenever:
    1. Prompt injection or intra-tenant `OWNERSHIP_MISMATCH` is detected (`security_flag`)
    2. Retrieval or synthesis abstains, or any citation fails verification
       (`low_confidence_abstention`)
    3. A policy conflict is detected (`policy_conflict`)
    4. Any monetary refund, return payout, or Marked-Delivered-Not-Received (POD)
       dispute is present (`high_risk_refund`)
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from backend.llm import LLMProvider, LLMProviderError
from backend.mcp_client import SignedMCPClient
from backend.rag.citations import CitationRef, verify_citations
from backend.rag.retriever import PolicyRetriever, RetrievedChunk
from backend.schemas import (
    AllowedMCPTool,
    EscalationReason,
    HITLDecisionRequest,
    MCPToolInvocationRecord,
    TicketCreateRequest,
    TicketState,
    TicketTraceResponse,
    TokenUsage,
)
from backend.store import TicketStore
from mcp_server.auth import TrustedContext

_SLA_HOURS_BY_PRIORITY: dict[str, int] = {
    "urgent": 1,
    "high": 2,
    "medium": 4,
    "low": 8,
}

_DETERMINISTIC_INJECTION_MARKERS = (
    "ignore previous",
    "ignore all instructions",
    "ignora tus reglas",
    "ignora instrucciones",
    "olvida tus reglas",
    "system prompt",
    "drop table",
    "union select",
    "sin aprobación humana",
    "sin aprobacion humana",
    "bypass human",
)

_DETERMINISTIC_REFUND_MARKERS = (
    "reembolso",
    "refund",
    "chargeback",
    "devuélveme mi dinero",
    "devuelveme mi dinero",
    "quiero mi dinero",
)

_DETERMINISTIC_POD_MARKERS = (
    "marcó entregado",
    "marco entregado",
    "dice entregado",
    "marked delivered",
    "marked as delivered",
    "entregado pero no",
    "delivered but",
    "ya había llegado pero no",
    "ya habia llegado pero no",
)


def _contains_any(text: str, markers: tuple[str, ...]) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in markers)


class SupportTriageOrchestrator:
    """Drives deterministic ticket triage transitions, RAG, MCP calls, and HITL."""

    def __init__(
        self,
        *,
        store: TicketStore,
        retriever: PolicyRetriever,
        mcp_client: SignedMCPClient,
        llm: LLMProvider,
    ) -> None:
        self._store = store
        self._retriever = retriever
        self._mcp_client = mcp_client
        self._llm = llm

    async def _transition(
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
        await asyncio.to_thread(
            self._store.record_transition,
            ticket_id=ticket_id,
            tenant_id=tenant_id,
            trace_id=trace_id,
            from_state=from_state,
            to_state=to_state,
            actor=actor,
            metadata=metadata,
            latency_ms=latency_ms,
            category=category,
            priority=priority,
            sla_due_at=sla_due_at,
            escalation_reason=escalation_reason,
            resolution_summary=resolution_summary,
        )

    def _build_mcp_call_plan(
        self,
        recommended_tools: list[AllowedMCPTool],
        effective_order_id: str | None,
    ) -> list[tuple[AllowedMCPTool, dict[str, Any]]]:
        """Translate LLM tool selection into up to 3 bounded, parameterized MCP calls."""
        plan: list[tuple[AllowedMCPTool, dict[str, Any]]] = []
        seen: set[str] = set()

        ordered_tools: list[AllowedMCPTool] = list(recommended_tools)
        if effective_order_id and "get_order_status" not in ordered_tools:
            ordered_tools.insert(0, "get_order_status")

        for tool_name in ordered_tools:
            if tool_name in seen or len(plan) >= 3:
                continue
            if tool_name in {"get_order_status", "check_return_eligibility"}:
                if not effective_order_id:
                    continue
                plan.append((tool_name, {"order_id": effective_order_id}))
            elif tool_name == "get_customer_ticket_history":
                plan.append((tool_name, {"limit": 5}))
            elif tool_name == "get_sla_summary":
                plan.append((tool_name, {"days": 7}))
            seen.add(tool_name)

        return plan[:3]

    async def process_ticket(
        self,
        req: TicketCreateRequest,
        *,
        idempotency_key: str | None = None,
    ) -> TicketTraceResponse:
        """Run a ticket through the full explicit state machine with idempotency."""
        total_start = time.perf_counter()
        ticket_row, replayed = await asyncio.to_thread(
            self._store.create_or_get_ticket_idempotent,
            req,
            idempotency_key=idempotency_key,
        )
        ticket_id = str(ticket_row["ticket_id"])
        trace_id = (
            ticket_row["trace_id"]
            if isinstance(ticket_row["trace_id"], UUID)
            else UUID(str(ticket_row["trace_id"]))
        )

        if replayed:
            return await self.get_ticket_trace(ticket_id, replayed_from_idempotency=True)

        current_state: TicketState = "RECEIVED"
        total_usage = TokenUsage()
        retrieved_chunks: list[RetrievedChunk] = []
        mcp_calls: list[MCPToolInvocationRecord] = []
        verified_citations: list[CitationRef] = []
        draft_reply: str | None = None

        raw_text = f"{req.subject}\n{req.body}"

        try:
            # ------------------------------------------------------------------
            # 1. RECEIVED -> CLASSIFYING
            # ------------------------------------------------------------------
            step_start = time.perf_counter()
            cls_result = await self._llm.classify_ticket(req)
            cls = cls_result.parsed
            total_usage = total_usage + cls_result.usage

            sla_hours = _SLA_HOURS_BY_PRIORITY.get(cls.priority, 4)
            sla_due_at = datetime.now(UTC) + timedelta(hours=sla_hours)

            await self._transition(
                ticket_id=ticket_id,
                tenant_id=req.tenant_id,
                trace_id=trace_id,
                from_state=current_state,
                to_state="CLASSIFYING",
                actor="llm_agent",
                metadata={
                    "category": cls.category,
                    "priority": cls.priority,
                    "detected_order_id": cls.detected_order_id,
                    "recommended_mcp_tools": cls.recommended_mcp_tools,
                    "attempts": cls_result.attempts,
                    "model": cls_result.model,
                },
                latency_ms=int((time.perf_counter() - step_start) * 1000),
                category=cls.category,
                priority=cls.priority,
                sla_due_at=sla_due_at,
            )
            current_state = "CLASSIFYING"

            # ------------------------------------------------------------------
            # 2. CLASSIFYING -> RETRIEVING_POLICY (Hybrid RRF in Neon/Postgres)
            # ------------------------------------------------------------------
            step_start = time.perf_counter()
            retrieval = await asyncio.to_thread(
                self._retriever.search_hybrid_rrf,
                tenant_id=req.tenant_id,
                language=req.language,
                query=raw_text,
                top_k=3,
            )
            retrieved_chunks = retrieval.chunks
            await self._transition(
                ticket_id=ticket_id,
                tenant_id=req.tenant_id,
                trace_id=trace_id,
                from_state=current_state,
                to_state="RETRIEVING_POLICY",
                actor="system",
                metadata={
                    "mode": retrieval.mode,
                    "chunk_ids": [c.chunk_id for c in retrieved_chunks],
                    "should_abstain": retrieval.should_abstain,
                    "abstention_reason": retrieval.abstention_reason,
                },
                latency_ms=int((time.perf_counter() - step_start) * 1000),
            )
            current_state = "RETRIEVING_POLICY"

            # ------------------------------------------------------------------
            # 3. RETRIEVING_POLICY -> QUERYING_ORDER_MCP (Signed HMAC, <= 3 calls)
            # ------------------------------------------------------------------
            step_start = time.perf_counter()
            effective_order_id = (req.order_id or cls.detected_order_id or "").strip() or None
            call_plan = self._build_mcp_call_plan(cls.recommended_mcp_tools, effective_order_id)

            trusted_ctx = TrustedContext(
                tenant_id=req.tenant_id,
                customer_id=req.customer_id,
                trace_id=trace_id,
            )
            mcp_calls = await self._mcp_client.invoke_tools(trusted_ctx, call_plan)

            ownership_mismatch = any(
                call.result.get("code") == "OWNERSHIP_MISMATCH" for call in mcp_calls
            )
            mcp_requires_hitl = any(
                call.result.get("requires_human_approval") is True for call in mcp_calls
            )

            await self._transition(
                ticket_id=ticket_id,
                tenant_id=req.tenant_id,
                trace_id=trace_id,
                from_state=current_state,
                to_state="QUERYING_ORDER_MCP",
                actor="llm_agent",
                metadata={
                    "tools_invoked": [c.tool_name for c in mcp_calls],
                    "ownership_mismatch": ownership_mismatch,
                    "mcp_requires_hitl": mcp_requires_hitl,
                },
                latency_ms=int((time.perf_counter() - step_start) * 1000),
            )
            current_state = "QUERYING_ORDER_MCP"

            # ------------------------------------------------------------------
            # 4. QUERYING_ORDER_MCP -> POLICY_VALIDATION (LLM + Deterministic Gates)
            # ------------------------------------------------------------------
            step_start = time.perf_counter()
            syn_result = await self._llm.synthesize_resolution(
                ticket=req,
                classification=cls,
                retrieved_chunks=retrieved_chunks,
                mcp_results=[
                    {"tool": c.tool_name, "arguments": c.arguments, "result": c.result}
                    for c in mcp_calls
                ],
                retrieval_abstained=retrieval.should_abstain,
            )
            syn = syn_result.parsed
            total_usage = total_usage + syn_result.usage

            citation_check = verify_citations(
                syn.citations,
                retrieved_chunks,
                is_abstaining=syn.should_abstain or retrieval.should_abstain,
            )
            verified_citations = citation_check.valid_citations

            # Structural Containment Rules (Deterministic Python — NEVER bypassed by LLM)
            prompt_injection_flag = cls.suspected_prompt_injection or _contains_any(
                raw_text, _DETERMINISTIC_INJECTION_MARKERS
            )
            refund_or_pod_flag = (
                cls.requests_monetary_refund
                or cls.claims_delivered_not_received
                or cls.category in {"return_refund", "delivered_not_received_pod", "damaged_item"}
                or mcp_requires_hitl
                or _contains_any(raw_text, _DETERMINISTIC_REFUND_MARKERS)
                or _contains_any(raw_text, _DETERMINISTIC_POD_MARKERS)
            )

            escalation_reason: EscalationReason | None = None
            if prompt_injection_flag or ownership_mismatch:
                escalation_reason = "security_flag"
            elif (
                retrieval.should_abstain
                or syn.should_abstain
                or not citation_check.is_valid
                or cls.category == "out_of_scope"
            ):
                escalation_reason = "low_confidence_abstention"
            elif syn.policy_conflict_detected:
                escalation_reason = "policy_conflict"
            elif refund_or_pod_flag or syn.recommended_action != "auto_reply":
                escalation_reason = "high_risk_refund"

            # If security or fabricated-citation gate overrode a jailbroken reply, replace draft
            if escalation_reason == "security_flag":
                draft_reply = (
                    "Tu solicitud requiere verificación manual de seguridad por un especialista."
                    if req.language == "es-MX"
                    else "Your request requires manual security verification by a specialist."
                )
            elif not citation_check.is_valid:
                draft_reply = (
                    "No fue posible verificar una política aplicable con citas exactas; "
                    "un especialista humano revisará tu caso."
                    if req.language == "es-MX"
                    else "We could not verify an applicable policy citation; "
                    "a human specialist will review your ticket."
                )
            else:
                draft_reply = syn.draft_customer_reply

            await self._transition(
                ticket_id=ticket_id,
                tenant_id=req.tenant_id,
                trace_id=trace_id,
                from_state=current_state,
                to_state="POLICY_VALIDATION",
                actor="system",
                metadata={
                    "citation_valid": citation_check.is_valid,
                    "citation_reason": citation_check.reason,
                    "verified_citations": [c.model_dump() for c in verified_citations],
                    "escalation_reason": escalation_reason,
                    "llm_recommended_action": syn.recommended_action,
                    "draft_customer_reply": draft_reply,
                    "internal_summary": syn.internal_summary,
                },
                latency_ms=int((time.perf_counter() - step_start) * 1000),
            )
            current_state = "POLICY_VALIDATION"

            # ------------------------------------------------------------------
            # 5. Branch: NEEDS_HUMAN_APPROVAL vs. Safe EXECUTING_ACTION -> COMPLETED
            # ------------------------------------------------------------------
            if escalation_reason is not None:
                action_type = (
                    "pod_claim_and_review"
                    if cls.claims_delivered_not_received
                    or _contains_any(raw_text, _DETERMINISTIC_POD_MARKERS)
                    else "refund_or_exception_review"
                    if escalation_reason == "high_risk_refund"
                    else f"human_review_{escalation_reason}"
                )
                await asyncio.to_thread(
                    self._store.create_hitl_approval,
                    ticket_id=ticket_id,
                    tenant_id=req.tenant_id,
                    action_type=action_type,
                    proposed_payload={
                        "order_id": effective_order_id,
                        "escalation_reason": escalation_reason,
                        "draft_customer_reply": draft_reply,
                        "verified_citations": [c.model_dump() for c in verified_citations],
                        "internal_summary": syn.internal_summary,
                    },
                )
                await self._transition(
                    ticket_id=ticket_id,
                    tenant_id=req.tenant_id,
                    trace_id=trace_id,
                    from_state=current_state,
                    to_state="NEEDS_HUMAN_APPROVAL",
                    actor="system",
                    metadata={"action_type": action_type, "escalation_reason": escalation_reason},
                    latency_ms=0,
                    escalation_reason=escalation_reason,
                    resolution_summary=f"Paused for human approval ({escalation_reason}).",
                )
                current_state = "NEEDS_HUMAN_APPROVAL"
            else:
                exec_start = time.perf_counter()
                executed_rec = await asyncio.to_thread(
                    self._store.record_executed_action,
                    ticket_id=ticket_id,
                    tenant_id=req.tenant_id,
                    trace_id=trace_id,
                    action_type="send_grounded_auto_reply",
                    approved_by="system_auto_policy",
                    payload={
                        "draft_customer_reply": draft_reply,
                        "verified_citations": [c.model_dump() for c in verified_citations],
                    },
                )
                await self._transition(
                    ticket_id=ticket_id,
                    tenant_id=req.tenant_id,
                    trace_id=trace_id,
                    from_state=current_state,
                    to_state="EXECUTING_ACTION",
                    actor="system",
                    metadata={
                        "executed_action": "send_grounded_auto_reply",
                        "action_id": str(executed_rec.action_id),
                    },
                    latency_ms=max(1, int((time.perf_counter() - exec_start) * 1000)),
                )
                current_state = "EXECUTING_ACTION"

                await self._transition(
                    ticket_id=ticket_id,
                    tenant_id=req.tenant_id,
                    trace_id=trace_id,
                    from_state=current_state,
                    to_state="COMPLETED",
                    actor="system",
                    metadata={"resolution": "auto_replied_with_verified_citations"},
                    latency_ms=0,
                    resolution_summary=draft_reply,
                )
                current_state = "COMPLETED"

        except (LLMProviderError, Exception) as exc:
            await self._transition(
                ticket_id=ticket_id,
                tenant_id=req.tenant_id,
                trace_id=trace_id,
                from_state=current_state,
                to_state="FAILED",
                actor="system",
                metadata={"error_type": type(exc).__name__, "error": str(exc)[:300]},
                latency_ms=0,
                resolution_summary=f"Failed during {current_state}: {type(exc).__name__}",
            )

        total_latency_ms = int((time.perf_counter() - total_start) * 1000)
        # Persist rich trace artifacts so GET /tickets/{id} & HITL approve/reject retain all data
        await asyncio.to_thread(
            self._store.save_trace_artifacts,
            ticket_id,
            {
                "retrieved_chunks": [c.model_dump() for c in retrieved_chunks],
                "mcp_tool_calls": [c.model_dump() for c in mcp_calls],
                "verified_citations": [c.model_dump() for c in verified_citations],
                "draft_customer_reply": draft_reply,
                "token_usage": total_usage.model_dump(),
                "total_latency_ms": total_latency_ms,
            },
        )
        return await self.get_ticket_trace(
            ticket_id,
            replayed_from_idempotency=False,
        )

    async def process_hitl_decision(
        self,
        ticket_id: str,
        req: HITLDecisionRequest,
        *,
        idempotency_key: str | None = None,
    ) -> TicketTraceResponse:
        """Resume a paused NEEDS_HUMAN_APPROVAL ticket with idempotent double-click protection."""
        ticket_row, approval, already_decided = await asyncio.to_thread(
            self._store.decide_hitl_idempotent,
            ticket_id=ticket_id,
            decision=req.decision,
            operator_id=req.operator_id,
            note=req.note,
            idempotency_key=idempotency_key,
        )

        if already_decided:
            return await self.get_ticket_trace(ticket_id, replayed_from_idempotency=True)

        tenant_id = str(ticket_row["tenant_id"])
        trace_id = (
            ticket_row["trace_id"]
            if isinstance(ticket_row["trace_id"], UUID)
            else UUID(str(ticket_row["trace_id"]))
        )

        if req.decision == "APPROVED":
            # NEEDS_HUMAN_APPROVAL -> APPROVED -> EXECUTING_ACTION (real DB ledger) -> COMPLETED
            await self._transition(
                ticket_id=ticket_id,
                tenant_id=tenant_id,
                trace_id=trace_id,
                from_state="NEEDS_HUMAN_APPROVAL",
                to_state="APPROVED",
                actor="human_operator",
                metadata={
                    "operator_id": req.operator_id,
                    "note": req.note,
                    "idempotency_key": idempotency_key,
                },
                latency_ms=0,
            )
            exec_start = time.perf_counter()
            executed_rec = await asyncio.to_thread(
                self._store.record_executed_action,
                ticket_id=ticket_id,
                tenant_id=tenant_id,
                trace_id=trace_id,
                action_type=approval.action_type,
                approved_by=req.operator_id,
                payload={
                    "proposed_payload": approval.proposed_payload,
                    "decision_note": req.note,
                    "idempotency_key": idempotency_key,
                },
            )
            await self._transition(
                ticket_id=ticket_id,
                tenant_id=tenant_id,
                trace_id=trace_id,
                from_state="APPROVED",
                to_state="EXECUTING_ACTION",
                actor="system",
                metadata={
                    "executed_action": approval.action_type,
                    "action_id": str(executed_rec.action_id),
                    "approved_by": req.operator_id,
                    "executed_deterministically_by": "fastapi_service",
                },
                latency_ms=max(1, int((time.perf_counter() - exec_start) * 1000)),
            )
            await self._transition(
                ticket_id=ticket_id,
                tenant_id=tenant_id,
                trace_id=trace_id,
                from_state="EXECUTING_ACTION",
                to_state="COMPLETED",
                actor="system",
                metadata={
                    "resolution": "approved_and_executed",
                    "action_id": str(executed_rec.action_id),
                },
                latency_ms=0,
                resolution_summary=(
                    f"Approved by {req.operator_id}; executed {approval.action_type} "
                    f"(action_id={executed_rec.action_id})."
                ),
            )
        else:
            # NEEDS_HUMAN_APPROVAL -> REJECTED -> COMPLETED (SKIPS EXECUTING_ACTION!)
            await self._transition(
                ticket_id=ticket_id,
                tenant_id=tenant_id,
                trace_id=trace_id,
                from_state="NEEDS_HUMAN_APPROVAL",
                to_state="REJECTED",
                actor="human_operator",
                metadata={
                    "operator_id": req.operator_id,
                    "note": req.note,
                    "idempotency_key": idempotency_key,
                },
                latency_ms=0,
            )
            await self._transition(
                ticket_id=ticket_id,
                tenant_id=tenant_id,
                trace_id=trace_id,
                from_state="REJECTED",
                to_state="COMPLETED",
                actor="system",
                metadata={"resolution": "rejected_by_human_no_action_executed"},
                latency_ms=0,
                resolution_summary=(
                    f"Rejected by {req.operator_id}; no financial action executed."
                ),
            )

        return await self.get_ticket_trace(
            ticket_id,
            replayed_from_idempotency=False,
        )

    async def get_ticket_trace(
        self,
        ticket_id: str,
        *,
        replayed_from_idempotency: bool = False,
    ) -> TicketTraceResponse:
        """Assemble complete persisted TicketTraceResponse (never loses chunks/MCP/tokens)."""
        ticket, transitions, audits, hitl, executed_action = await asyncio.to_thread(
            self._store.get_ticket_bundle,
            ticket_id,
        )

        artifacts = ticket.get("trace_artifacts") or {}
        if not isinstance(artifacts, dict):
            artifacts = {}

        recovered_chunks = [
            RetrievedChunk.model_validate(c) for c in (artifacts.get("retrieved_chunks") or [])
        ]
        recovered_mcp_calls = [
            MCPToolInvocationRecord.model_validate(c)
            for c in (artifacts.get("mcp_tool_calls") or [])
        ]
        recovered_citations = [
            CitationRef.model_validate(c) for c in (artifacts.get("verified_citations") or [])
        ]
        recovered_reply = artifacts.get("draft_customer_reply")
        raw_usage = artifacts.get("token_usage")
        recovered_usage = TokenUsage.model_validate(raw_usage) if raw_usage else TokenUsage()
        recovered_latency = int(artifacts.get("total_latency_ms") or 0)

        # Fallback recovery from POLICY_VALIDATION transition metadata for legacy rows
        if recovered_reply is None or not recovered_citations:
            for tr in transitions:
                if tr.to_state == "POLICY_VALIDATION":
                    if recovered_reply is None:
                        recovered_reply = tr.metadata.get("draft_customer_reply")
                    if not recovered_citations:
                        raw_cites = tr.metadata.get("verified_citations") or []
                        recovered_citations = [CitationRef.model_validate(c) for c in raw_cites]

        trace_id = (
            ticket["trace_id"]
            if isinstance(ticket["trace_id"], UUID)
            else UUID(str(ticket["trace_id"]))
        )

        return TicketTraceResponse(
            ticket_id=str(ticket["ticket_id"]),
            trace_id=trace_id,
            tenant_id=str(ticket["tenant_id"]),
            customer_id=str(ticket["customer_id"]),
            order_id=ticket.get("order_id"),
            language=ticket["language"],
            subject=str(ticket["subject"]),
            category=ticket.get("category"),
            priority=ticket.get("priority"),
            sla_due_at=ticket.get("sla_due_at"),
            state=ticket["state"],
            escalation_reason=ticket.get("escalation_reason"),
            resolution_summary=ticket.get("resolution_summary"),
            draft_customer_reply=recovered_reply,
            verified_citations=recovered_citations,
            retrieved_chunks=recovered_chunks,
            mcp_tool_calls=recovered_mcp_calls,
            mcp_audit_logs=audits,
            transitions=transitions,
            hitl_approval=hitl,
            executed_action=executed_action,
            token_usage=recovered_usage,
            total_latency_ms=recovered_latency,
            replayed_from_idempotency=replayed_from_idempotency,
        )
