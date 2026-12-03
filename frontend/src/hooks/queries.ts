import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type TicketQuery } from "../services/api";
import type { RunStatus, TicketCreate } from "../types/api";

export const keys = {
  stats: ["stats"] as const,
  meta: ["meta"] as const,
  tickets: (q: TicketQuery) => ["tickets", q] as const,
  ticket: (id: number) => ["ticket", id] as const,
  audit: (id: number) => ["audit", id] as const,
  outbox: (id: number) => ["outbox", id] as const,
  ticketRuns: (id: number) => ["ticketRuns", id] as const,
  run: (id: string) => ["run", id] as const,
  approvals: (status: string) => ["approvals", status] as const,
};

const ACTIVE: RunStatus[] = ["queued", "running"];

export const useMeta = () => useQuery({ queryKey: keys.meta, queryFn: api.meta, staleTime: Infinity });
export const useStats = () => useQuery({ queryKey: keys.stats, queryFn: api.stats, refetchInterval: 10_000 });
export const useTickets = (q: TicketQuery) =>
  useQuery({ queryKey: keys.tickets(q), queryFn: () => api.tickets(q), placeholderData: keepPreviousData, refetchInterval: 8_000 });
export const useTicket = (id: number) => useQuery({ queryKey: keys.ticket(id), queryFn: () => api.ticket(id) });
export const useAudit = (id: number) => useQuery({ queryKey: keys.audit(id), queryFn: () => api.audit(id) });
export const useOutbox = (id: number) => useQuery({ queryKey: keys.outbox(id), queryFn: () => api.outbox(id) });
export const useTicketRuns = (id: number) => useQuery({ queryKey: keys.ticketRuns(id), queryFn: () => api.ticketRuns(id) });

/** Polls while the run is active: the fallback when SSE is unavailable, and a consistency check when it is. */
export const useRun = (id: string | null | undefined) =>
  useQuery({
    queryKey: keys.run(id ?? ""),
    queryFn: () => api.run(id!),
    enabled: !!id,
    refetchInterval: (q) => (q.state.data && ACTIVE.includes(q.state.data.status) ? 2_500 : false),
  });

export const useApprovals = (status = "pending") =>
  useQuery({ queryKey: keys.approvals(status), queryFn: () => api.approvals(status), refetchInterval: 8_000 });

export function useInvalidateTicket() {
  const qc = useQueryClient();
  return (ticketId: number, runId?: string | null) => {
    qc.invalidateQueries({ queryKey: keys.ticket(ticketId) });
    qc.invalidateQueries({ queryKey: keys.audit(ticketId) });
    qc.invalidateQueries({ queryKey: keys.outbox(ticketId) });
    qc.invalidateQueries({ queryKey: keys.ticketRuns(ticketId) });
    qc.invalidateQueries({ queryKey: ["tickets"] });
    qc.invalidateQueries({ queryKey: ["approvals"] });
    qc.invalidateQueries({ queryKey: keys.stats });
    if (runId) qc.invalidateQueries({ queryKey: keys.run(runId) });
  };
}

export function useCreateTicket() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (b: TicketCreate) => api.createTicket(b),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["tickets"] }); qc.invalidateQueries({ queryKey: keys.stats }); },
  });
}

export function useStartRun() {
  const inv = useInvalidateTicket();
  return useMutation({ mutationFn: (ticketId: number) => api.startRun(ticketId), onSuccess: (r, ticketId) => inv(ticketId, r.run_id) });
}

export function useRetryRun(ticketId: number) {
  const inv = useInvalidateTicket();
  return useMutation({ mutationFn: (runId: string) => api.retryRun(runId), onSuccess: (r) => inv(ticketId, r.run_id) });
}

export function useDecide() {
  const inv = useInvalidateTicket();
  return useMutation({
    mutationFn: (v: { approvalId: number; decision: "approve" | "reject"; approver: string; note?: string }) =>
      api.decide(v.approvalId, { decision: v.decision, approver: v.approver, note: v.note }),
    onSuccess: (a) => inv(a.ticket_id, a.run_id),
  });
}
