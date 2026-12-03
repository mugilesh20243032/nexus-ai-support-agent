import { createApiClient } from "../shared";
import type { Approval, Meta, OutboxMessage, Page, Run, Stats, Ticket, TicketCreate, TicketEvent } from "../types/api";

// Same-origin: nginx (prod) / Vite (dev) proxy /api and attach the API key server-side. No secrets in the bundle.
export const http = createApiClient("/api/v1", { timeoutMs: 20_000 });

export interface TicketQuery { status?: string; category?: string; urgency?: string; q?: string; sort?: string; order?: "asc" | "desc"; limit?: number; offset?: number }

export const api = {
  meta: () => http.get<Meta>("/meta"),
  stats: () => http.get<Stats>("/stats"),
  tickets: (q: TicketQuery) => http.get<Page<Ticket>>("/tickets", { ...q }),
  ticket: (id: number) => http.get<Ticket>(`/tickets/${id}`),
  createTicket: (body: TicketCreate) => http.post<Ticket>("/tickets", body),
  updateTicket: (id: number, body: Partial<Pick<Ticket, "assignee" | "category" | "urgency">>) => http.patch<Ticket>(`/tickets/${id}`, body),
  audit: (id: number) => http.get<TicketEvent[]>(`/tickets/${id}/audit`),
  outbox: (id: number) => http.get<OutboxMessage[]>(`/tickets/${id}/outbox`),
  ticketRuns: (id: number) => http.get<Run[]>(`/tickets/${id}/runs`),
  startRun: (ticketId: number) => http.post<{ run_id: string }>(`/tickets/${ticketId}/runs`),
  run: (id: string) => http.get<Run>(`/runs/${id}`),
  retryRun: (id: string) => http.post<{ run_id: string }>(`/runs/${id}/retry`),
  runEventsUrl: (id: string) => http.url(`/runs/${id}/events`),
  approvals: (status = "pending") => http.get<Approval[]>("/approvals", { status }),
  decide: (id: number, body: { decision: "approve" | "reject"; approver: string; note?: string }) =>
    http.post<Approval>(`/approvals/${id}/decision`, body),
};
