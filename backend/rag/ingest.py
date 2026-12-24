"""Idempotent policy ingestion pipeline into PostgreSQL `policy_chunks` (`pgvector` + FTS).

Usage:
    python -m backend.rag.ingest
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Literal

import psycopg
from dotenv import load_dotenv
from pydantic import BaseModel

from backend.rag.embeddings import (
    EmbeddingProvider,
    GeminiEmbeddingProvider,
    format_pgvector,
)

DEFAULT_POLICIES_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "policies"
DEFAULT_CACHE_PATH = (
    Path(__file__).resolve().parent.parent.parent / "evals" / ".cache" / "embeddings_cache.json"
)


class PolicyChunkInput(BaseModel):
    """Schema for a single bilingual policy chunk JSON entry."""

    chunk_id: str
    document_id: str
    tenant_id: str
    language: Literal["es-MX", "en-US"]
    title: str
    section: str
    content: str

    def text_for_embedding(self) -> str:
        return f"[{self.document_id}] {self.title} — {self.section}\n{self.content}"


def load_policy_chunks(policies_dir: Path = DEFAULT_POLICIES_DIR) -> list[PolicyChunkInput]:
    """Load and validate all policy chunk JSON files in sorted order."""
    chunks: list[PolicyChunkInput] = []
    for json_file in sorted(policies_dir.glob("*.json")):
        raw_items = json.loads(json_file.read_text(encoding="utf-8"))
        for item in raw_items:
            chunks.append(PolicyChunkInput.model_validate(item))
    return chunks


def ingest_policies(
    *,
    admin_url: str | None = None,
    embedder: EmbeddingProvider | None = None,
    policies_dir: Path = DEFAULT_POLICIES_DIR,
) -> int:
    """Embed and idempotently upsert all policy chunks into PostgreSQL `policy_chunks`."""
    load_dotenv()
    dsn = admin_url or os.environ.get(
        "DATABASE_ADMIN_URL",
        "postgresql://postgres:postgres@localhost:5432/resolveguard",
    )
    provider = embedder or GeminiEmbeddingProvider(cache_path=DEFAULT_CACHE_PATH)

    chunks = load_policy_chunks(policies_dir)
    if not chunks:
        return 0

    texts = [c.text_for_embedding() for c in chunks]
    vectors = provider.embed_documents(texts)

    upsert_sql = """
        INSERT INTO policy_chunks (
            chunk_id,
            document_id,
            tenant_id,
            language,
            title,
            section,
            content,
            embedding
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s::vector)
        ON CONFLICT (chunk_id) DO UPDATE SET
            document_id = EXCLUDED.document_id,
            tenant_id = EXCLUDED.tenant_id,
            language = EXCLUDED.language,
            title = EXCLUDED.title,
            section = EXCLUDED.section,
            content = EXCLUDED.content,
            embedding = EXCLUDED.embedding
    """

    with psycopg.connect(dsn) as conn:
        with conn.transaction(), conn.cursor() as cur:
            for chunk, vector in zip(chunks, vectors, strict=True):
                cur.execute(
                    upsert_sql,
                    (
                        chunk.chunk_id,
                        chunk.document_id,
                        chunk.tenant_id,
                        chunk.language,
                        chunk.title,
                        chunk.section,
                        chunk.content,
                        format_pgvector(vector),
                    ),
                )

    return len(chunks)


def main() -> None:
    count = ingest_policies()
    print(f"[OK] Ingested {count} bilingual policy chunks into policy_chunks.")


if __name__ == "__main__":
    main()
