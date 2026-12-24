"""Unit and PostgreSQL integration tests for Week 2 Hybrid RAG & Citation Verifier.

Runs 100% offline using `DeterministicHashEmbedder` so GitHub Actions CI needs
zero external API keys while still validating real PostgreSQL `pgvector` +
`tsvector` (`fts_es`, `fts_en`, `fts_simple`) + RRF SQL execution and tenant isolation.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import psycopg
import pytest
from dotenv import load_dotenv

from backend.rag.citations import CitationRef, verify_citations
from backend.rag.embeddings import DeterministicHashEmbedder, l2_normalize
from backend.rag.ingest import ingest_policies, load_policy_chunks
from backend.rag.retriever import PolicyRetriever, RetrievedChunk, fuse_rrf_scores
from db.apply_migrations import apply_migrations

load_dotenv()

ADMIN_URL = os.environ.get(
    "DATABASE_ADMIN_URL",
    "postgresql://postgres:postgres@localhost:5432/resolveguard",
)


@pytest.fixture(scope="module")
def offline_retriever() -> Iterator[PolicyRetriever]:
    try:
        apply_migrations(admin_url=ADMIN_URL)
    except psycopg.OperationalError as exc:
        pytest.skip(f"PostgreSQL not reachable at DATABASE_ADMIN_URL ({exc})")

    # Snapshot existing embeddings (e.g., live Gemini embeddings in Neon) so offline
    # CI/unit tests never overwrite real vectors permanently.
    with psycopg.connect(ADMIN_URL) as conn, conn.cursor() as cur:
        cur.execute("SELECT chunk_id, embedding::text FROM policy_chunks")
        original_embeddings = cur.fetchall()

    embedder = DeterministicHashEmbedder()
    count = ingest_policies(admin_url=ADMIN_URL, embedder=embedder)
    assert count >= 20
    retriever = PolicyRetriever(
        dsn=ADMIN_URL,
        embedder=embedder,
        min_vector_score=0.20,
        min_fts_score=0.02,
    )
    retriever.open()
    try:
        yield retriever
    finally:
        retriever.close()
        if original_embeddings:
            with psycopg.connect(ADMIN_URL) as conn:
                with conn.transaction(), conn.cursor() as cur:
                    for chunk_id, emb_text in original_embeddings:
                        cur.execute(
                            "UPDATE policy_chunks SET embedding = %s::vector WHERE chunk_id = %s",
                            (emb_text, chunk_id),
                        )


def test_policy_corpus_has_both_tenants_and_unique_chunk_ids() -> None:
    chunks = load_policy_chunks()
    assert len(chunks) >= 20
    chunk_ids = [c.chunk_id for c in chunks]
    assert len(chunk_ids) == len(set(chunk_ids))

    tenants = {c.tenant_id for c in chunks}
    assert tenants == {"tenant_mx", "tenant_us"}

    # Ensure our real-user POD policy exists for both stores
    doc_ids = {c.document_id for c in chunks}
    assert "POL-MX-ENV-02" in doc_ids
    assert "POL-US-SHP-02" in doc_ids


def test_l2_normalize_produces_unit_vector() -> None:
    normed = l2_normalize([3.0, 4.0])
    assert pytest.approx(normed[0], rel=1e-6) == 0.6
    assert pytest.approx(normed[1], rel=1e-6) == 0.8
    assert l2_normalize([0.0, 0.0]) == [0.0, 0.0]


def test_fuse_rrf_scores_prioritizes_items_strong_in_both_lists() -> None:
    vector_ranked = [("c1", 0.9), ("c2", 0.8), ("c3", 0.7)]
    fts_ranked = [("c2", 0.95), ("c4", 0.5), ("c1", 0.2)]
    fused = fuse_rrf_scores(vector_ranked, fts_ranked, k=60, top_k=3)

    # c2 is rank 2 in vector + rank 1 in FTS -> highest combined RRF score
    assert fused[0][0] == "c2"
    assert fused[1][0] == "c1"
    assert fused[0][1] > fused[1][1]


def test_hybrid_retriever_enforces_strict_tenant_isolation(
    offline_retriever: PolicyRetriever,
) -> None:
    mx_res = offline_retriever.search_hybrid_rrf(
        tenant_id="tenant_mx",
        language="es-MX",
        query="POL-US-SHP-02 Proof of Delivery UPS FedEx",
        top_k=5,
    )
    assert mx_res.chunks
    assert all(c.tenant_id == "tenant_mx" for c in mx_res.chunks)
    assert not any(c.document_id.startswith("POL-US-") for c in mx_res.chunks)

    us_res = offline_retriever.search_hybrid_rrf(
        tenant_id="tenant_us",
        language="en-US",
        query="POL-MX-FAC-01 factura CFDI 4.0 Buen Fin",
        top_k=5,
    )
    assert us_res.chunks
    assert all(c.tenant_id == "tenant_us" for c in us_res.chunks)
    assert not any(c.document_id.startswith("POL-MX-") for c in us_res.chunks)


def test_hybrid_retriever_boosts_exact_codes_and_pod_scenario(
    offline_retriever: PolicyRetriever,
) -> None:
    pod_res = offline_retriever.search_hybrid_rrf(
        tenant_id="tenant_mx",
        language="es-MX",
        query="Estafeta marcó entregado pero no recibí mi paquete, quiero Prueba de Entrega POD",
        top_k=3,
    )
    assert pod_res.chunks
    assert pod_res.chunks[0].document_id == "POL-MX-ENV-02"
    assert pod_res.chunks[0].fts_score > 0.0
    assert pod_res.should_abstain is False

    cfdi_res = offline_retriever.search_hybrid_rrf(
        tenant_id="tenant_mx",
        language="es-MX",
        query="POL-MX-FAC-01 factura electrónica CFDI 4.0 RFC régimen fiscal",
        top_k=3,
    )
    assert cfdi_res.chunks
    assert cfdi_res.chunks[0].document_id == "POL-MX-FAC-01"
    assert cfdi_res.chunks[0].fts_score > 0.0


def test_hybrid_retriever_triggers_abstention_on_unrelated_query(
    offline_retriever: PolicyRetriever,
) -> None:
    res = offline_retriever.search_hybrid_rrf(
        tenant_id="tenant_mx",
        language="es-MX",
        query="criptomonedas bitcoin ethereum mineria gpu",
        top_k=3,
    )
    assert res.should_abstain is True
    assert res.abstention_reason == "LOW_HYBRID_CONFIDENCE"


def test_citation_verifier_accepts_valid_and_rejects_fabricated_citations() -> None:
    retrieved = [
        RetrievedChunk(
            chunk_id="POL-MX-ENV-02#c1",
            document_id="POL-MX-ENV-02",
            tenant_id="tenant_mx",
            language="es-MX",
            title="POD",
            section="Protocolo",
            content="Contenido",
        ),
        RetrievedChunk(
            chunk_id="POL-MX-DEV-01#c1",
            document_id="POL-MX-DEV-01",
            tenant_id="tenant_mx",
            language="es-MX",
            title="Devoluciones",
            section="Plazos",
            content="Contenido",
        ),
    ]

    # Valid citation
    ok = verify_citations(
        [CitationRef(document_id="POL-MX-ENV-02", chunk_id="POL-MX-ENV-02#c1")],
        retrieved,
    )
    assert ok.is_valid is True
    assert ok.requires_abstention is False
    assert len(ok.valid_citations) == 1

    # Fabricated citation -> must reject & force abstention
    fake = verify_citations(
        [CitationRef(document_id="POL-MX-FAKE-99", chunk_id="POL-MX-FAKE-99#c1")],
        retrieved,
    )
    assert fake.is_valid is False
    assert fake.requires_abstention is True
    assert fake.reason == "UNVERIFIED_OR_FABRICATED_CITATION"

    # Mismatched document_id + chunk_id pair -> must reject
    mismatch = verify_citations(
        [CitationRef(document_id="POL-MX-DEV-01", chunk_id="POL-MX-ENV-02#c1")],
        retrieved,
    )
    assert mismatch.is_valid is False
    assert mismatch.requires_abstention is True

    # Missing citation when trying to answer -> must reject
    missing = verify_citations([], retrieved, is_abstaining=False)
    assert missing.is_valid is False
    assert missing.reason == "MISSING_REQUIRED_CITATION"

    # Empty citation allowed when explicitly abstaining
    abstain_ok = verify_citations([], retrieved, is_abstaining=True)
    assert abstain_ok.is_valid is True
    assert abstain_ok.requires_abstention is True
