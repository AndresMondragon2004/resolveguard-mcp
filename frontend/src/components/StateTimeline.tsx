import { ArrowRight, CheckCircle2, Clock, PauseCircle, ShieldAlert, XCircle } from "lucide-react";
import type { StateTransitionRecord, TicketState } from "../types";

interface StateTimelineProps {
  transitions: StateTransitionRecord[];
  currentState: TicketState;
}

function stateColors(state: TicketState): string {
  switch (state) {
    case "COMPLETED":
    case "APPROVED":
      return "border-emerald-500/40 bg-emerald-500/10 text-emerald-300";
    case "NEEDS_HUMAN_APPROVAL":
      return "border-amber-500/50 bg-amber-500/15 text-amber-300";
    case "REJECTED":
    case "FAILED":
      return "border-rose-500/50 bg-rose-500/15 text-rose-300";
    case "QUERYING_ORDER_MCP":
      return "border-cyan-500/40 bg-cyan-500/10 text-cyan-300";
    case "RETRIEVING_POLICY":
      return "border-indigo-500/40 bg-indigo-500/10 text-indigo-300";
    default:
      return "border-slate-700 bg-slate-800/70 text-slate-200";
  }
}

function StateIcon({ state }: { state: TicketState }) {
  if (state === "COMPLETED" || state === "APPROVED") {
    return <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-400" />;
  }
  if (state === "NEEDS_HUMAN_APPROVAL") {
    return <PauseCircle className="h-3.5 w-3.5 shrink-0 text-amber-400" />;
  }
  if (state === "REJECTED") {
    return <XCircle className="h-3.5 w-3.5 shrink-0 text-rose-400" />;
  }
  if (state === "FAILED") {
    return <ShieldAlert className="h-3.5 w-3.5 shrink-0 text-rose-400" />;
  }
  return <Clock className="h-3.5 w-3.5 shrink-0 text-slate-400" />;
}

export function StateTimeline({ transitions, currentState }: StateTimelineProps) {
  return (
    <section className="rounded-xl border border-slate-800 bg-[#0E1526] p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-xs font-semibold tracking-wider text-slate-300 uppercase">
          Explicit FastAPI State Machine ({transitions.length} persisted transitions)
        </h2>
        <span className="font-mono text-[11px] text-slate-400">
          Current: <strong className="text-slate-100">{currentState}</strong>
        </span>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {transitions.map((tr, idx) => (
          <div key={`${tr.to_state}-${idx}`} className="flex items-center gap-2">
            <div
              className={`flex flex-col rounded-lg border px-2.5 py-1.5 ${stateColors(tr.to_state)}`}
            >
              <div className="flex items-center gap-1.5 font-mono text-[11px] font-semibold">
                <StateIcon state={tr.to_state} />
                <span>{tr.to_state}</span>
              </div>
              <div className="mt-0.5 flex items-center justify-between gap-2 font-mono text-[10px] opacity-75">
                <span>{tr.actor}</span>
                <span>{tr.latency_ms !== null ? `${tr.latency_ms}ms` : "-"}</span>
              </div>
            </div>
            {idx < transitions.length - 1 && (
              <ArrowRight className="h-3.5 w-3.5 shrink-0 text-slate-600" />
            )}
          </div>
        ))}
      </div>
    </section>
  );
}
