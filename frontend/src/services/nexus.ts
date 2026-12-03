import { createApiClient } from "../shared";
import { getIdentity } from "../nexus/identity";
import type {
  AgentsView, Analytics, Assignment, ChatMessage, Conversation, Device, DeviceHealth, DiagnosticsResult, Engineer, EngineerLoad,
  Identity, Incident, NexusEvent, Overview, Plan, SendResult, Simulation, TechTask, Verification,
} from "../types/nexus";
import type { Page } from "../types/api";

// Same-origin client; the acting identity travels as a header (the API key is added server-side by the proxy).
export const nx = createApiClient("/api/v1", {
  timeoutMs: 30_000,
  headers: (): Record<string, string> => {
    const id = getIdentity();
    return id ? { "X-Employee-Id": id } : {};
  },
});

function idem(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

export const nexusApi = {
  identities: () => nx.get<Identity[]>("/identities"),
  me: () => nx.get<Identity>("/me"),

  devices: (q: { limit?: number; offset?: number; q?: string } = {}) => nx.get<Page<Device>>("/devices", { limit: 50, ...q }),
  device: (id: string) => nx.get<Device>(`/devices/${id}`),
  deviceHealth: (id: string) => nx.get<DeviceHealth>(`/devices/${id}/health`),
  runDiagnostics: (id: string, checks?: string[]) => nx.post<DiagnosticsResult>(`/devices/${id}/diagnostics`, { checks: checks ?? null }),
  deviceRemediations: (id: string) => nx.get<Plan[]>(`/devices/${id}/remediations`),
  registerDevice: (body: { hostname: string; os_type: string; profile?: string; owner_id?: string }) => nx.post<Device>("/devices", body),

  conversations: () => nx.get<Page<Conversation>>("/conversations", { limit: 50 }),
  conversation: (id: string) => nx.get<Conversation>(`/conversations/${id}`),
  startConversation: (body: { device_id: string | null; message: string }) => nx.post<Conversation>("/conversations", body),
  messages: (id: string) => nx.get<ChatMessage[]>(`/conversations/${id}/messages`),
  sendMessage: (id: string, content: string, deviceId?: string | null) =>
    nx.request<SendResult>(`/conversations/${id}/messages`, { method: "POST", body: { content, device_id: deviceId ?? null }, headers: { "Idempotency-Key": idem() } }),

  incidents: (q: { status?: string; limit?: number } = {}) => nx.get<Page<Incident>>("/incidents", { limit: 50, ...q }),
  incident: (id: string) => nx.get<Incident>(`/incidents/${id}`),
  timeline: (id: string) => nx.get<(NexusEvent & { kind?: string })[]>(`/incidents/${id}/timeline`),
  incidentPlans: (id: string) => nx.get<Plan[]>(`/incidents/${id}/remediations`),
  incidentVerifications: (id: string) => nx.get<Verification[]>(`/incidents/${id}/verifications`),
  incidentAssignments: (id: string) => nx.get<Assignment[]>(`/incidents/${id}/assignments`),
  incidentTasks: (id: string) => nx.get<TechTask[]>(`/incidents/${id}/tasks`),
  escalate: (id: string, reason: string) => nx.post<Incident>(`/incidents/${id}/escalate`, { reason }),
  assign: (id: string, engineerId?: string) => nx.post<Assignment | null>(`/incidents/${id}/assign`, { engineer_id: engineerId ?? null }),

  plans: (q: { status?: string; risk?: string } = {}) => nx.get<Plan[]>("/remediations", q),
  plan: (id: string) => nx.get<Plan>(`/remediations/${id}`),
  approve: (id: string, note?: string) => nx.post<{ plan_id: string; decision: string; run_id: string }>(`/remediations/${id}/approve`, { note: note || null }),
  reject: (id: string, note?: string) => nx.post<{ plan_id: string; decision: string; run_id: string }>(`/remediations/${id}/reject`, { note: note || null }),

  engineers: () => nx.get<Engineer[]>("/engineers"),
  setAvailability: (id: string, availability: Engineer["availability"]) => nx.patch<Engineer>(`/engineers/${id}/availability`, { availability }),
  assignments: (q: { status?: string } = {}) => nx.get<Assignment[]>("/assignments", q),
  acceptAssignment: (id: string) => nx.post<Assignment>(`/assignments/${id}/accept`, {}),
  rejectAssignment: (id: string, note?: string) => nx.post<Assignment | null>(`/assignments/${id}/reject`, { note: note || null }),
  tasks: () => nx.get<TechTask[]>("/technician-tasks"),
  advanceTask: (id: string) => nx.post<Record<string, unknown>>(`/technician-tasks/${id}/advance`),

  overview: () => nx.get<Overview>("/operations/overview"),
  agents: () => nx.get<AgentsView>("/operations/agents"),
  recentEvents: (limit = 40) => nx.get<NexusEvent[]>("/operations/events/recent", { limit }),
  engineerLoad: () => nx.get<EngineerLoad[]>("/operations/engineers"),
  simulation: () => nx.get<Simulation>("/operations/simulation"),
  setSimulation: (mode: Simulation["mode"]) => nx.request<Simulation>("/operations/simulation", { method: "PUT", body: { mode } }),
  setSettings: (body: Record<string, unknown>) => nx.patch<Record<string, unknown>>("/operations/settings", body),
  analytics: () => nx.get<Analytics>("/operations/analytics"),

  /** SSE URLs. EventSource can't send headers, so the identity goes in ?as_employee (read-only streams only). */
  streamUrl: (path: string) => {
    const id = getIdentity();
    return nx.url(path) + (id ? `?as_employee=${encodeURIComponent(id)}` : "");
  },
};
