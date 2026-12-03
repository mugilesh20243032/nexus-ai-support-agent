// Response shapes of the NEXUS endpoints (backend/app/schemas/nexus.py and api/operations.py).

export type Role = "employee" | "engineer" | "it_manager";
export type Risk = "R0" | "R1" | "R2" | "R3";

export interface Identity {
  id: string; organization_id: string; organization_name: string | null; name: string; email: string; role: Role;
  team: string | null; title: string | null; department: string | null; is_simulated: boolean;
}

export interface SkillRow { skill: string; proficiency: number; certified_until: string | null; requires_certification?: boolean; certified?: boolean }

export interface Engineer {
  id: string; name: string; email: string; team: string | null; title: string | null; availability: "available" | "busy" | "offline";
  max_concurrent: number; is_simulated: boolean; skills: SkillRow[]; active_assignments: number; resolved: number; history_score: number;
}

export interface Device {
  id: string; organization_id: string; owner_id: string | null; owner_name: string | null; hostname: string; os_type: string;
  os_version: string | null; model: string | null; environment: "simulated" | "host_probe" | "container"; status: string;
  last_seen_at: string | null; created_at: string; simulated: boolean;
}

export interface HealthNow { cpu: number | null; memory: number | null; disk: number | null; battery: number | null; uptime_hours?: number | null }
export interface Metric { cpu_usage: number | null; memory_usage: number | null; disk_usage: number | null; battery: number | null; source: string; collected_at: string }
export interface DeviceHealth { device_id: string; environment: string; status: string; source: string; current: HealthNow | null; error: string | null; history: Metric[] }

export interface Finding {
  id: string; agent: string; code: string; severity: "info" | "warning" | "critical"; summary: string;
  evidence: Record<string, unknown>; suggests: string[]; params: Record<string, unknown>;
}
export interface DiagnosticsResult { device_id: string; source?: string; results: Record<string, { source?: string; data?: unknown; error?: string } & Record<string, unknown>>; findings: Finding[] }

export interface Conversation {
  id: string; employee_id: string; device_id: string | null; incident_id: string | null; status: string;
  created_at: string; updated_at: string; run_id: string | null; run_status: string | null;
}
export interface ChatMessage { id: number; conversation_id: string; sender: "employee" | "assistant" | "system" | "engineer" | string; content: string; meta: Record<string, unknown>; created_at: string }
export interface SendResult { run_id: string | null; replayed?: boolean; note?: string; message_id?: number }

export interface Incident {
  id: string; organization_id: string; ticket_id: number | null; employee_id: string | null; employee_name: string | null;
  device_id: string | null; device_hostname: string | null; conversation_id: string | null; run_id: string | null; title: string;
  description: string; category: string | null; severity: string | null; status: string; resolution: string | null;
  root_cause: RootCause | null; required_skills: string[]; sla_due_at: string | null; resolved_at: string | null;
  created_at: string; updated_at: string; assigned_engineer: string | null;
}
export interface RootCauseIssue { issue_code: string; finding_ids: string[]; chunk_ids: string[]; explanation: string; confidence: number; method: "llm" | "rules"; params?: Record<string, unknown> }
export interface RootCause { issues: RootCauseIssue[]; summary?: string; method?: string; employee_explanation?: string; evidence_sufficient?: boolean; note?: string | null }

export interface Plan {
  id: string; incident_id: string; device_id: string; run_id: string | null; issue_code: string; action_id: string;
  params: Record<string, unknown>; risk_level: Risk; status: string; approval_id: number | null; created_at: string; updated_at: string;
  plan: { title?: string; impact?: string; prerequisites?: string[]; expected?: string[]; steps?: string[] } & Record<string, unknown>;
  rollback_plan: { steps?: string[] } & Record<string, unknown>;
  policy: { outcome?: string; reason?: string } & Record<string, unknown>;
  executions: { id?: string; status?: string; execution_mode?: string; output?: unknown; started_at?: string; idempotency_key?: string }[];
  verification: Verification | null; incident_title?: string | null; device_hostname?: string | null;
}
export interface VerificationCheck { check: string; expected: string; actual: unknown; passed: boolean; source?: string }
export interface Verification { id: string; incident_id: string; plan_id: string | null; device_id: string; checks: VerificationCheck[]; success: boolean; verified_by: string; verified_at: string }

export interface CandidateRow { name: string; eligible: boolean; score: number | null; factors?: Record<string, number>; excluded_because?: string[] }
export interface Assignment {
  id: string; incident_id: string; employee_id: string; engineer_name: string | null; incident_title: string | null;
  matching_score: number; breakdown: { candidates?: CandidateRow[]; weights?: Record<string, number>; required_skills?: string[] } & Record<string, unknown>;
  reason: string; status: string; attempt: number; response_note: string | null; assigned_at: string; accept_deadline: string | null; responded_at: string | null;
}
export interface TechTask {
  id: string; incident_id: string; assignment_id: string; employee_id: string; playbook: string; task_name: string; task_state: string;
  sequence: number; status: "pending" | "active" | "done" | "failed" | string; result: Record<string, unknown> | null; is_simulated: boolean;
  created_at: string; updated_at: string;
}

export interface NexusEvent {
  seq: number; event_id: string; event_type: string; run_id: string | null; incident_id: string | null; conversation_id: string | null;
  timestamp: string; data: Record<string, unknown>;
}

export interface Overview {
  incidents_by_status: Record<string, number>; incidents_by_category: Record<string, number>; open_incidents: number;
  resolved_autonomously: number; resolved_by_engineer: number; autonomous_resolution_rate: number; mean_time_to_resolve_s: number | null;
  sla_breaches: number; pending_approvals: number; active_runs: number; devices_by_status: Record<string, number>; conversations_24h: number;
}
export interface AgentStat { agent: string; label: string; started: number; completed: number; failed: number; last_at: string | null; avg_ms: number; active: boolean }
export interface AgentsView { agents: AgentStat[]; edges: [string, string][]; window_hours: number }
export interface EngineerLoad { id: string; name: string; team: string | null; availability: string; active: number; capacity: number; utilization: number; completed: number; declined: number; history_score: number; is_simulated: boolean }
export interface Simulation { mode: "automatic" | "interactive"; active_tasks: number; awaiting_acceptance: number; simulated_devices: number; note: string }
export interface Analytics {
  runs_by_status: Record<string, number>; runs: number; prompt_tokens: number; completion_tokens: number;
  node_latency: { node: string; count: number; avg_ms: number; max_ms: number; failures: number }[];
  tool_calls: { tool: string; status: string; count: number; avg_ms: number }[];
  approvals_by_status: Record<string, number>; policy_authorizations: Record<string, number>; plans_by_status: Record<string, number>;
  evaluation: { generated_at?: string; model?: string; scenarios?: number; metrics?: Record<string, number | null>; by_category?: Record<string, Record<string, number>> } | null;
}
