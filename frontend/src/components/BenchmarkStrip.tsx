import { useState } from "react";
import { BarChart3, ChevronDown, ChevronUp } from "lucide-react";
import { GOLDEN_60_BENCHMARK } from "../data/replayTraces";

export function BenchmarkStrip() {
  const [open, setOpen] = useState(false);

  return (
    <section className="rounded-xl border border-slate-800 bg-[#0E1526]">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left transition hover:bg-slate-800/40"
      >
        <div className="flex flex-wrap items-center gap-2.5">
          <BarChart3 className="h-4 w-4 text-emerald-400" />
          <span className="text-xs font-semibold tracking-wider text-slate-200 uppercase">
            Golden 60 Evaluation (Deterministic Offline CI Suite)
          </span>
          <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 font-mono text-[11px] font-semibold text-emerald-300">
            {GOLDEN_60_BENCHMARK.baselineOverallPct}% → {GOLDEN_60_BENCHMARK.v2OverallPct}%
          </span>
          <span className="hidden rounded-full bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-slate-300 sm:inline">
            Live Gemini 3.5 Flash-Lite + Neon: {GOLDEN_60_BENCHMARK.liveCostPer1kUsd}/1k ·{" "}
            {GOLDEN_60_BENCHMARK.neonRagP50Ms} RAG p50
          </span>
        </div>
        {open ? (
          <ChevronUp className="h-4 w-4 text-slate-400" />
        ) : (
          <ChevronDown className="h-4 w-4 text-slate-400" />
        )}
      </button>

      {open && (
        <div className="border-t border-slate-800 px-4 py-3">
          <p className="mb-2.5 text-[11px] text-slate-400">
            <strong className="text-slate-200">Methodology transparency:</strong> The 60-case table
            below comes from the reproducible{" "}
            <code className="text-cyan-300">Deterministic Offline CI Suite</code> comparing a real
            unguarded vector-only Baseline (no hardcoded skips) against ResolveGuard v2 on
            PostgreSQL 16. Cloud Neon + Live Gemini metrics are reported separately below.
          </p>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-800 font-mono text-[10px] text-slate-400 uppercase">
                <tr>
                  <th className="py-2 pr-4">Evaluation Block (Offline CI Suite)</th>
                  <th className="px-4 py-2 text-center">Unguarded Vector Baseline</th>
                  <th className="px-4 py-2 text-center text-emerald-300">
                    ResolveGuard v2 (Hybrid RRF + SafePG-MCP)
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {GOLDEN_60_BENCHMARK.rows.map((row) => (
                  <tr key={row.label}>
                    <td className="py-2 pr-4 text-slate-200">{row.label}</td>
                    <td className="px-4 py-2 text-center font-mono text-slate-400">
                      {row.baseline}
                    </td>
                    <td className="px-4 py-2 text-center font-mono font-semibold text-emerald-300">
                      {row.v2}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="mt-3 flex flex-wrap gap-4 border-t border-slate-800/80 pt-2.5 font-mono text-[11px] text-slate-400">
            <span>
              Live Neon 20-Case RAG Hit@1:{" "}
              <strong className="text-emerald-300">{GOLDEN_60_BENCHMARK.liveRagHitAt1}</strong>
            </span>
            <span>
              Live Neon Hybrid RAG p50:{" "}
              <strong className="text-slate-200">{GOLDEN_60_BENCHMARK.neonRagP50Ms}</strong>
            </span>
            <span>
              Live Gemini 3.5 Flash-Lite Cost:{" "}
              <strong className="text-emerald-300">{GOLDEN_60_BENCHMARK.liveCostPer1kUsd}/1k</strong>
            </span>
            <span>
              Offline CI Est. Cost:{" "}
              <strong className="text-slate-300">{GOLDEN_60_BENCHMARK.costPer1kUsd}/1k</strong>
            </span>
          </div>
        </div>
      )}
    </section>
  );
}
