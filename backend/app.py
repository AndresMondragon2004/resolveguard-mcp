"""FastAPI Orchestrator invoking SafePG-MCP strictly in-process (zero public MCP mount).

Security controls:
  - Operator authentication (`X-Operator-Api-Key` or `Authorization: Bearer <key>`,
    verified via `hmac.compare_digest`) required on `GET /api/v1/hitl/pending` and
    `POST /api/v1/hitl/{ticket_id}/decision` (401 missing / 403 invalid).
  - Fail-closed startup in production if `MCP_INTERNAL_HMAC_SECRET` or
    `OPERATOR_API_KEY` is missing, weak, or uses a placeholder prefix.
  - Restricted CORS via `CORS_ALLOWED_ORIGINS` env var (never `*`).
  - `SafePG-MCP` is NOT mounted on a public FastAPI path; FastAPI invokes it
    in-process over ASGI Streamable HTTP with signed HMAC context headers.
  - Reverse-proxy-aware `LiveRateLimiter` with stale-IP eviction and pre-check
    of `Idempotency-Key` so duplicate retries do not burn rate-limit quota.
  - Enforces configurable `MAX_TICKET_CHARS` env var cleanly (HTTP 422).
"""

from __future__ import annotations

import asyncio
import hmac
import os
import time
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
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

_DEFAULT_DEV_OPERATOR_KEY = "dev-operator-api-key-change-in-production"
_INSECURE_OPERATOR_PREFIXES = ("dev-", "change-me", "replace-me", "test-")


def _resolve_operator_api_key(explicit_key: str | None, *, app_env: str) -> str:
    raw = (explicit_key or os.environ.get("OPERATOR_API_KEY") or "").strip()
    is_prod = app_env == "production" or os.environ.get("RENDER") == "true"

    if not raw:
        if is_prod:
            raise ValueError(
                "Fail-closed security error: OPERATOR_API_KEY must be set in production."
            )
        return _DEFAULT_DEV_OPERATOR_KEY

    if is_prod and (
        len(raw) < 24 or any(raw.lower().startswith(p) for p in _INSECURE_OPERATOR_PREFIXES)
    ):
        raise ValueError(
            "Fail-closed security error: OPERATOR_API_KEY must be a strong non-default "
            "secret (>= 24 chars) in production."
        )
    return raw


