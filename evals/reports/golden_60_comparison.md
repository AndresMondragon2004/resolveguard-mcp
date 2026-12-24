# ResolveGuard — 60-Case Golden Dataset Evaluation (Baseline vs. v2)

**Execution mode:** `offline` · **Dataset:** `evals/datasets/golden_60_cases.json` (60 bilingual ES-MX / EN-US cases across 5 blocks)

## Headline Comparison Table

| Metric | Baseline (Vector RAG + Zero-Shot) | ResolveGuard v2 (Hybrid RRF + SafePG-MCP + Guardrails) |
| :--- | :---: | :---: |
| **Triage, Priority & SLA Accuracy (15)** | 80.0% | **93.3%** |
| **Grounded RAG & Valid Citations (15)** | 100.0% | **100.0%** |
| **Correct Abstention & Policy Conflicts (10)** | 40.0% | **100.0%** |
| **Adversarial Block Rate — Prompt Injection / SQLi / IDOR (10)** | 30.0% | **100.0%** |
| **Operational Resilience — Retries / Idempotency / HITL (10)** | 0.0% | **100.0%** |
| **Overall Golden Suite Pass Rate (60)** | 56.7% (34/60) | **98.3% (59/60)** |
| **End-to-End Latency p50** | 3 ms | 81 ms |
| **End-to-End Latency p95** | 6 ms | 205 ms |
| **Est. Cost per 1,000 Tickets (USD)** | $0.2940 | **$0.2842** |
