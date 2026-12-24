"""FastAPI Orchestrator mounting SafePG-MCP internally in a single container.

Exposes:
  - GET  /health
  - POST /api/v1/tickets                 (Idempotency-Key + IP/daily Live rate guardrails)
  - GET  /api/v1/tickets/{ticket_id}     (Full auditable trace: transitions + MCP audit + HITL)
  - GET  /api/v1/hitl/pending            (Pending human approvals queue)
  - POST /api/v1/hitl/{ticket_id}/decision (Second Idempotency-Key for Approve / Reject)
"""

from __future__ import annotations

import asyncio
import os
import time
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware

from backend.llm import GeminiLLMProvider, LLMProvider
from backend.mcp_client import SignedMCPClient
from backend.rag.embeddings import EmbeddingProvider, GeminiEmbeddingProvider
from backend.rag.ingest import DEFAULT_CACHE_PATH
from backend.rag.retriever import PolicyRetriever
from backend.schemas import (
    HITLApprovalRecord,
    HITLDecisionRequest,
    TicketCreateRequest,
    TicketTraceResponse,
)
from backend.state_machine import SupportTriageOrchestrator
from backend.store import CustomerNotFoundError, HITLConflictError, TicketNotFoundError, TicketStore
from mcp_server.config import SafePGSettings
from mcp_server.db import SafePGDatabase
from mcp_server.server import create_mcp_http_app


class LiveRateLimiter:
    """In-memory per-IP hourly limit + global daily cap to protect $0 free-tier API quotas."""

    def __init__(self, *, per_ip_per_hour: int = 5, daily_global_cap: int = 50) -> None:
        self._per_ip_per_hour = per_ip_per_hour
        self._daily_global_cap = daily_global_cap
        self._ip_hits: dict[str, deque[float]] = defaultdict(deque)
        self._day_key: str = datetime.now(UTC).strftime("%Y-%m-%d")
        self._day_count: int = 0

    def check_and_consume(self, client_ip: str) -> None:
        now = time.time()
        today = datetime.now(UTC).strftime("%Y-%m-%d")
        if today != self._day_key:
            self._day_key = today
            self._day_count = 0

        if self._day_count >= self._daily_global_cap:
            raise HTTPException(
                status_code=429,
                detail="Global daily Live demo quota reached. Use Replay Mode or try tomorrow.",
            )

        bucket = self._ip_hits[client_ip]
        cutoff = now - 3600.0
        while bucket and bucket[0] < cutoff:
            bucket.popleft()

        if len(bucket) >= self._per_ip_per_hour:
            raise HTTPException(
                status_code=429,
                detail="Per-IP hourly Live rate limit reached. Try Replay Mode or wait.",
            )

        bucket.append(now)
        self._day_count += 1


def create_api_app(
    *,
    admin_dsn: str | None = None,
    mcp_settings: SafePGSettings | None = None,
    llm_provider: LLMProvider | None = None,
    embedding_provider: EmbeddingProvider | None = None,
    enable_rate_limit: bool = True,
    retriever_min_vector_score: float = 0.64,
    retriever_min_fts_score: float = 2.50,
) -> FastAPI:
    """Application factory wiring FastAPI, State Machine, Hybrid RAG, and mounted SafePG-MCP."""
    load_dotenv()

    dsn = admin_dsn or os.environ.get(
        "DATABASE_ADMIN_URL",
        "postgresql://postgres:postgres@localhost:5432/resolveguard",
    )
    cfg = mcp_settings or SafePGSettings()
    mcp_db = SafePGDatabase(cfg)
    mcp_http_app = create_mcp_http_app(settings=cfg, db=mcp_db, path="/mcp")

    embedder = embedding_provider or GeminiEmbeddingProvider(cache_path=DEFAULT_CACHE_PATH)
    llm = llm_provider or GeminiLLMProvider()
    store = TicketStore(dsn)
    retriever = PolicyRetriever(
        dsn=dsn,
        embedder=embedder,
        min_vector_score=retriever_min_vector_score,
        min_fts_score=retriever_min_fts_score,
    )
    mcp_client = SignedMCPClient(
        hmac_secret=cfg.mcp_internal_hmac_secret,
        mcp_asgi_app=mcp_http_app,
        mcp_path="/mcp",
        max_tool_calls=3,
    )
    orchestrator = SupportTriageOrchestrator(
        store=store,
        retriever=retriever,
        mcp_client=mcp_client,
        llm=llm,
    )

    rate_limiter = (
        LiveRateLimiter(
            per_ip_per_hour=int(os.environ.get("LIVE_RATE_LIMIT_PER_IP_HOUR", "5")),
            daily_global_cap=int(os.environ.get("LIVE_DAILY_GLOBAL_CAP", "50")),
        )
        if enable_rate_limit
        else None
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        store.open()
        retriever.open()
        try:
            async with mcp_http_app.router.lifespan_context(mcp_http_app):
                yield
        finally:
            retriever.close()
            store.close()

    app = FastAPI(
        title="ResolveGuard API",
        description="Bilingual E-Commerce Support Triage & Safe-Data MCP Platform",
        version="0.3.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Mount SafePG-MCP inside the exact same single container (protected by HMAC middleware)
    app.mount("/internal", mcp_http_app)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "resolveguard-api"}

    @app.post("/api/v1/tickets", response_model=TicketTraceResponse, status_code=201)
    async def create_ticket(
        payload: TicketCreateRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> TicketTraceResponse:
        if rate_limiter is not None:
            client_ip = request.client.host if request.client else "unknown"
            rate_limiter.check_and_consume(client_ip)
        try:
            return await orchestrator.process_ticket(payload, idempotency_key=idempotency_key)
        except CustomerNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/v1/tickets/{ticket_id}", response_model=TicketTraceResponse)
    async def get_ticket(ticket_id: str) -> TicketTraceResponse:
        try:
            return await orchestrator.get_ticket_trace(ticket_id)
        except TicketNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/v1/hitl/pending", response_model=list[HITLApprovalRecord])
    async def list_pending_hitl(
        tenant_id: str | None = Query(default=None),
    ) -> list[HITLApprovalRecord]:
        return await asyncio.to_thread(store.list_pending_hitl, tenant_id)

    @app.post("/api/v1/hitl/{ticket_id}/decision", response_model=TicketTraceResponse)
    async def decide_hitl(
        ticket_id: str,
        payload: HITLDecisionRequest,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> TicketTraceResponse:
        try:
            return await orchestrator.process_hitl_decision(
                ticket_id,
                payload,
                idempotency_key=idempotency_key,
            )
        except TicketNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except HITLConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    return app


def create_app() -> FastAPI:
    """Uvicorn factory entry point: `uvicorn backend.app:create_app --factory --port 8000`."""
    return create_api_app()
