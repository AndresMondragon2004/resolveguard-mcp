import { useEffect, useState } from "react";
import { Check, KeyRound, RotateCcw, ShieldAlert, UserCheck, X } from "lucide-react";
import type { EscalationReason, HITLApprovalRecord } from "../types";

interface HitlPanelProps {
  hitl: HITLApprovalRecord;
  escalationReason: EscalationReason | null;
  mode: "replay" | "live";
  submitting: boolean;
  canResetReplay: boolean;
  operatorApiKey: string;
  onOperatorApiKeyChange: (value: string) => void;
  onDecide: (decision: "APPROVED" | "REJECTED", note: string) => void;
  onResetReplay: () => void;
}

const REASON_LABELS: Record<EscalationReason, { label: string; desc: string; tone: string }> = {
  security_flag: {
    label: "SECURITY FLAG — STRUCTURAL CONTAINMENT",
    desc: "Prompt injection or intra-tenant customer ownership mismatch intercepted before any action.",
    tone: "border-rose-500/40 bg-rose-500/10 text-rose-200",
  },
  high_risk_refund: {
    label: "HIGH-RISK REFUND / POD DISPUTE",
    desc: "Financial payouts and Marked-Delivered-Not-Received claims ALWAYS pause for human sign-off.",
    tone: "border-amber-500/40 bg-amber-500/10 text-amber-200",
  },
  low_confidence_abstention: {
    label: "ABSTENTION — LOW POLICY EVIDENCE",
    desc: "Out-of-scope question or unverified citation. System abstained rather than hallucinating.",
    tone: "border-violet-500/40 bg-violet-500/10 text-violet-200",
  },
  policy_conflict: {
    label: "POLICY CONFLICT / MANUAL EXCEPTION",
    desc: "Edge case (e.g., partial MSI refund or prior-month CFDI) requires manual operator decision.",
    tone: "border-cyan-500/40 bg-cyan-500/10 text-cyan-200",
  },
};

export function HitlPanel({
  hitl,
  escalationReason,
  mode,
  submitting,
  canResetReplay,
  operatorApiKey,
  onOperatorApiKeyChange,
  onDecide,
  onResetReplay,
}: HitlPanelProps) {
  const [note, setNote] = useState("");
  const meta = escalationReason
    ? REASON_LABELS[escalationReason]
    : REASON_LABELS.high_risk_refund;

  // Clear audit note whenever user switches ticket or resets a Replay scenario
  useEffect(() => {
    setNote("");
  }, [hitl.ticket_id, hitl.decision]);

  const isPending = hitl.decision === "PENDING";

  function handleResetClick() {
    setNote("");
    onResetReplay();
  }

  return (
    <section className={`rounded-xl border p-4 ${meta.tone}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-2.5">
          {escalationReason === "security_flag" ? (
            <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-rose-400" />
          ) : (
            <UserCheck className="mt-0.5 h-5 w-5 shrink-0 text-amber-400" />
          )}
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-xs font-bold tracking-wide">{meta.label}</span>
              <span className="rounded bg-black/30 px-2 py-0.5 font-mono text-[10px]">
                action: {hitl.action_type}
              </span>
              <span className="rounded bg-black/30 px-2 py-0.5 font-mono text-[10px]">
                decision: {hitl.decision}
              </span>
            </div>
            <p className="mt-1 text-xs opacity-90">{meta.desc}</p>
          </div>
        </div>

        {mode === "replay" && canResetReplay && (
          <button
            type="button"
            onClick={handleResetClick}
            className="inline-flex items-center gap-1.5 rounded-lg border border-white/15 bg-black/30 px-2.5 py-1 text-xs font-medium text-slate-200 transition hover:bg-black/50"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            Reset Replay
          </button>
        )}
      </div>

      {isPending ? (
        <div className="mt-3 space-y-2.5 border-t border-white/10 pt-3">
          {mode === "live" && (
            <div className="flex flex-col gap-1.5 sm:flex-row sm:items-center">
              <label className="inline-flex items-center gap-1.5 font-mono text-[11px] opacity-90 sm:w-44">
                <KeyRound className="h-3.5 w-3.5 shrink-0" />
                X-Operator-Api-Key
              </label>
              <input
                type="password"
                value={operatorApiKey}
                onChange={(e) => onOperatorApiKeyChange(e.target.value)}
                placeholder="Required in Live Mode (leave empty to test 401 auth guard)"
                className="flex-1 rounded-lg border border-white/15 bg-black/35 px-3 py-1.5 font-mono text-xs text-slate-100 placeholder:text-slate-400 focus:border-cyan-400 focus:outline-none"
              />
            </div>
          )}

          <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center">
            <input
              type="text"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="Optional operator audit note (e.g., POD verified with Estafeta)..."
              className="flex-1 rounded-lg border border-white/15 bg-black/30 px-3 py-1.5 text-xs text-slate-100 placeholder:text-slate-400 focus:border-cyan-400 focus:outline-none"
            />
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={submitting}
                onClick={() => onDecide("APPROVED", note || "Approved by Mission Control operator.")}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-50"
              >
                <Check className="h-3.5 w-3.5" />
                Approve &amp; Execute
              </button>
              <button
                type="button"
                disabled={submitting}
                onClick={() => onDecide("REJECTED", note || "Rejected — no financial action executed.")}
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-400/50 bg-rose-500/20 px-3 py-1.5 text-xs font-semibold text-rose-100 transition hover:bg-rose-500/35 disabled:opacity-50"
              >
                <X className="h-3.5 w-3.5" />
                Reject (Skip Action)
              </button>
            </div>
          </div>
        </div>
      ) : (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-white/10 pt-2.5 font-mono text-[11px]">
          <span>
            Decided by <strong>{hitl.decided_by || "operator"}</strong> →{" "}
            <strong className={hitl.decision === "APPROVED" ? "text-emerald-300" : "text-rose-300"}>
              {hitl.decision}
            </strong>
            {hitl.decision === "REJECTED"
              ? " (EXECUTING_ACTION skipped — no row in executed_actions)"
              : " (Persisted deterministically in executed_actions ledger)"}
          </span>
          {hitl.decision_note && <span className="opacity-80">&ldquo;{hitl.decision_note}&rdquo;</span>}
        </div>
      )}
    </section>
  );
}
