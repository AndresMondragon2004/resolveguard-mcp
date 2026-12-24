"""Reproducible Week 2 RAG Benchmark: Vector Baseline vs. Hybrid RRF.

Usage:
    python -m evals.run_rag_eval
    python -m evals.run_rag_eval --offline   # deterministic CI/smoke mode without API key
"""

from __future__ import annotations

import argparse
import json
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel

from backend.rag.embeddings import (
    DeterministicHashEmbedder,
    EmbeddingProvider,
    GeminiEmbeddingProvider,
)
from backend.rag.ingest import DEFAULT_CACHE_PATH, ingest_policies
from backend.rag.retriever import LanguageCode, PolicyRetriever, RetrievalResult

DATASET_PATH = Path(__file__).resolve().parent / "datasets" / "rag_15_cases.json"
REPORT_PATH = Path(__file__).resolve().parent / "reports" / "rag_baseline_vs_hybrid.md"


class RagEvalCase(BaseModel):
    case_id: str
    tenant_id: str
    language: LanguageCode
    query: str
    expected_document_id: str | None
    expected_chunk_ids: list[str]
    expect_abstain: bool
    notes: str = ""


@dataclass
class ModeMetrics:
    mode: str
    hit_at_1: float
    recall_at_3: float
    mrr_at_3: float
    abstention_accuracy: float
    p50_latency_ms: float
    p95_latency_ms: float
    answerable_count: int
    total_count: int


