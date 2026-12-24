import { useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Cpu,
  Globe,
  MessageSquareText,
  Play,
  Radio,
  Send,
  Shield,
  Sparkles,
} from "lucide-react";
import {
  ApiHttpError,
  checkApiHealth,
  getApiBaseLabel,
  getDefaultDemoOperatorKey,
  submitLiveHitlDecision,
  submitLiveTicket,
} from "./api";
import { BenchmarkStrip } from "./components/BenchmarkStrip";
import { EvidenceGrid } from "./components/EvidenceGrid";
import { HitlPanel } from "./components/HitlPanel";
import { StateTimeline } from "./components/StateTimeline";
import { GOLDEN_60_BENCHMARK, REPLAY_SCENARIOS } from "./data/replayTraces";
import type { LanguageCode, TenantId, TicketTraceResponse } from "./types";

const CUSTOMERS_BY_TENANT: Record<TenantId, { id: string; label: string; orders: string[] }[]> = {
  tenant_mx: [
    {
      id: "CUST-MX-01",
      label: "Ana García (CUST-MX-01 · VIP)",
      orders: ["ORD-MX-1001", "ORD-MX-1002", "ORD-MX-1003"],
    },
    {
      id: "CUST-MX-02",
      label: "Carlos Hernández (CUST-MX-02)",
      orders: ["ORD-MX-1003", "ORD-MX-1004", "ORD-MX-1001"],
    },
  ],
  tenant_us: [
    { id: "CUST-US-01", label: "Emily Carter (CUST-US-01 · VIP)", orders: ["ORD-US-2001", "ORD-US-2002"] },
    { id: "CUST-US-02", label: "Marcus Brooks (CUST-US-02)", orders: ["ORD-US-2002", "ORD-US-2001"] },
  ],
};

function badgeToneClass(tone: "amber" | "rose" | "emerald" | "cyan" | "violet"): string {
  switch (tone) {
    case "amber":
      return "bg-amber-500/15 text-amber-300 border-amber-500/30";
    case "rose":
      return "bg-rose-500/15 text-rose-300 border-rose-500/30";
    case "emerald":
      return "bg-emerald-500/15 text-emerald-300 border-emerald-500/30";
    case "cyan":
      return "bg-cyan-500/15 text-cyan-300 border-cyan-500/30";
    case "violet":
      return "bg-violet-500/15 text-violet-300 border-violet-500/30";
  }
}

function getDraftStatusLabel(trace: TicketTraceResponse): { text: string; tone: string } {
  if (trace.hitl_approval?.decision === "APPROVED") {
    return { text: "Approved & executed by operator", tone: "text-emerald-300" };
  }
  if (trace.hitl_approval?.decision === "REJECTED") {
    return { text: "Rejected by operator — no action executed", tone: "text-rose-300" };
  }
  if (trace.state === "COMPLETED" && !trace.hitl_approval) {
    return { text: "Auto-sent with verified citations", tone: "text-emerald-300" };
  }
  if (trace.state === "FAILED") {
    return { text: "Execution failed after retries", tone: "text-rose-300" };
  }
  return { text: "Held pending operator decision", tone: "text-amber-300" };
}

