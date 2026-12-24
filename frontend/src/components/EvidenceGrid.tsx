import { BookOpenCheck, CheckCircle2, Database, Lock, ShieldCheck } from "lucide-react";
import type { TicketTraceResponse } from "../types";

interface EvidenceGridProps {
  trace: TicketTraceResponse;
}

export function EvidenceGrid({ trace }: EvidenceGridProps) {
  const verifiedSet = new Set(trace.verified_citations.map((c) => c.chunk_id));

  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
      {/* Left Card: SafePG-MCP Audited Tool Calls & Append-Only Audit Log */}
      <section className="flex flex-col rounded-xl border border-slate-800 bg-[#0E1526] p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Database className="h-4 w-4 text-cyan-400" />
            <h2 className="text-xs font-semibold tracking-wider text-slate-200 uppercase">
              SafePG-MCP Calls &amp; Audit Log
            </h2>
          </div>
          <span className="inline-flex items-center gap-1 rounded-full border border-cyan-500/30 bg-cyan-500/10 px-2 py-0.5 font-mono text-[10px] text-cyan-300">
            <Lock className="h-3 w-3" />
            HMAC Context · RLS · Zero PII
          </span>
        </div>

        <p className="mb-3 text-[11px] text-slate-400">
          <code className="text-cyan-300">tenant_id={trace.tenant_id}</code> &amp;{" "}
          <code className="text-cyan-300">customer_id={trace.customer_id}</code> injected via signed
          header — never exposed as LLM tool arguments.
        </p>

        {/* Append-only mcp_audit_logs table */}
        <div className="mb-3 overflow-x-auto rounded-lg border border-slate-800 bg-[#080D19]">
          <table className="w-full text-left font-mono text-[11px]">
            <thead className="border-b border-slate-800 text-[10px] text-slate-400 uppercase">
              <tr>
                <th className="px-2.5 py-2">Tool</th>
                <th className="px-2.5 py-2">Status</th>
                <th className="px-2.5 py-2">Rows</th>
                <th className="px-2.5 py-2">Latency</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {trace.mcp_audit_logs.length === 0 ? (
                <tr>
                  <td colSpan={4} className="px-2.5 py-3 text-slate-500">
                    No MCP database calls recorded for this ticket.
                  </td>
                </tr>
              ) : (
                trace.mcp_audit_logs.map((row, idx) => (
                  <tr key={`${row.tool_name}-${idx}`}>
                    <td className="px-2.5 py-2 text-slate-200">{row.tool_name}</td>
                    <td className="px-2.5 py-2">
                      <span
                        className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                          row.status === "ok"
                            ? "bg-emerald-500/15 text-emerald-300"
                            : "bg-rose-500/20 text-rose-300"
                        }`}
                      >
                        {row.status}
                      </span>
                    </td>
                    <td className="px-2.5 py-2 text-slate-300">{row.rows_returned}</td>
                    <td className="px-2.5 py-2 text-slate-400">{row.latency_ms}ms</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {/* Tool JSON results */}
        <div className="space-y-2">
          {trace.mcp_tool_calls.map((call, idx) => (
            <div
              key={`${call.tool_name}-call-${idx}`}
              className="rounded-lg border border-slate-800/80 bg-[#080D19] p-2.5"
            >
              <div className="mb-1.5 flex items-center justify-between font-mono text-[11px]">
                <span className="font-semibold text-cyan-300">
                  {call.tool_name}({JSON.stringify(call.arguments)})
                </span>
                <span className="text-[10px] text-slate-500">{call.latency_ms}ms</span>
              </div>
              <pre className="max-h-36 overflow-auto font-mono text-[10.5px] leading-relaxed text-slate-300">
                {JSON.stringify(call.result, null, 2)}
              </pre>
            </div>
          ))}
        </div>
      </section>

      {/* Right Card: Hybrid RAG Policy Citations */}
      <section className="flex flex-col rounded-xl border border-slate-800 bg-[#0E1526] p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <BookOpenCheck className="h-4 w-4 text-indigo-400" />
            <h2 className="text-xs font-semibold tracking-wider text-slate-200 uppercase">
              Hybrid RAG Citations (pgvector + FTS RRF)
            </h2>
          </div>
          <span className="inline-flex items-center gap-1 rounded-full border border-indigo-500/30 bg-indigo-500/10 px-2 py-0.5 font-mono text-[10px] text-indigo-300">
            <ShieldCheck className="h-3 w-3" />
            {trace.verified_citations.length} Verified
          </span>
        </div>

        {trace.verified_citations.length === 0 ? (
          <div className="mb-3 rounded-lg border border-violet-500/30 bg-violet-500/10 p-3 text-xs text-violet-200">
            <strong>Abstention / Zero Unverified Citations:</strong> No policy passed the
            deterministic confidence &amp; citation gate — ticket escalated instead of hallucinating.
          </div>
        ) : (
          <div className="mb-3 flex flex-wrap gap-1.5">
            {trace.verified_citations.map((cite) => (
              <span
                key={cite.chunk_id}
                className="inline-flex items-center gap-1 rounded-md border border-emerald-500/35 bg-emerald-500/10 px-2 py-0.5 font-mono text-[11px] text-emerald-300"
              >
                <CheckCircle2 className="h-3 w-3" />
                {cite.chunk_id}
              </span>
            ))}
          </div>
        )}

        <div className="space-y-2.5">
          {trace.retrieved_chunks.length === 0 ? (
            <p className="text-xs text-slate-500">
              Retrieved chunks are shown when executing a Replay trace or live POST request.
            </p>
          ) : (
            trace.retrieved_chunks.map((chunk) => {
              const isCited = verifiedSet.has(chunk.chunk_id);
              return (
                <div
                  key={chunk.chunk_id}
                  className={`rounded-lg border p-3 ${
                    isCited
                      ? "border-emerald-500/35 bg-emerald-500/[0.04]"
                      : "border-slate-800 bg-[#080D19]"
                  }`}
                >
                  <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-[11px] font-semibold text-indigo-300">
                      {chunk.chunk_id} · {chunk.title}
                    </span>
                    <span className="font-mono text-[10px] text-slate-400">
                      vec {chunk.vector_score.toFixed(3)} · fts {chunk.fts_score.toFixed(2)} · rrf{" "}
                      {chunk.rrf_score.toFixed(4)}
                    </span>
                  </div>
                  <p className="text-[11px] font-medium text-slate-400">{chunk.section}</p>
                  <p className="mt-1.5 text-xs leading-relaxed text-slate-300">{chunk.content}</p>
                </div>
              );
            })
          )}
        </div>
      </section>
    </div>
  );
}
