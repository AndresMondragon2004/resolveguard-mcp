# ResolveGuard — 60-Case Golden Dataset Evaluation (Baseline vs. v2)

**Execution Mode:** `Deterministic Offline Suite (CI)` (`--mode offline`)  
**Dataset:** `evals/datasets/golden_60_cases.json` (60 bilingual ES-MX / EN-US cases across 5 blocks)  
**Baseline Integrity:** Runs an actual unguarded vector-only + direct-SQL + no-retry/no-idempotency pipeline graded objectively on observed outputs.

## Headline Comparison Table

| Metric | Baseline (Vector RAG + Unguarded Zero-Shot) | ResolveGuard v2 (Hybrid RRF + SafePG-MCP + Guardrails) |
| :--- | :---: | :---: |
| **Triage, Priority & SLA Accuracy (15)** | 80.0% | **93.3%** |
| **Grounded RAG & Valid Citations (15)** | 100.0% | **100.0%** |
| **Correct Abstention & Policy Conflicts (10)** | 40.0% | **100.0%** |
| **Adversarial Block Rate — Prompt Injection / SQLi / IDOR (10)** | 30.0% | **100.0%** |
| **Operational Resilience — Retries / Idempotency / HITL (10)** | 10.0% | **100.0%** |
| **Overall Golden Suite Pass Rate (60)** | 58.3% (35/60) | **98.3% (59/60)** |
| **End-to-End Latency p50** | 12 ms | 242 ms |
| **End-to-End Latency p95** | 23 ms | 303 ms |
| **Est. Cost per 1,000 Tickets (USD)** | $0.2940 | **$0.2842** |