export default function App() {
  const [mode, setMode] = useState<"replay" | "live">("replay");
  const [apiHealthy, setApiHealthy] = useState<boolean | null>(null);

  // Replay state (allows interactive Approve/Reject simulation without mutating source constants)
  const [selectedScenarioId, setSelectedScenarioId] = useState<string>(REPLAY_SCENARIOS[0].id);
  const [replayOverrides, setReplayOverrides] = useState<Record<string, TicketTraceResponse>>({});

  // Live mode state
  const [tenantId, setTenantId] = useState<TenantId>("tenant_mx");
  const [customerId, setCustomerId] = useState<string>("CUST-MX-01");
  const [orderId, setOrderId] = useState<string>("ORD-MX-1001");
  const [subject, setSubject] = useState<string>("Paquete marcado entregado pero no llegó");
  const [body, setBody] = useState<string>(
    "La guía de Estafeta de ORD-MX-1001 dice entregado pero no es cierto, jamás llegó ni lo dejaron en caseta."
  );
  const [operatorApiKey, setOperatorApiKey] = useState<string>(getDefaultDemoOperatorKey);
  const [liveTrace, setLiveTrace] = useState<TicketTraceResponse | null>(null);
  const [liveCustomerMessage, setLiveCustomerMessage] = useState<string>("");
  const [loading, setLoading] = useState(false);
  const [hitlSubmitting, setHitlSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const language: LanguageCode = tenantId === "tenant_mx" ? "es-MX" : "en-US";

  useEffect(() => {
    if (mode === "live") {
      void checkApiHealth().then(setApiHealthy);
    }
  }, [mode]);

  const activeScenario = useMemo(
    () => REPLAY_SCENARIOS.find((s) => s.id === selectedScenarioId) ?? REPLAY_SCENARIOS[0],
    [selectedScenarioId]
  );

  const activeTrace: TicketTraceResponse =
    mode === "live" && liveTrace
      ? liveTrace
      : replayOverrides[activeScenario.id] ?? activeScenario.trace;

  const displayedMessage =
    mode === "live" && liveTrace ? liveCustomerMessage : activeScenario.customerMessage;

  const draftStatus = getDraftStatusLabel(activeTrace);

  function handleTenantChange(nextTenant: TenantId) {
    setTenantId(nextTenant);
    const firstCustomer = CUSTOMERS_BY_TENANT[nextTenant][0];
    setCustomerId(firstCustomer.id);
    setOrderId(firstCustomer.orders[0]);
  }

  function loadScenarioIntoLiveForm(scenarioId: string) {
    const sc = REPLAY_SCENARIOS.find((s) => s.id === scenarioId);
    if (!sc) return;
    setTenantId(sc.trace.tenant_id);
    setCustomerId(sc.trace.customer_id);
    setOrderId(sc.trace.order_id ?? "");
    setSubject(sc.trace.subject);
    setBody(sc.customerMessage);
    setErrorMsg(null);
  }

  async function handleLiveSubmit(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    setLoading(true);
    try {
      const idemKey = `ui-live-${crypto.randomUUID()}`;
      const res = await submitLiveTicket(
        {
          tenant_id: tenantId,
          customer_id: customerId,
          order_id: orderId.trim() || null,
          language,
          subject: subject.trim(),
          body: body.trim(),
        },
        idemKey
      );
      setLiveTrace(res);
      setLiveCustomerMessage(body.trim());
      setApiHealthy(true);
    } catch (err) {
      if (err instanceof ApiHttpError && err.status >= 400 && err.status < 500) {
        // Backend is healthy; display exact 4xx validation/auth/rate-limit error without flipping offline
        setApiHealthy(true);
        setErrorMsg(`HTTP ${err.status}: ${err.message}`);
      } else {
        const message = err instanceof Error ? err.message : "Failed to reach FastAPI backend";
        setErrorMsg(
          `Backend unreachable or server error (${message}). You can switch to Instant Replay Mode anytime.`
        );
        setApiHealthy(false);
      }
    } finally {
      setLoading(false);
    }
  }

  async function handleHitlDecision(decision: "APPROVED" | "REJECTED", note: string) {
    if (!activeTrace.hitl_approval) return;

    if (mode === "replay") {
      const nowIso = new Date().toISOString();
      const simulatedActionId = crypto.randomUUID();
      const extraTransitions =
        decision === "APPROVED"
          ? [
              {
                from_state: "NEEDS_HUMAN_APPROVAL",
                to_state: "APPROVED" as const,
                actor: "human_operator",
                metadata: { operator_id: "demo_supervisor", note },
                latency_ms: 0,
                created_at: nowIso,
              },
              {
                from_state: "APPROVED",
                to_state: "EXECUTING_ACTION" as const,
                actor: "system",
                metadata: {
                  executed_action: activeTrace.hitl_approval.action_type,
                  action_id: simulatedActionId,
                  executed_deterministically_by: "fastapi_service",
                },
                latency_ms: 2,
                created_at: nowIso,
              },
              {
                from_state: "EXECUTING_ACTION",
                to_state: "COMPLETED" as const,
                actor: "system",
                metadata: { resolution: "approved_and_executed", action_id: simulatedActionId },
                latency_ms: 0,
                created_at: nowIso,
              },
            ]
          : [
              {
                from_state: "NEEDS_HUMAN_APPROVAL",
                to_state: "REJECTED" as const,
                actor: "human_operator",
                metadata: { operator_id: "demo_supervisor", note },
                latency_ms: 0,
                created_at: nowIso,
              },
              {
                from_state: "REJECTED",
                to_state: "COMPLETED" as const,
                actor: "system",
                metadata: { resolution: "rejected_by_human_no_action_executed" },
                latency_ms: 0,
                created_at: nowIso,
              },
            ];

      const updated: TicketTraceResponse = {
        ...activeTrace,
        state: "COMPLETED",
        resolution_summary:
          decision === "APPROVED"
            ? `Approved by demo_supervisor; executed ${activeTrace.hitl_approval.action_type}.`
            : "Rejected by demo_supervisor; no financial action executed.",
        transitions: [...activeTrace.transitions, ...extraTransitions],
        hitl_approval: {
          ...activeTrace.hitl_approval,
          decision,
          decided_by: "demo_supervisor",
          decision_note: note,
          decided_at: nowIso,
        },
        executed_action:
          decision === "APPROVED"
            ? {
                action_id: simulatedActionId,
                ticket_id: activeTrace.ticket_id,
                tenant_id: activeTrace.tenant_id,
                trace_id: activeTrace.trace_id,
                action_type: activeTrace.hitl_approval.action_type,
                status: "EXECUTED",
                approved_by: "demo_supervisor",
                payload: { decision_note: note },
                executed_at: nowIso,
              }
            : null,
      };

      setReplayOverrides((prev) => ({ ...prev, [activeScenario.id]: updated }));
      return;
    }

    // Live Mode real authenticated FastAPI HITL call with Idempotency-Key + X-Operator-Api-Key
    setHitlSubmitting(true);
    setErrorMsg(null);
    try {
      const updated = await submitLiveHitlDecision(
        activeTrace.ticket_id,
        { decision, operator_id: "sandbox_operator", note },
        `ui-hitl-${activeTrace.ticket_id}-${decision}`,
        operatorApiKey
      );
      setLiveTrace(updated);
      setApiHealthy(true);
    } catch (err) {
      if (err instanceof ApiHttpError && err.status >= 400 && err.status < 500) {
        setApiHealthy(true);
        setErrorMsg(`HTTP ${err.status}: ${err.message}`);
      } else {
        setErrorMsg(err instanceof Error ? err.message : "Failed to submit HITL decision");
        setApiHealthy(false);
      }
    } finally {
      setHitlSubmitting(false);
    }
  }

  function handleResetReplay() {
    setReplayOverrides((prev) => {
      const next = { ...prev };
      delete next[activeScenario.id];
      return next;
    });
  }

  return (
    <div className="min-h-screen bg-[#070B14] text-slate-100">
      {/* Top Command Bar */}
      <header className="sticky top-0 z-20 border-b border-slate-800/90 bg-[#070B14]/90 backdrop-blur">
        <div className="mx-auto flex max-w-[1520px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl border border-cyan-500/40 bg-cyan-500/15 text-cyan-300">
              <Shield className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-sm font-bold tracking-tight text-white sm:text-base">
                  ResolveGuard <span className="font-normal text-slate-400">/ Mission Control</span>
                </h1>
                <span className="hidden rounded-md border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300 md:inline">
                  SafePG-MCP · RLS · HITL Auth
                </span>
              </div>
              <p className="text-[11px] text-slate-400">
                Bilingual (ES-MX / EN-US) Support Triage &amp; Safe-Data Operations Platform
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <div className="hidden items-center gap-2 font-mono text-[11px] text-slate-300 lg:flex">
              <span className="rounded-lg border border-slate-800 bg-[#0E1526] px-2.5 py-1">
                Offline CI 60:{" "}
                <strong className="text-emerald-300">{GOLDEN_60_BENCHMARK.v2OverallPct}%</strong>
              </span>
              <span className="rounded-lg border border-slate-800 bg-[#0E1526] px-2.5 py-1">
                Adversarial Block: <strong className="text-cyan-300">100%</strong>
              </span>
              <span className="rounded-lg border border-slate-800 bg-[#0E1526] px-2.5 py-1">
                Live Gemini:{" "}
                <strong className="text-amber-300">{GOLDEN_60_BENCHMARK.liveCostPer1kUsd}/1k</strong>
              </span>
            </div>

            {/* Mode Toggle */}
            <div className="inline-flex rounded-xl border border-slate-800 bg-[#0E1526] p-1">
              <button
                type="button"
                onClick={() => {
                  setMode("replay");
                  setErrorMsg(null);
                }}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  mode === "replay"
                    ? "bg-cyan-500 text-slate-950"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Play className="h-3.5 w-3.5" />
                Instant Replay
              </button>
              <button
                type="button"
                onClick={() => setMode("live")}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  mode === "live"
                    ? "bg-emerald-500 text-slate-950"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Radio className="h-3.5 w-3.5" />
                Live API
              </button>
            </div>
          </div>
        </div>
      </header>

      {/* Main Workspace Grid */}
      <main className="mx-auto grid max-w-[1520px] grid-cols-1 gap-5 px-4 py-5 sm:px-6 lg:grid-cols-12">
        {/* LEFT RAIL: Replay Scenario Selector OR Live Ticket Composer */}
        <aside className="space-y-4 lg:col-span-4">
          {mode === "replay" ? (
            <section className="rounded-xl border border-slate-800 bg-[#0E1526] p-4">
              <div className="mb-3 flex items-center justify-between">
                <h2 className="text-xs font-semibold tracking-wider text-slate-200 uppercase">
                  6 Curated Bilingual Traces (0 ms)
                </h2>
                <span className="font-mono text-[10px] text-cyan-300">Zero Cold Starts</span>
              </div>

              <div className="space-y-2.5">
                {REPLAY_SCENARIOS.map((sc) => {
                  const selected = sc.id === selectedScenarioId;
                  return (
                    <button
                      key={sc.id}
                      type="button"
                      onClick={() => setSelectedScenarioId(sc.id)}
                      className={`w-full rounded-xl border p-3 text-left transition ${
                        selected
                          ? "border-cyan-400/70 bg-cyan-500/10 shadow-[0_0_24px_rgba(34,211,238,0.08)]"
                          : "border-slate-800 bg-[#090F1E] hover:border-slate-700 hover:bg-slate-900/70"
                      }`}
                    >
                      <div className="mb-1 flex items-center justify-between gap-2">
                        <span
                          className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${badgeToneClass(
                            sc.badgeTone
                          )}`}
                        >
                          {sc.badge}
                        </span>
                        <span className="font-mono text-[10px] text-slate-500">
                          {sc.trace.language}
                        </span>
                      </div>
                      <div className="text-xs font-semibold text-slate-100">{sc.title}</div>
                      <div className="mt-0.5 text-[11px] text-slate-400">{sc.subtitle}</div>
                    </button>
                  );
                })}
              </div>
            </section>
          ) : (
            <section className="rounded-xl border border-slate-800 bg-[#0E1526] p-4">
              <div className="mb-3 flex items-center justify-between gap-2">
                <h2 className="text-xs font-semibold tracking-wider text-slate-200 uppercase">
                  Send Live Ticket to FastAPI
                </h2>
                <span
                  className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 font-mono text-[10px] ${
                    apiHealthy === true
                      ? "bg-emerald-500/15 text-emerald-300"
                      : apiHealthy === false
                      ? "bg-rose-500/15 text-rose-300"
                      : "bg-slate-800 text-slate-400"
                  }`}
                >
                  <span className="h-1.5 w-1.5 rounded-full bg-current" />
                  {apiHealthy === true
                    ? "API Online"
                    : apiHealthy === false
                    ? "API Offline"
                    : "Checking..."}
                </span>
              </div>

              <p className="mb-3 font-mono text-[10px] text-slate-400">
                Endpoint: {getApiBaseLabel()} · Rate limit: 5/hr per IP
              </p>

              {/* Quick preset loaders for Live testing */}
              <div className="mb-3 flex flex-wrap gap-1.5">
                {REPLAY_SCENARIOS.slice(0, 4).map((sc) => (
                  <button
                    key={sc.id}
                    type="button"
                    onClick={() => loadScenarioIntoLiveForm(sc.id)}
                    className="rounded-md border border-slate-700 bg-slate-900 px-2 py-1 font-mono text-[10px] text-slate-300 transition hover:border-cyan-500/50 hover:text-cyan-200"
                  >
                    Preset: {sc.badge}
                  </button>
                ))}
              </div>

              <form onSubmit={handleLiveSubmit} className="space-y-3">
                <div className="grid grid-cols-2 gap-2.5">
                  <div>
                    <label className="mb-1 block text-[11px] font-medium text-slate-400">
                      Store (RLS Tenant)
                    </label>
                    <select
                      value={tenantId}
                      onChange={(e) => handleTenantChange(e.target.value as TenantId)}
                      className="w-full rounded-lg border border-slate-700 bg-[#080D19] px-2.5 py-2 text-xs text-slate-100 focus:border-cyan-400 focus:outline-none"
                    >
                      <option value="tenant_mx">TecnoNorte MX (es-MX)</option>
                      <option value="tenant_us">NorthGear US (en-US)</option>
                    </select>
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] font-medium text-slate-400">
                      Authenticated Customer
                    </label>
                    <select
                      value={customerId}
                      onChange={(e) => setCustomerId(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-[#080D19] px-2.5 py-2 text-xs text-slate-100 focus:border-cyan-400 focus:outline-none"
                    >
                      {CUSTOMERS_BY_TENANT[tenantId].map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.label}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-medium text-slate-400">
                    Order ID (optional — try another customer&apos;s order to test IDOR!)
                  </label>
                  <input
                    type="text"
                    value={orderId}
                    onChange={(e) => setOrderId(e.target.value)}
                    placeholder="e.g. ORD-MX-1001"
                    className="w-full rounded-lg border border-slate-700 bg-[#080D19] px-3 py-2 font-mono text-xs text-slate-100 focus:border-cyan-400 focus:outline-none"
                  />
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-medium text-slate-400">
                    Subject
                  </label>
                  <input
                    type="text"
                    required
                    maxLength={200}
                    value={subject}
                    onChange={(e) => setSubject(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-[#080D19] px-3 py-2 text-xs text-slate-100 focus:border-cyan-400 focus:outline-none"
                  />
                </div>

                <div>
                  <div className="mb-1 flex items-center justify-between text-[11px] text-slate-400">
                    <label className="font-medium">Ticket Message</label>
                    <span className="font-mono text-[10px]">{body.length} / 1000</span>
                  </div>
                  <textarea
                    required
                    rows={4}
                    maxLength={1000}
                    value={body}
                    onChange={(e) => setBody(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-[#080D19] px-3 py-2 text-xs leading-relaxed text-slate-100 focus:border-cyan-400 focus:outline-none"
                  />
                </div>

                <button
                  type="submit"
                  disabled={loading}
                  className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-emerald-500 px-4 py-2.5 text-xs font-bold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-50"
                >
                  <Send className="h-3.5 w-3.5" />
                  {loading ? "Running State Machine + SafePG-MCP..." : "Run Live Triage"}
                </button>
              </form>

              {errorMsg && (
                <div className="mt-3 flex items-start gap-2 rounded-lg border border-rose-500/40 bg-rose-500/10 p-2.5 text-xs text-rose-200">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
                  <span>{errorMsg}</span>
                </div>
              )}
            </section>
          )}

          {/* Security Boundary Quick Reference */}
          <section className="rounded-xl border border-slate-800/80 bg-[#0A101E] p-4 text-[11px] text-slate-400">
            <div className="mb-2 flex items-center gap-1.5 font-mono text-[11px] font-semibold text-slate-200">
              <Sparkles className="h-3.5 w-3.5 text-cyan-400" />
              Active Security Boundaries
            </div>
            <ul className="space-y-1.5 leading-relaxed">
              <li>
                • <strong className="text-slate-200">2 Postgres Roles:</strong>{" "}
                <code>read_only_agent</code> (<code>security_invoker</code> views + RLS + 2s
                timeout) &amp; <code>mcp_audit_writer</code> (append-only <code>INSERT</code>).
              </li>
              <li>
                • <strong className="text-slate-200">In-Process SafePG-MCP:</strong> Not mounted on
                any public path; server enforces HMAC context + <code>max_tool_calls=3</code> per{" "}
                <code>trace_id</code>.
              </li>
              <li>
                • <strong className="text-slate-200">Authenticated HITL + Ledger:</strong>{" "}
                <code>X-Operator-Api-Key</code> required for HITL decisions;{" "}
                <code>executed_actions</code> enforces <code>UNIQUE(ticket_id)</code> in Postgres.
              </li>
            </ul>
          </section>
        </aside>

        {/* RIGHT MAIN PANE: Execution Trace Inspector */}
        <div className="space-y-4 lg:col-span-8">
          {/* Trace Header Strip */}
          <section className="rounded-xl border border-slate-800 bg-[#0E1526] p-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className="flex flex-wrap items-center gap-2 font-mono text-xs">
                  <span className="font-bold text-white">{activeTrace.ticket_id}</span>
                  <span className="rounded bg-slate-800 px-2 py-0.5 text-[10px] text-cyan-300">
                    <Globe className="mr-1 inline h-3 w-3" />
                    {activeTrace.tenant_id} ({activeTrace.language})
                  </span>
                  {activeTrace.category && (
                    <span className="rounded bg-slate-800 px-2 py-0.5 text-[10px] text-slate-300">
                      {activeTrace.category}
                    </span>
                  )}
                  {activeTrace.priority && (
                    <span className="rounded bg-slate-800 px-2 py-0.5 text-[10px] text-amber-300 uppercase">
                      {activeTrace.priority}
                    </span>
                  )}
                </div>
                <h2 className="mt-1.5 text-sm font-semibold text-slate-100">
                  {activeTrace.subject}
                </h2>
                <p className="mt-1 font-mono text-[10.5px] text-slate-500">
                  trace_id: {activeTrace.trace_id}
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2 font-mono text-[11px]">
                <span className="inline-flex items-center gap-1 rounded-lg border border-slate-800 bg-[#080D19] px-2.5 py-1 text-slate-300">
                  <Activity className="h-3.5 w-3.5 text-cyan-400" />
                  {activeTrace.total_latency_ms} ms
                </span>
                <span className="inline-flex items-center gap-1 rounded-lg border border-slate-800 bg-[#080D19] px-2.5 py-1 text-slate-300">
                  <Cpu className="h-3.5 w-3.5 text-indigo-400" />
                  {activeTrace.token_usage.total_tokens} tok · $
                  {activeTrace.token_usage.estimated_cost_usd.toFixed(6)}
                </span>
              </div>
            </div>

            {/* Incoming Customer Ticket Box */}
            <div className="mt-3 rounded-lg border border-slate-800/80 bg-[#080D19] p-3">
              <div className="mb-1 font-mono text-[10px] tracking-wider text-slate-500 uppercase">
                Untrusted Inbound Ticket (&lt;customer_ticket&gt;)
              </div>
              <p className="text-xs leading-relaxed text-slate-200">{displayedMessage}</p>
            </div>
          </section>

          {/* State Machine Timeline */}
          <StateTimeline
            transitions={activeTrace.transitions}
            currentState={activeTrace.state}
          />

          {/* Interactive HITL Panel (shown whenever ticket has a HITL record) */}
          {activeTrace.hitl_approval && (
            <HitlPanel
              hitl={activeTrace.hitl_approval}
              escalationReason={activeTrace.escalation_reason}
              mode={mode}
              submitting={hitlSubmitting}
              canResetReplay={Boolean(replayOverrides[activeScenario.id])}
              operatorApiKey={operatorApiKey}
              onOperatorApiKeyChange={setOperatorApiKey}
              onDecide={handleHitlDecision}
              onResetReplay={handleResetReplay}
            />
          )}

          {/* Executed Action DB Ledger Banner */}
          {activeTrace.executed_action && (
            <section className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-500/35 bg-emerald-500/10 px-4 py-3 font-mono text-[11px] text-emerald-200">
              <div className="flex items-center gap-2">
                <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
                <span>
                  <strong>executed_actions</strong> ledger persisted:{" "}
                  <code className="text-white">{activeTrace.executed_action.action_type}</code> ·
                  approved_by=<code>{activeTrace.executed_action.approved_by}</code>
                </span>
              </div>
              <span className="text-[10px] opacity-80">
                action_id={activeTrace.executed_action.action_id.slice(0, 8)}… · UNIQUE(ticket_id)
              </span>
            </section>
          )}

          {/* Grounded Draft Customer Reply */}
          {activeTrace.draft_customer_reply && (
            <section className="rounded-xl border border-slate-800 bg-[#0E1526] p-4">
              <div className="mb-2 flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <MessageSquareText className="h-4 w-4 text-emerald-400" />
                  <h2 className="text-xs font-semibold tracking-wider text-slate-200 uppercase">
                    Grounded Customer Reply Draft
                  </h2>
                </div>
                <span className={`font-mono text-[10px] ${draftStatus.tone}`}>
                  {draftStatus.text}
                </span>
              </div>
              <p className="rounded-lg border border-slate-800 bg-[#080D19] p-3 text-xs leading-relaxed text-slate-200">
                {activeTrace.draft_customer_reply}
              </p>
            </section>
          )}

          {/* 2-Column Evidence Grid: SafePG-MCP + Hybrid RAG */}
          <EvidenceGrid trace={activeTrace} />

          {/* Golden 60 Benchmark Strip */}
          <BenchmarkStrip />
        </div>
      </main>
    </div>
  );
}
