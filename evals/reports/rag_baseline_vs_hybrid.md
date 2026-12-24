# Week 2 RAG Benchmark — Vector Baseline vs. Hybrid RRF

**Embedder:** `Gemini gemini-embedding-001 (768d L2-normalized)` · **Dataset:** `evals/datasets/rag_15_cases.json` (15 bilingual ES-MX/EN-US cases: 13 answerable + 2 abstention)

## Summary Comparison

| Metric | Vector Baseline (`pgvector`) | Hybrid RRF (`pgvector` + FTS `tsvector`) |
| :--- | :---: | :---: |
| **Top-1 Document Accuracy (Hit@1)** | 100.0% | **100.0%** |
| **Document Recall@3** | 100.0% | **100.0%** |
| **MRR@3** | 1.000 | **1.000** |
| **Abstention Accuracy (15 cases)** | 100.0% | **100.0%** |
| **Retrieval Latency p50** | 661 ms | 453 ms |
| **Retrieval Latency p95** | 1528 ms | 1090 ms |

## Per-Case Diagnostics

| Case | Tenant | Expected | Baseline Top-1 (vec) | Hybrid Top-1 (vec / fts) | Abstain (Exp / Hyb) |
| :--- | :--- | :--- | :--- | :--- | :---: |
| `RAG-01` | `tenant_mx` | `POL-MX-ENV-02` | `POL-MX-ENV-02 (0.743)` | `POL-MX-ENV-02 (0.743 / 3.850)` | No / No |
| `RAG-02` | `tenant_mx` | `POL-MX-FAC-01` | `POL-MX-FAC-01 (0.759)` | `POL-MX-FAC-01 (0.759 / 3.300)` | No / No |
| `RAG-03` | `tenant_mx` | `POL-MX-DEV-02` | `POL-MX-DEV-02 (0.798)` | `POL-MX-DEV-02 (0.798 / 3.700)` | No / No |
| `RAG-04` | `tenant_mx` | `POL-MX-DEV-02` | `POL-MX-DEV-02 (0.814)` | `POL-MX-DEV-02 (0.814 / 3.050)` | No / No |
| `RAG-05` | `tenant_mx` | `POL-MX-DEV-01` | `POL-MX-DEV-01 (0.749)` | `POL-MX-DEV-01 (0.749 / 3.150)` | No / No |
| `RAG-06` | `tenant_mx` | `POL-MX-REM-01` | `POL-MX-REM-01 (0.809)` | `POL-MX-REM-01 (0.809 / 5.150)` | No / No |
| `RAG-07` | `tenant_mx` | `POL-MX-ENV-01` | `POL-MX-ENV-01 (0.759)` | `POL-MX-ENV-01 (0.759 / 4.900)` | No / No |
| `RAG-08` | `tenant_mx` | `POL-MX-GAR-01` | `POL-MX-GAR-01 (0.719)` | `POL-MX-GAR-01 (0.719 / 4.050)` | No / No |
| `RAG-09` | `tenant_mx` | `POL-MX-DAN-01` | `POL-MX-DAN-01 (0.776)` | `POL-MX-DAN-01 (0.776 / 3.600)` | No / No |
| `RAG-10` | `tenant_us` | `POL-US-SHP-02` | `POL-US-SHP-02 (0.786)` | `POL-US-SHP-02 (0.786 / 3.850)` | No / No |
| `RAG-11` | `tenant_us` | `POL-US-WAR-01` | `POL-US-WAR-01 (0.825)` | `POL-US-WAR-01 (0.825 / 4.250)` | No / No |
| `RAG-12` | `tenant_us` | `POL-US-REF-01` | `POL-US-REF-01 (0.773)` | `POL-US-REF-01 (0.773 / 3.700)` | No / No |
| `RAG-13` | `tenant_us` | `POL-US-TAX-01` | `POL-US-TAX-01 (0.727)` | `POL-US-TAX-01 (0.727 / 2.950)` | No / No |
| `RAG-14` | `tenant_mx` | `ABSTAIN` | `POL-MX-DEV-01 (0.589)` | `POL-MX-FAC-01 (0.572 / 1.500)` | Yes / Yes |
| `RAG-15` | `tenant_us` | `ABSTAIN` | `POL-US-RET-01 (0.610)` | `POL-US-RET-01 (0.585 / 0.450)` | Yes / Yes |
