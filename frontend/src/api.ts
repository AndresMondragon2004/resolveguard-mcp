import type {
  HITLDecisionPayload,
  TicketCreatePayload,
  TicketTraceResponse,
} from "./types";

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");

export class ApiHttpError extends Error {
  readonly status: number;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiHttpError";
    this.status = status;
  }
}

export function getApiBaseLabel(): string {
  return API_BASE || "Local Proxy (/api -> localhost:8000)";
}

export function getDefaultDemoOperatorKey(): string {
  return (import.meta.env.VITE_DEMO_OPERATOR_KEY ?? "").trim();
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

async function parseErrorDetail(res: Response): Promise<string> {
  let detail = `HTTP ${res.status}`;
  try {
    const err = (await res.json()) as { detail?: string };
    if (err.detail) detail = err.detail;
  } catch {
    // ignore non-json body
  }
  return detail;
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
    throw new ApiHttpError(res.status, await parseErrorDetail(res));
  }

  return (await res.json()) as TicketTraceResponse;
}

export async function submitLiveHitlDecision(
  ticketId: string,
  payload: HITLDecisionPayload,
  idempotencyKey: string,
  operatorApiKey: string
): Promise<TicketTraceResponse> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "Idempotency-Key": idempotencyKey,
  };
  if (operatorApiKey.trim()) {
    headers["X-Operator-Api-Key"] = operatorApiKey.trim();
  }

  const res = await fetch(`${API_BASE}/api/v1/hitl/${encodeURIComponent(ticketId)}/decision`, {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  });

  if (!res.ok) {
    throw new ApiHttpError(res.status, await parseErrorDetail(res));
  }

  return (await res.json()) as TicketTraceResponse;
}
