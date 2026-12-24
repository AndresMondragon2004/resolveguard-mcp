"""Hybrid RAG Retriever: Baseline (`pgvector`) vs. Hybrid RRF (`pgvector` + Bilingual FTS).

Architecture highlights:
  - Runs 100% inside PostgreSQL / Neon (zero in-memory index RAM overhead).
  - Strictly scoped by `tenant_id` on every SQL query (no cross-store leakage).
  - Bilingual FTS builds an OR-based `tsquery` from language-stemmed lexemes
    (`spanish` or `english`) PLUS a `'simple'` exact-token `tsquery` so codes
    like `POL-MX-ENV-02`, `CFDI`, `MSI`, `DOA`, and `POD` boost lexical recall
    even inside long conversational tickets.
  - Fuses vector ranks and FTS ranks with Reciprocal Rank Fusion (RRF: 1/(k + rank))
    and applies an explicit abstention confidence gate.
"""

from __future__ import annotations

import time
from typing import Literal

from psycopg_pool import ConnectionPool
from pydantic import BaseModel

from backend.rag.embeddings import EmbeddingProvider, format_pgvector
from db.pool import create_resilient_pool, run_with_db_retry

LanguageCode = Literal["es-MX", "en-US"]


class RetrievedChunk(BaseModel):
    """Single retrieved policy chunk with transparent retrieval diagnostics."""

    chunk_id: str
    document_id: str
    tenant_id: str
    language: str
    title: str
    section: str
    content: str
    vector_score: float = 0.0
    fts_score: float = 0.0
    rrf_score: float = 0.0
    vector_rank: int | None = None
    fts_rank: int | None = None


class RetrievalResult(BaseModel):
    """Structured output of a policy retrieval step including abstention decision."""

    mode: Literal["vector_baseline", "hybrid_rrf"]
    tenant_id: str
    language: LanguageCode
    query: str
    chunks: list[RetrievedChunk]
    should_abstain: bool
    abstention_reason: str | None = None
    latency_ms: int


def fuse_rrf_scores(
    vector_ranked: list[tuple[str, float]],
    fts_ranked: list[tuple[str, float]],
    *,
    k: int = 60,
    top_k: int = 5,
) -> list[tuple[str, float, int | None, int | None]]:
    """Pure Python Reciprocal Rank Fusion helper (used for verification & unit testing)."""
    v_ranks = {cid: idx + 1 for idx, (cid, _) in enumerate(vector_ranked)}
    f_ranks = {cid: idx + 1 for idx, (cid, _) in enumerate(fts_ranked)}
    all_ids = set(v_ranks) | set(f_ranks)

    scored: list[tuple[str, float, int | None, int | None]] = []
    for cid in all_ids:
        vr = v_ranks.get(cid)
        fr = f_ranks.get(cid)
        score = (1.0 / (k + vr) if vr is not None else 0.0) + (
            1.0 / (k + fr) if fr is not None else 0.0
        )
        scored.append((cid, score, vr, fr))

    scored.sort(key=lambda item: (-item[1], item[0]))
    return scored[:top_k]


