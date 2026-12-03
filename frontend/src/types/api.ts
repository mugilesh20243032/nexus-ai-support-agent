// Mirrors backend/app/schemas (Pydantic). Keep in sync when the API changes.

export type TicketStatus = "open" | "in_progress" | "waiting_approval" | "escalated" | "resolved" | "closed";
export type RunStatus = "queued" | "running" | "waiting_approval" | "completed" | "rejected" | "failed" | "insufficient_evidence";
export type Category = "billing" | "login" | "bug" | "outage" | "feature_request" | "account" | "security";
export type Urgency = "low" | "medium" | "high" | "critical";
export type Action = "close_ticket" | "send_customer_reply" | "escalate_ticket" | "none";

export interface Page<T> { items: T[]; total: number; limit: number; offset: number }

export interface Ticket {
  id: number;
  subject: string;
  body: string;
  customer_email: string;
  channel: string;
  status: TicketStatus;
  category: Category | null;
  urgency: Urgency | null;
  severity: string | null;
  assignee: string | null;
  escalation_team: string | null;
  created_at: string;
  updated_at: string;
  latest_run_id: string | null;
  latest_run_status: RunStatus | null;
}

export interface TicketCreate { subject: string; body: string; customer_email: string; channel: "web" | "email" | "chat" | "phone" }

export interface Evidence { chunk_id: string; doc_id: string; title: string; section: string; text: string; score: number }

export interface Classification { category: Category; urgency: Urgency; severity: string; confidence: number; reason: string }
export interface Investigation { summary: string; likely_cause: string; evidence_ids: string[]; confidence: number }
export interface Resolution {
  customer_reply: string; internal_steps: string[]; proposed_action: Action; action_reason: string; cited_chunk_ids: string[]; team?: string;
}

export interface RunResult {
  classification?: Classification;
  evidence?: Evidence[];
  retrieval_status?: "ok" | "insufficient";
  investigation?: Investigation | null;
  resolution?: Resolution;
  grounded?: boolean;
  policy_notes?: string[];
  approval_id?: number | null;
  decision?: "approve" | "reject" | null;
  action_result?: Record<string, unknown> | null;
  final_status?: RunStatus;
}

export interface Approval {
  id: number; run_id: string; ticket_id: number; action: Action; status: "pending" | "approved" | "rejected" | "consumed";
  payload: { customer_reply?: string; internal_steps?: string[]; action_reason?: string; cited_chunk_ids?: string[] };
  decided_by: string | null; decision_note: string | null; decided_at: string | null; created_at: string;
  ticket_subject?: string | null; ticket_urgency?: Urgency | null;
}

export interface ToolCall {
  id: number; tool: string; arguments: Record<string, unknown>; status: "succeeded" | "failed" | "denied";
  result: Record<string, unknown> | null; error: string | null; approval_id: number | null; duration_ms: number; created_at: string;
}

export interface Run {
  id: string; ticket_id: number; status: RunStatus; current_node: string | null; result: RunResult | null; error: string | null;
  trace_id: string | null; trace_url: string | null; model: string | null; prompt_tokens: number; completion_tokens: number;
  created_at: string; updated_at: string; pending_approval: Approval | null; tool_calls: ToolCall[];
}

export interface TicketEvent { id: number; ticket_id: number; run_id: string | null; actor: string; kind: string; data: Record<string, unknown>; created_at: string }
export interface OutboxMessage { id: number; ticket_id: number; approval_id: number; to_address: string; subject: string; body: string; created_at: string }

export interface Stats {
  open_tickets: number; urgent_tickets: number; pending_approvals: number; escalated: number; resolved: number;
  by_status: Record<string, number>; by_category: Record<string, number>; by_urgency: Record<string, number>; runs_by_status: Record<string, number>;
}

export interface Meta {
  workflow: { id: string; label: string }[]; model: string; write_protected: boolean;
  nexus_workflow?: { id: string; label: string; agent: string }[]; host_probe?: boolean;
}
