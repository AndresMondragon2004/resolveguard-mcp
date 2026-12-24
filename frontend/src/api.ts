import type {
  HITLDecisionPayload,
  TicketCreatePayload,
  TicketTraceResponse,
} from "./types";

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");

export function getApiBaseLabel(): string {
  return API_BASE || "Local Proxy (/api -> localhost:8000)";
}

export async function checkApiHealth(): Promise<boolean> {
  try {
    const res = await fetch(`${API_BASE}/health`, {
      signal: AbortSignal.timeout(4000),
    });
    return res.ok;
  } catch {
    return false;
  }
}

export async function submitLiveTicket(
  payload: TicketCreatePayload,
  idempotencyKey: string
): Promise<TicketTraceResponse> {
  const res = await fetch(`${API_BASE}/api/v1/tickets`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": idempotencyKey,
    },
    body: JSON.stringify(payload),
  });

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const err = (await res.json()) as { detail?: string };
      if (err.detail) detail = err.detail;
    } catch {
      // ignore non-json body
    }
    throw new Error(detail);
  }

  return (await res.json()) as TicketTraceResponse;
}

export async function submitLiveHitlDecision(
  ticketId: string,
  payload: HITLDecisionPayload,
  idempotencyKey: string
): Promise<TicketTraceResponse> {
  const res = await fetch(`${API_BASE}/api/v1/hitl/${encodeURIComponent(ticketId)}/decision`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": idempotencyKey,
    },
    body: JSON.stringify(payload),
  });

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const err = (await res.json()) as { detail?: string };
      if (err.detail) detail = err.detail;
    } catch {
      // ignore
    }
    throw new Error(detail);
  }

  return (await res.json()) as TicketTraceResponse;
}