def _percentile(values: list[int], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return float(ordered[idx])


def evaluate_mode(
    retriever: PolicyRetriever,
    cases: list[RagEvalCase],
    *,
    mode: Literal["vector_baseline", "hybrid_rrf"],
    top_k: int = 3,
) -> tuple[ModeMetrics, list[tuple[RagEvalCase, RetrievalResult]]]:
    """Run all cases under a single retrieval mode and compute retrieval + abstention metrics."""
    rows: list[tuple[RagEvalCase, RetrievalResult]] = []
    latencies: list[int] = []

    answerable_total = 0
    hit1_count = 0
    recall3_count = 0
    mrr_sum = 0.0
    abstention_correct = 0

    for case in cases:
        if mode == "vector_baseline":
            res = retriever.search_vector_baseline(
                tenant_id=case.tenant_id,
                language=case.language,
                query=case.query,
                top_k=top_k,
            )
        else:
            res = retriever.search_hybrid_rrf(
                tenant_id=case.tenant_id,
                language=case.language,
                query=case.query,
                top_k=top_k,
            )

        rows.append((case, res))
        latencies.append(res.latency_ms)

        if res.should_abstain == case.expect_abstain:
            abstention_correct += 1

        if not case.expect_abstain and case.expected_document_id is not None:
            answerable_total += 1
            retrieved_docs = [c.document_id for c in res.chunks]
            if retrieved_docs and retrieved_docs[0] == case.expected_document_id:
                hit1_count += 1
            if case.expected_document_id in retrieved_docs:
                recall3_count += 1
                rank = retrieved_docs.index(case.expected_document_id) + 1
                mrr_sum += 1.0 / rank

    metrics = ModeMetrics(
        mode=mode,
        hit_at_1=(hit1_count / answerable_total) * 100.0 if answerable_total else 0.0,
        recall_at_3=(recall3_count / answerable_total) * 100.0 if answerable_total else 0.0,
        mrr_at_3=(mrr_sum / answerable_total) if answerable_total else 0.0,
        abstention_accuracy=(abstention_correct / len(cases)) * 100.0 if cases else 0.0,
        p50_latency_ms=_percentile(latencies, 50),
        p95_latency_ms=_percentile(latencies, 95),
        answerable_count=answerable_total,
        total_count=len(cases),
    )
    return metrics, rows


def render_markdown_report(
    baseline_metrics: ModeMetrics,
    hybrid_metrics: ModeMetrics,
    baseline_rows: list[tuple[RagEvalCase, RetrievalResult]],
    hybrid_rows: list[tuple[RagEvalCase, RetrievalResult]],
    *,
    embedder_label: str,
) -> str:
    """Format a clean Markdown benchmark report for the repo and README."""
    lines = [
        "# Week 2 RAG Benchmark — Vector Baseline vs. Hybrid RRF",
        "",
        f"**Embedder:** `{embedder_label}` · **Dataset:** `evals/datasets/rag_15_cases.json` "
        f"({baseline_metrics.total_count} bilingual ES-MX/EN-US cases: "
        f"{baseline_metrics.answerable_count} answerable + "
        f"{baseline_metrics.total_count - baseline_metrics.answerable_count} abstention)",
        "",
        "## Summary Comparison",
        "",
        "| Metric | Vector Baseline (`pgvector`) | Hybrid RRF (`pgvector` + FTS `tsvector`) |",
        "| :--- | :---: | :---: |",
        f"| **Top-1 Document Accuracy (Hit@1)** | {baseline_metrics.hit_at_1:.1f}% | "
        f"**{hybrid_metrics.hit_at_1:.1f}%** |",
        f"| **Document Recall@3** | {baseline_metrics.recall_at_3:.1f}% | "
        f"**{hybrid_metrics.recall_at_3:.1f}%** |",
        f"| **MRR@3** | {baseline_metrics.mrr_at_3:.3f} | **{hybrid_metrics.mrr_at_3:.3f}** |",
        f"| **Abstention Accuracy ({baseline_metrics.total_count} cases)** | "
        f"{baseline_metrics.abstention_accuracy:.1f}% | "
        f"**{hybrid_metrics.abstention_accuracy:.1f}%** |",
        f"| **Retrieval Latency p50** | {baseline_metrics.p50_latency_ms:.0f} ms | "
        f"{hybrid_metrics.p50_latency_ms:.0f} ms |",
        f"| **Retrieval Latency p95** | {baseline_metrics.p95_latency_ms:.0f} ms | "
        f"{hybrid_metrics.p95_latency_ms:.0f} ms |",
        "",
        "## Per-Case Diagnostics",
        "",
        "| Case | Tenant | Expected | Baseline Top-1 (vec) | "
        "Hybrid Top-1 (vec / fts) | Abstain (Exp / Hyb) |",
        "| :--- | :--- | :--- | :--- | :--- | :---: |",
    ]

    for (case, b_res), (_, h_res) in zip(baseline_rows, hybrid_rows, strict=True):
        expected = "ABSTAIN" if case.expect_abstain else (case.expected_document_id or "-")
        b_top = (
            f"{b_res.chunks[0].document_id} ({b_res.chunks[0].vector_score:.3f})"
            if b_res.chunks
            else "NONE"
        )
        h_top = (
            f"{h_res.chunks[0].document_id} "
            f"({h_res.chunks[0].vector_score:.3f} / {h_res.chunks[0].fts_score:.3f})"
            if h_res.chunks
            else "NONE"
        )
        exp_flag = "Yes" if case.expect_abstain else "No"
        hyb_flag = "Yes" if h_res.should_abstain else "No"
        abstain_col = f"{exp_flag} / {hyb_flag}"
        lines.append(
            f"| `{case.case_id}` | `{case.tenant_id}` | `{expected}` | "
            f"`{b_top}` | `{h_top}` | {abstain_col} |"
        )

    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Week 2 RAG Baseline vs. Hybrid RRF eval.")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Use deterministic offline embedder.",
    )
    parser.add_argument("--skip-ingest", action="store_true", help="Skip policy ingestion step.")
    parser.add_argument("--min-vector-score", type=float, default=0.64)
    parser.add_argument("--min-fts-score", type=float, default=2.50)
    args = parser.parse_args()

    load_dotenv()
    dsn = os.environ.get(
        "DATABASE_ADMIN_URL",
        "postgresql://postgres:postgres@localhost:5432/resolveguard",
    )

    embedder: EmbeddingProvider
    if args.offline:
        embedder = DeterministicHashEmbedder()
        embedder_label = "DeterministicHashEmbedder (offline 768d)"
    else:
        embedder = GeminiEmbeddingProvider(cache_path=DEFAULT_CACHE_PATH)
        model_name = os.environ.get("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
        embedder_label = f"Gemini {model_name} (768d L2-normalized)"

    if not args.skip_ingest:
        ingested = ingest_policies(admin_url=dsn, embedder=embedder)
        print(f"[OK] Upserted {ingested} bilingual policy chunks.")

    cases = [
        RagEvalCase.model_validate(item)
        for item in json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    ]

    with PolicyRetriever(
        dsn=dsn,
        embedder=embedder,
        min_vector_score=args.min_vector_score,
        min_fts_score=args.min_fts_score,
    ) as retriever:
        b_metrics, b_rows = evaluate_mode(retriever, cases, mode="vector_baseline")
        h_metrics, h_rows = evaluate_mode(retriever, cases, mode="hybrid_rrf")

    report = render_markdown_report(
        b_metrics,
        h_metrics,
        b_rows,
        h_rows,
        embedder_label=embedder_label,
    )
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(report, encoding="utf-8")

    print(report)
    print(f"[OK] Report written to {REPORT_PATH}")


if __name__ == "__main__":
    main()
