"""Hybrid RAG package (pgvector + bilingual PostgreSQL FTS + RRF + Citation Verifier)."""

from backend.rag.citations import CitationRef, CitationVerificationResult, verify_citations
from backend.rag.embeddings import (
    DeterministicHashEmbedder,
    EmbeddingProvider,
    GeminiEmbeddingProvider,
    l2_normalize,
)
from backend.rag.retriever import PolicyRetriever, RetrievalResult, RetrievedChunk

__all__ = [
    "CitationRef",
    "CitationVerificationResult",
    "DeterministicHashEmbedder",
    "EmbeddingProvider",
    "GeminiEmbeddingProvider",
    "PolicyRetriever",
    "RetrievalResult",
    "RetrievedChunk",
    "l2_normalize",
    "verify_citations",
]
