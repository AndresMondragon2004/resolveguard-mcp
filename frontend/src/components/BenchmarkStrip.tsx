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
            Golden Dataset (60 Bilingual Cases) — Baseline vs. ResolveGuard v2
          </span>
          <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 font-mono text-[11px] font-semibold text-emerald-300">
            56.7% → 98.3% Overall
          </span>
          <span className="hidden rounded-full bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-slate-300 sm:inline">
            100% Adversarial Block · {GOLDEN_60_BENCHMARK.costPer1kUsd} / 1k tickets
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
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-800 font-mono text-[10px] text-slate-400 uppercase">
                <tr>
                  <th className="py-2 pr-4">Evaluation Block</th>
                  <th className="px-4 py-2 text-center">Baseline (Vector + Zero-Shot)</th>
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
          <div className="mt-3 flex flex-wrap gap-4 font-mono text-[11px] text-slate-400">
            <span>
              Neon Hybrid RAG p50: <strong className="text-slate-200">{GOLDEN_60_BENCHMARK.neonRagP50Ms}</strong>
            </span>
            <span>
              Est. Cost / 1,000 Tickets: <strong className="text-emerald-300">{GOLDEN_60_BENCHMARK.costPer1kUsd}</strong>
            </span>
            <span>
              Automated CI Tests: <strong className="text-cyan-300">{GOLDEN_60_BENCHMARK.ciTestsPassing} passing</strong>
            </span>
          </div>
        </div>
      )}
    </section>
  );
}
