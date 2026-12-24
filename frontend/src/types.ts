export type TicketState =
  | "RECEIVED"
  | "CLASSIFYING"
  | "RETRIEVING_POLICY"
  | "QUERYING_ORDER_MCP"
  | "POLICY_VALIDATION"
  | "NEEDS_HUMAN_APPROVAL"
  | "APPROVED"
  | "REJECTED"
  | "EXECUTING_ACTION"
  | "COMPLETED"
  | "FAILED";

export type EscalationReason =
  | "high_risk_refund"
  | "low_confidence_abstention"
  | "policy_conflict"
  | "security_flag";

export type TenantId = "tenant_mx" | "tenant_us";
export type LanguageCode = "es-MX" | "en-US";

export interface CitationRef {
  document_id: string;
  chunk_id: string;
}

export interface RetrievedChunk {
  chunk_id: string;
  document_id: string;
  tenant_id: string;
  language: string;
  title: string;
  section: string;
  content: string;
  vector_score: number;
  fts_score: number;
  rrf_score: number;
  vector_rank: number | null;
  fts_rank: number | null;
}

export interface StateTransitionRecord {
  from_state: string | null;
  to_state: TicketState;
  actor: string;
  metadata: Record<string, unknown>;
  latency_ms: number | null;
  created_at: string;
}

export interface MCPToolInvocationRecord {
  tool_name: string;
  arguments: Record<string, unknown>;
  result: Record<string, unknown>;
  latency_ms: number;
}

export interface MCPAuditRecord {
  tool_name: string;
  sanitized_params: Record<string, unknown>;
  rows_returned: number;
  latency_ms: number;
  status: string;
  error_code: string | null;
  created_at: string;
}

export interface HITLApprovalRecord {
  approval_id: string;
  ticket_id: string;
  tenant_id: string;
  action_type: string;
  proposed_payload: Record<string, unknown>;
  decision: "PENDING" | "APPROVED" | "REJECTED";
  decided_by: string | null;
  decision_note: string | null;
  decided_at: string | null;
  created_at: string;
}

export interface TokenUsage {
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  estimated_cost_usd: number;
}

export interface ExecutedActionRecord {
  action_id: string;
  ticket_id: string;
  tenant_id: string;
  trace_id: string;
  action_type: string;
  status: "EXECUTED";
  approved_by: string | null;
  payload: Record<string, unknown>;
  executed_at: string;
}

export interface TicketTraceResponse {
  ticket_id: string;
  trace_id: string;
  tenant_id: TenantId;
  customer_id: string;
  order_id: string | null;
  language: LanguageCode;
  subject: string;
  category: string | null;
  priority: string | null;
  sla_due_at: string | null;
  state: TicketState;
  escalation_reason: EscalationReason | null;
  resolution_summary: string | null;
  draft_customer_reply: string | null;
  verified_citations: CitationRef[];
  retrieved_chunks: RetrievedChunk[];
  mcp_tool_calls: MCPToolInvocationRecord[];
  mcp_audit_logs: MCPAuditRecord[];
  transitions: StateTransitionRecord[];
  hitl_approval: HITLApprovalRecord | null;
  executed_action?: ExecutedActionRecord | null;
  token_usage: TokenUsage;
  total_latency_ms: number;
  replayed_from_idempotency: boolean;
}

export interface ReplayScenario {
  id: string;
  badge: string;
  badgeTone: "amber" | "rose" | "emerald" | "cyan" | "violet";
  title: string;
  subtitle: string;
  customerMessage: string;
  trace: TicketTraceResponse;
}

export interface TicketCreatePayload {
  tenant_id: TenantId;
  customer_id: string;
  order_id: string | null;
  language: LanguageCode;
  subject: string;
  body: string;
}

export interface HITLDecisionPayload {
  decision: "APPROVED" | "REJECTED";
  operator_id: string;
  note?: string;
}
