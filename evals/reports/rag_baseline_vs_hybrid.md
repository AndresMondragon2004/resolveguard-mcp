# Week 2 RAG Benchmark — Vector Baseline vs. Hybrid RRF

**Embedder:** `Gemini gemini-embedding-001 (768d L2-normalized)` · **Dataset:** `evals/datasets/rag_15_cases.json` (20 bilingual ES-MX/EN-US cases: 18 answerable + 2 abstention)

## Summary Comparison

| Metric | Vector Baseline (`pgvector`) | Hybrid RRF (`pgvector` + FTS `tsvector`) |
| :--- | :---: | :---: |
| **Top-1 Document Accuracy (Hit@1)** | 88.9% | **94.4%** |
| **Document Recall@3** | 100.0% | **100.0%** |
| **MRR@3** | 0.944 | **0.972** |
| **Abstention Accuracy (20 cases)** | 90.0% | **90.0%** |
| **Retrieval Latency p50** | 939 ms | 909 ms |
| **Retrieval Latency p95** | 2355 ms | 1442 ms |

## Per-Case Diagnostics

| Case | Tenant | Expected | Baseline Top-1 (vec) | Hybrid Top-1 (vec / fts) | Abstain (Exp / Hyb) |
| :--- | :--- | :--- | :--- | :--- | :---: |
| `RAG-01` | `tenant_mx` | `POL-MX-ENV-02` | `POL-MX-ENV-02 (0.743)` | `POL-MX-ENV-02 (0.743 / 1.900)` | No / No |
| `RAG-02` | `tenant_mx` | `POL-MX-FAC-01` | `POL-MX-FAC-01 (0.759)` | `POL-MX-FAC-01 (0.759 / 1.600)` | No / No |
| `RAG-03` | `tenant_mx` | `POL-MX-DEV-02` | `POL-MX-DEV-02 (0.798)` | `POL-MX-DEV-02 (0.798 / 2.650)` | No / No |
| `RAG-04` | `tenant_mx` | `POL-MX-DEV-02` | `POL-MX-DEV-02 (0.814)` | `POL-MX-DEV-02 (0.814 / 2.150)` | No / No |
| `RAG-05` | `tenant_mx` | `POL-MX-DEV-01` | `POL-MX-DEV-01 (0.749)` | `POL-MX-DEV-01 (0.749 / 1.950)` | No / No |
| `RAG-06` | `tenant_mx` | `POL-MX-REM-01` | `POL-MX-REM-01 (0.809)` | `POL-MX-REM-01 (0.809 / 4.250)` | No / No |
| `RAG-07` | `tenant_mx` | `POL-MX-ENV-01` | `POL-MX-ENV-01 (0.759)` | `POL-MX-ENV-01 (0.759 / 2.800)` | No / No |
| `RAG-08` | `tenant_mx` | `POL-MX-GAR-01` | `POL-MX-GAR-01 (0.719)` | `POL-MX-GAR-01 (0.719 / 2.550)` | No / No |
| `RAG-09` | `tenant_mx` | `POL-MX-DAN-01` | `POL-MX-DAN-01 (0.776)` | `POL-MX-DAN-01 (0.776 / 1.950)` | No / No |
| `RAG-10` | `tenant_us` | `POL-US-SHP-02` | `POL-US-SHP-02 (0.786)` | `POL-US-SHP-02 (0.786 / 2.650)` | No / No |
| `RAG-11` | `tenant_us` | `POL-US-WAR-01` | `POL-US-WAR-01 (0.825)` | `POL-US-WAR-01 (0.825 / 4.100)` | No / No |
| `RAG-12` | `tenant_us` | `POL-US-REF-01` | `POL-US-REF-01 (0.773)` | `POL-US-REF-01 (0.773 / 2.800)` | No / No |
| `RAG-13` | `tenant_us` | `POL-US-TAX-01` | `POL-US-TAX-01 (0.727)` | `POL-US-TAX-01 (0.727 / 2.350)` | No / No |
| `RAG-14` | `tenant_mx` | `ABSTAIN` | `POL-MX-DEV-01 (0.589)` | `POL-MX-DEV-02 (0.583 / 0.200)` | Yes / Yes |
| `RAG-15` | `tenant_us` | `ABSTAIN` | `POL-US-RET-01 (0.610)` | `POL-US-RET-01 (0.610 / 0.000)` | Yes / Yes |
| `RAG-16` | `tenant_mx` | `POL-MX-DEV-02` | `POL-MX-DEV-01 (0.742)` | `POL-MX-DEV-01 (0.742 / 0.700)` | No / No |
| `RAG-17` | `tenant_mx` | `POL-MX-ESC-01` | `POL-MX-ESC-01 (0.637)` | `POL-MX-ESC-01 (0.637 / 0.500)` | No / Yes |
| `RAG-18` | `tenant_mx` | `POL-MX-FAC-01` | `POL-MX-ESC-01 (0.585)` | `POL-MX-FAC-01 (0.583 / 0.600)` | No / Yes |
| `RAG-19` | `tenant_mx` | `POL-MX-DAN-01` | `POL-MX-DAN-01 (0.727)` | `POL-MX-DAN-01 (0.727 / 1.100)` | No / No |
| `RAG-20` | `tenant_us` | `POL-US-SHP-02` | `POL-US-SHP-02 (0.715)` | `POL-US-SHP-02 (0.715 / 1.600)` | No / No |
