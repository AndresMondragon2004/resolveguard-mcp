"""Multilingual embedding providers (Gemini `gemini-embedding-001` + offline test stub).

Design notes (per Google Gemini Embeddings best practices):
  - Uses the current `google-genai` SDK (`from google import genai`).
  - Pairs `task_type="RETRIEVAL_DOCUMENT"` for indexed policy chunks with
    `task_type="RETRIEVAL_QUERY"` for incoming customer tickets.
  - Requests 768 Matryoshka dimensions (`output_dimensionality=768`) to match
    `policy_chunks.embedding VECTOR(768)` and applies manual L2 normalization
    (required by `gemini-embedding-001` for dimensions < 3072).
  - Includes exponential-backoff retry and optional local disk caching to avoid
    burning free-tier API quota during repeated eval runs.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
import time
from pathlib import Path
from typing import Protocol

from dotenv import load_dotenv

EMBEDDING_DIM = 768
_TOKEN_RE = re.compile(r"[A-Za-zÀ-ÿ0-9_-]{2,}")


class EmbeddingProvider(Protocol):
    """Protocol for text embedding providers."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


def l2_normalize(vector: list[float]) -> list[float]:
    """Return unit-length L2-normalized vector."""
    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0.0:
        return [0.0] * len(vector)
    return [v / norm for v in vector]


def format_pgvector(vector: list[float]) -> str:
    """Serialize a float list to PostgreSQL pgvector literal syntax `[v1,v2,...]`."""
    return "[" + ",".join(f"{v:.8f}" for v in vector) + "]"


class GeminiEmbeddingProvider:
    """Production multilingual embedder backed by Gemini API (`gemini-embedding-001`)."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        output_dimensionality: int = EMBEDDING_DIM,
        cache_path: Path | None = None,
        max_retries: int = 3,
    ) -> None:
        load_dotenv()
        resolved_key = api_key or os.environ.get("GEMINI_API_KEY", "").strip()
        if not resolved_key or resolved_key == "your-gemini-api-key-here":
            raise ValueError(
                "GEMINI_API_KEY is missing or placeholder. Set your key in `.env`."
            )

        from google import genai

        self._client = genai.Client(api_key=resolved_key)
        self._model = model or os.environ.get("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
        self._dim = output_dimensionality
        self._max_retries = max_retries
        self._cache_path = cache_path
        self._cache_lock = threading.Lock()
        self._cache: dict[str, list[float]] = self._load_cache()

    def _load_cache(self) -> dict[str, list[float]]:
        if self._cache_path is None or not self._cache_path.exists():
            return {}
        try:
            data = json.loads(self._cache_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_cache_locked(self) -> None:
        """Atomically persist cache JSON (must be called while holding `_cache_lock`)."""
        if self._cache_path is None:
            return
        self._cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self._cache_path.with_suffix(
            f".tmp.{os.getpid()}.{threading.get_ident()}"
        )
        payload = json.dumps(self._cache)
        tmp_path.write_text(payload, encoding="utf-8")
        os.replace(tmp_path, self._cache_path)

    def _cache_key(self, task_type: str, text: str) -> str:
        raw = f"{self._model}|{self._dim}|{task_type}|{text}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _call_with_retry(self, texts: list[str], task_type: str) -> list[list[float]]:
        from google.genai import types

        config = types.EmbedContentConfig(
            task_type=task_type,
            output_dimensionality=self._dim,
        )

        last_exc: Exception | None = None
        for attempt in range(self._max_retries):
            try:
                response = self._client.models.embed_content(
                    model=self._model,
                    contents=texts,
                    config=config,
                )
                vectors: list[list[float]] = []
                for emb in response.embeddings:
                    vals = [float(x) for x in emb.values]
                    # Required for gemini-embedding-001 truncated below 3072 dims
                    vectors.append(l2_normalize(vals))
                return vectors
            except Exception as exc:
                last_exc = exc
                if attempt < self._max_retries - 1:
                    time.sleep(1.5 * (2**attempt))

        assert last_exc is not None
        raise last_exc

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of policy chunks using `RETRIEVAL_DOCUMENT` task type."""
        if not texts:
            return []

        results: list[list[float] | None] = [None] * len(texts)
        missing_indices: list[int] = []
        missing_texts: list[str] = []

        with self._cache_lock:
            for idx, text in enumerate(texts):
                key = self._cache_key("RETRIEVAL_DOCUMENT", text)
                if key in self._cache:
                    results[idx] = self._cache[key]
                else:
                    missing_indices.append(idx)
                    missing_texts.append(text)

        if missing_texts:
            # Batch cleanly in chunks of 25 to stay well within API payload limits
            batch_size = 25
            new_entries: list[tuple[int, str, list[float]]] = []
            for start in range(0, len(missing_texts), batch_size):
                batch_texts = missing_texts[start : start + batch_size]
                batch_indices = missing_indices[start : start + batch_size]
                vectors = self._call_with_retry(batch_texts, "RETRIEVAL_DOCUMENT")
                for idx, text, vec in zip(batch_indices, batch_texts, vectors, strict=True):
                    results[idx] = vec
                    new_entries.append((idx, text, vec))
            with self._cache_lock:
                for _, text, vec in new_entries:
                    self._cache[self._cache_key("RETRIEVAL_DOCUMENT", text)] = vec
                self._save_cache_locked()

        return [vec for vec in results if vec is not None]

    def embed_query(self, text: str) -> list[float]:
        """Embed one search query using `RETRIEVAL_QUERY` task type."""
        key = self._cache_key("RETRIEVAL_QUERY", text)
        with self._cache_lock:
            cached = self._cache.get(key)
        if cached is not None:
            return cached

        vec = self._call_with_retry([text], "RETRIEVAL_QUERY")[0]
        with self._cache_lock:
            self._cache[key] = vec
            self._save_cache_locked()
        return vec


class DeterministicHashEmbedder:
    """Offline deterministic 768-dim bag-of-tokens embedder for CI and unit tests.

    Produces reproducible unit-normalized vectors without network calls or API keys.
    """

    def __init__(self, dim: int = EMBEDDING_DIM) -> None:
        self._dim = dim

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self._dim
        tokens = _TOKEN_RE.findall(text.lower())
        if not tokens:
            vec[0] = 1.0
            return vec

        for token in tokens:
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            bucket = int.from_bytes(digest[:4], "big") % self._dim
            sign = 1.0 if (digest[4] % 2 == 0) else -1.0
            vec[bucket] += sign

        return l2_normalize(vec)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed_one(text)