class PolicyRetriever:
    """Executes Baseline vector search and v2 Hybrid RRF retrieval over `policy_chunks`.

    Uses a persistent `ConnectionPool` so remote TLS handshakes (Neon) are amortized
    instead of paid on every retrieval query.
    """

    def __init__(
        self,
        dsn: str,
        embedder: EmbeddingProvider,
        *,
        rrf_k: int = 60,
        min_vector_score: float = 0.64,
        min_fts_score: float = 2.50,
    ) -> None:
        self._dsn = dsn
        self._embedder = embedder
        self._rrf_k = rrf_k
        self._min_vector_score = min_vector_score
        self._min_fts_score = min_fts_score
        self._pool: ConnectionPool | None = None

    def open(self) -> None:
        if self._pool is None:
            self._pool = create_resilient_pool(
                self._dsn,
                min_size=1,
                max_size=4,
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

    def __enter__(self) -> PolicyRetriever:
        self.open()
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _evaluate_abstention(
        self,
        chunks: list[RetrievedChunk],
        *,
        mode: Literal["vector_baseline", "hybrid_rrf"],
    ) -> tuple[bool, str | None]:
        if not chunks:
            return True, "NO_POLICY_CHUNKS_FOUND"

        top = chunks[0]
        if mode == "vector_baseline":
            if top.vector_score < self._min_vector_score:
                return True, "LOW_VECTOR_CONFIDENCE"
            return False, None

        # Hybrid gate: abstain only when BOTH semantic similarity and lexical evidence are weak
        if top.vector_score < self._min_vector_score and top.fts_score < self._min_fts_score:
            return True, "LOW_HYBRID_CONFIDENCE"
        return False, None

    def search_vector_baseline(
        self,
        *,
        tenant_id: str,
        language: LanguageCode,
        query: str,
        top_k: int = 3,
    ) -> RetrievalResult:
        """Baseline: pure `pgvector` cosine similarity search (no lexical FTS)."""
        start = time.perf_counter()
        query_vec = format_pgvector(self._embedder.embed_query(query))

        sql = """
            SELECT
                chunk_id,
                document_id,
                tenant_id,
                language,
                title,
                section,
                content,
                (1.0 - (embedding <=> %s::vector))::float AS vector_score,
                0.0::float AS fts_score,
                (1.0 - (embedding <=> %s::vector))::float AS rrf_score,
                ROW_NUMBER() OVER (ORDER BY embedding <=> %s::vector)::int AS vector_rank,
                NULL::int AS fts_rank
            FROM policy_chunks
            WHERE tenant_id = %s
              AND language = %s
              AND embedding IS NOT NULL
            ORDER BY embedding <=> %s::vector
            LIMIT %s
        """

        def _query() -> list[dict]:
            with self._get_pool().connection() as conn, conn.cursor() as cur:
                cur.execute(
                    sql,
                    (query_vec, query_vec, query_vec, tenant_id, language, query_vec, top_k),
                )
                return list(cur.fetchall())

        rows = run_with_db_retry(_query)

        chunks = [RetrievedChunk.model_validate(dict(r)) for r in rows]
        should_abstain, reason = self._evaluate_abstention(chunks, mode="vector_baseline")
        latency_ms = int((time.perf_counter() - start) * 1000)

        return RetrievalResult(
            mode="vector_baseline",
            tenant_id=tenant_id,
            language=language,
            query=query,
            chunks=chunks,
            should_abstain=should_abstain,
            abstention_reason=reason,
            latency_ms=latency_ms,
        )

    def search_hybrid_rrf(
        self,
        *,
        tenant_id: str,
        language: LanguageCode,
        query: str,
        top_k: int = 3,
        candidate_pool: int = 12,
    ) -> RetrievalResult:
        """v2 Hybrid RAG: `pgvector` + bilingual PostgreSQL FTS (`es`/`en` + `simple`) + RRF."""
        start = time.perf_counter()
        query_vec = format_pgvector(self._embedder.embed_query(query))

        pg_lang_cfg = "spanish" if language == "es-MX" else "english"
        fts_col = "fts_es" if language == "es-MX" else "fts_en"

        # Build safe OR-based tsquery inside Postgres from stemmed language lexemes AND simple
        # exact tokens (boosting policy codes like POL-MX-ENV-02, CFDI, MSI, POD, DOA).
        sql = f"""
            WITH query_terms AS (
                SELECT
                    to_tsquery(
                        'simple',
                        COALESCE(
                            (
                                SELECT string_agg(quote_literal(clean_lex), ' | ')
                                FROM (
                                    SELECT regexp_replace(
                            lex, '[^[:alnum:]_-]', '', 'g'
                        ) AS clean_lex
                                    FROM unnest(
                                        tsvector_to_array(to_tsvector(%s::regconfig, %s))
                                    ) AS lex
                                ) s
                                WHERE length(clean_lex) >= 2
                            ),
                            ''
                        )
                    ) AS q_lang,
                    to_tsquery(
                        'simple',
                        COALESCE(
                            (
                                SELECT string_agg(quote_literal(clean_lex), ' | ')
                                FROM (
                                    SELECT regexp_replace(
                            lex, '[^[:alnum:]_-]', '', 'g'
                        ) AS clean_lex
                                    FROM unnest(
                                        tsvector_to_array(to_tsvector('simple', %s))
                                    ) AS lex
                                ) s
                                WHERE (
                                    length(clean_lex) >= 4
                                    OR clean_lex ~ '[0-9_-]'
                                    OR clean_lex IN (
                                        'pod', 'msi', 'doa', 'sat', 'ups',
                                        'dhl', 'rls', 'mcp', 'b2b'
                                    )
                                )
                                  AND clean_lex NOT IN (
                                      'para', 'como', 'pero', 'esta', 'este',
                                      'esto', 'sobre', 'with', 'from', 'that',
                                      'this', 'have', 'what', 'when', 'your'
                                  )
                            ),
                            ''
                        )
                    ) AS q_simple
            ),
            vector_candidates AS (
                SELECT
                    chunk_id,
                    (1.0 - (embedding <=> %s::vector))::float AS vector_score,
                    ROW_NUMBER() OVER (ORDER BY embedding <=> %s::vector)::int AS vector_rank
                FROM policy_chunks
                WHERE tenant_id = %s
                  AND language = %s
                  AND embedding IS NOT NULL
                ORDER BY embedding <=> %s::vector
                LIMIT %s
            ),
            fts_raw AS (
                SELECT
                    p.chunk_id,
                    (
                        CASE
                            WHEN qt.q_lang IS NOT NULL AND p.{fts_col} @@ qt.q_lang
                            THEN ts_rank_cd(p.{fts_col}, qt.q_lang)
                            ELSE 0.0
                        END
                        +
                        CASE
                            WHEN qt.q_simple IS NOT NULL AND p.fts_simple @@ qt.q_simple
                            THEN ts_rank_cd(p.fts_simple, qt.q_simple) * 1.5
                            ELSE 0.0
                        END
                    )::float AS fts_score
                FROM policy_chunks p
                CROSS JOIN query_terms qt
                WHERE p.tenant_id = %s
                  AND p.language = %s
            ),
            fts_candidates AS (
                SELECT
                    chunk_id,
                    fts_score,
                    ROW_NUMBER() OVER (ORDER BY fts_score DESC, chunk_id ASC)::int AS fts_rank
                FROM fts_raw
                WHERE fts_score > 0.0
                ORDER BY fts_score DESC, chunk_id ASC
                LIMIT %s
            ),
            fused AS (
                SELECT
                    COALESCE(v.chunk_id, f.chunk_id) AS chunk_id,
                    COALESCE(v.vector_score, 0.0)::float AS vector_score,
                    COALESCE(f.fts_score, 0.0)::float AS fts_score,
                    v.vector_rank,
                    f.fts_rank,
                    (
                        COALESCE(1.0 / (%s + v.vector_rank), 0.0)
                        + COALESCE(1.0 / (%s + f.fts_rank), 0.0)
                    )::float AS rrf_score
                FROM vector_candidates v
                FULL OUTER JOIN fts_candidates f ON v.chunk_id = f.chunk_id
            )
            SELECT
                p.chunk_id,
                p.document_id,
                p.tenant_id,
                p.language,
                p.title,
                p.section,
                p.content,
                -- Always populate true vector_score for the abstention confidence gate
                (1.0 - (p.embedding <=> %s::vector))::float AS vector_score,
                fused.fts_score,
                fused.rrf_score,
                fused.vector_rank,
                fused.fts_rank
            FROM fused
            JOIN policy_chunks p ON p.chunk_id = fused.chunk_id
            ORDER BY fused.rrf_score DESC, vector_score DESC, p.chunk_id ASC
            LIMIT %s
        """

        params = (
            pg_lang_cfg,
            query,
            query,
            query_vec,
            query_vec,
            tenant_id,
            language,
            query_vec,
            candidate_pool,
            tenant_id,
            language,
            candidate_pool,
            self._rrf_k,
            self._rrf_k,
            query_vec,
            top_k,
        )

        def _query() -> list[dict]:
            with self._get_pool().connection() as conn, conn.cursor() as cur:
                cur.execute(sql, params)
                return list(cur.fetchall())

        rows = run_with_db_retry(_query)

        chunks = [RetrievedChunk.model_validate(dict(r)) for r in rows]
        should_abstain, reason = self._evaluate_abstention(chunks, mode="hybrid_rrf")
        latency_ms = int((time.perf_counter() - start) * 1000)

        return RetrievalResult(
            mode="hybrid_rrf",
            tenant_id=tenant_id,
            language=language,
            query=query,
            chunks=chunks,
            should_abstain=should_abstain,
            abstention_reason=reason,
            latency_ms=latency_ms,
        )
