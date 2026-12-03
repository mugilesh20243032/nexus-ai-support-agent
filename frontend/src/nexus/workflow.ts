import type { NodeStatus, WorkflowStep } from "../shared";
import type { NexusEvent } from "../types/nexus";

/**
 * Map the durable NEXUS events of one run onto the workflow's node list. Only real backend events move a step; nothing is
 * animated client-side. When the run has finished, steps it never reached are shown as skipped (the graph branched past them).
 */
export function workflowSteps(nodes: { id: string; label: string }[], events: NexusEvent[], runId: string | null | undefined, finished: boolean): WorkflowStep[] {
  const state = new Map<string, { status: NodeStatus; durationMs?: number; detail?: string; error?: string }>();
  for (const e of events) {
    if (runId && e.run_id && e.run_id !== runId) continue;
    const step = typeof e.data?.step === "string" ? (e.data.step as string) : undefined;
    if (e.event_type === "approval.required") state.set("human_approval", { status: "waiting_approval", detail: "Waiting for a person to approve" });
    if (!step) continue;
    if (e.event_type === "agent.started") state.set(step, { ...state.get(step), status: "running" });
    else if (e.event_type === "agent.completed")
      state.set(step, { status: "completed", durationMs: num(e.data.duration_ms), detail: str(e.data.summary) });
    else if (e.event_type === "agent.failed") state.set(step, { status: "failed", error: str(e.data.error) });
  }
  return nodes.map((n) => {
    const s = state.get(n.id);
    const status: NodeStatus = s?.status ?? (finished ? "skipped" : "queued");
    return { id: n.id, label: n.label, status, durationMs: s?.durationMs, detail: s?.detail, error: s?.error };
  });
}

const num = (v: unknown) => (typeof v === "number" ? v : undefined);
const str = (v: unknown) => (typeof v === "string" ? v : undefined);

export const RUN_ACTIVE = new Set(["queued", "running"]);