def _parse_cors_origins(raw: str | None) -> list[str]:
    source = (
        raw
        if raw is not None
        else os.environ.get("CORS_ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    )
    origins = [item.strip().rstrip("/") for item in source.split(",") if item.strip()]
    if "*" in origins:
        raise ValueError("Wildcard '*' is disallowed in CORS_ALLOWED_ORIGINS; specify origins.")
    return origins or ["http://localhost:5173", "http://127.0.0.1:5173"]


def _extract_client_ip(request: Request, *, trust_proxy_headers: bool) -> str:
    if trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for", "").strip()
        if forwarded:
            # Leftmost address is the original client IP added by the edge proxy (e.g. Render)
            first_ip = forwarded.split(",")[0].strip()
            if first_ip:
                return first_ip
    return request.client.host if request.client else "unknown"


class LiveRateLimiter:
    """In-memory per-IP hourly limit + global daily cap with automatic stale-IP eviction."""

    def __init__(self, *, per_ip_per_hour: int = 5, daily_global_cap: int = 50) -> None:
        self._per_ip_per_hour = per_ip_per_hour
        self._daily_global_cap = daily_global_cap
        self._ip_hits: dict[str, deque[float]] = defaultdict(deque)
        self._day_key: str = datetime.now(UTC).strftime("%Y-%m-%d")
        self._day_count: int = 0
        self._last_eviction: float = time.time()

    def _evict_stale_ips(self, now: float) -> None:
        cutoff = now - 3600.0
        stale_keys: list[str] = []
        for ip, bucket in self._ip_hits.items():
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if not bucket:
                stale_keys.append(ip)
        for ip in stale_keys:
            del self._ip_hits[ip]
        self._last_eviction = now

    def check_and_consume(self, client_ip: str) -> None:
        now = time.time()
        today = datetime.now(UTC).strftime("%Y-%m-%d")
        if today != self._day_key:
            self._day_key = today
            self._day_count = 0

        if now - self._last_eviction >= 300.0 or len(self._ip_hits) > 512:
            self._evict_stale_ips(now)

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
    operator_api_key: str | None = None,
    cors_allowed_origins: str | None = None,
    trust_proxy_headers: bool | None = None,
    max_ticket_chars: int | None = None,
    enable_rate_limit: bool = True,
    rate_limit_per_ip_hour: int | None = None,
    rate_limit_daily_global_cap: int | None = None,
    retriever_min_vector_score: float = 0.64,
    retriever_min_fts_score: float = 2.50,
) -> FastAPI:
    """Application factory wiring FastAPI, State Machine, Hybrid RAG, and in-process SafePG-MCP."""
    load_dotenv()

    dsn = admin_dsn or os.environ.get(
        "DATABASE_ADMIN_URL",
        "postgresql://postgres:postgres@localhost:5432/resolveguard",
    )
    cfg = mcp_settings or SafePGSettings()
    resolved_operator_key = _resolve_operator_api_key(operator_api_key, app_env=cfg.app_env)
    allowed_origins = _parse_cors_origins(cors_allowed_origins)
    resolved_trust_proxy = (
        trust_proxy_headers
        if trust_proxy_headers is not None
        else os.environ.get("TRUST_PROXY_HEADERS", "false").lower() == "true"
    )
    resolved_max_chars = (
        max_ticket_chars
        if max_ticket_chars is not None
        else int(os.environ.get("MAX_TICKET_CHARS", "1000"))
    )

    mcp_db = SafePGDatabase(cfg)
    # SafePG-MCP is NOT mounted publicly; invoked strictly in-process via ASGITransport + HMAC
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
        max_tool_calls=cfg.max_tool_calls_per_trace,
    )
    orchestrator = SupportTriageOrchestrator(
        store=store,
        retriever=retriever,
        mcp_client=mcp_client,
        llm=llm,
    )

    rate_limiter = (
        LiveRateLimiter(
            per_ip_per_hour=(
                rate_limit_per_ip_hour
                if rate_limit_per_ip_hour is not None
                else int(os.environ.get("LIVE_RATE_LIMIT_PER_IP_HOUR", "5"))
            ),
            daily_global_cap=(
                rate_limit_daily_global_cap
                if rate_limit_daily_global_cap is not None
                else int(os.environ.get("LIVE_DAILY_GLOBAL_CAP", "50"))
            ),
        )
        if enable_rate_limit
        else None
    )

    def require_operator_auth(
        x_operator_api_key: str | None = Header(default=None, alias="X-Operator-Api-Key"),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> None:
        """Enforce operator authentication on HITL queue & decision endpoints."""
        provided: str | None = None
        if x_operator_api_key:
            provided = x_operator_api_key.strip()
        elif authorization and authorization.lower().startswith("bearer "):
            provided = authorization[7:].strip()

        if not provided:
            raise HTTPException(
                status_code=401,
                detail="Missing operator credentials (provide X-Operator-Api-Key or Bearer token).",
            )
        if not hmac.compare_digest(provided, resolved_operator_key):
            raise HTTPException(
                status_code=403,
                detail="Invalid operator API key.",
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
        version="0.6.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=[
            "Content-Type",
            "Idempotency-Key",
            "X-Operator-Api-Key",
            "Authorization",
        ],
    )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "resolveguard-api"}

    @app.post("/api/v1/tickets", response_model=TicketTraceResponse, status_code=201)
    async def create_ticket(
        payload: TicketCreateRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> TicketTraceResponse:
        if len(payload.body) > resolved_max_chars:
            raise HTTPException(
                status_code=422,
                detail=f"Ticket body exceeds MAX_TICKET_CHARS ({resolved_max_chars}).",
            )

        # Check Idempotency-Key BEFORE consuming rate-limit quota on duplicate retries
        if idempotency_key:
            existing_ticket_id = await asyncio.to_thread(
                store.find_ticket_id_by_idempotency_key,
                idempotency_key,
            )
            if existing_ticket_id is not None:
                return await orchestrator.get_ticket_trace(
                    existing_ticket_id,
                    replayed_from_idempotency=True,
                )

        if rate_limiter is not None:
            client_ip = _extract_client_ip(request, trust_proxy_headers=resolved_trust_proxy)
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

    @app.get(
        "/api/v1/hitl/pending",
        response_model=list[HITLApprovalRecord],
        dependencies=[Depends(require_operator_auth)],
    )
    async def list_pending_hitl(
        tenant_id: str | None = Query(default=None),
    ) -> list[HITLApprovalRecord]:
        return await asyncio.to_thread(store.list_pending_hitl, tenant_id)

    @app.post(
        "/api/v1/hitl/{ticket_id}/decision",
        response_model=TicketTraceResponse,
        dependencies=[Depends(require_operator_auth)],
    )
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
