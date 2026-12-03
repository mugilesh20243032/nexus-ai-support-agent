import { useEffect, useMemo, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { AgentRunTimeline, Badge, Button, ErrorState, StatusBadge, stepsFromEvents, useRunEvents, type WorkflowStep } from "../../shared";
import { api } from "../../services/api";
import { keys, useInvalidateTicket, useMeta, useRetryRun } from "../../hooks/queries";
import type { Run } from "../../types/api";

const TERMINAL = new Set(["completed", "rejected", "failed", "insufficient_evidence"]);

/** Live run timeline. Steps are built only from events the backend persisted; nothing here is simulated. */
export function RunTimeline({ run }: { run: Run }) {
  const meta = useMeta();
  const qc = useQueryClient();
  const invalidateTicket = useInvalidateTicket();
  const live = !TERMINAL.has(run.status);
  const last = useRef(0);
  const { events, state } = useRunEvents(api.runEventsUrl(run.id), {
    onEvent: (e) => {
      // a terminal status means side effects (outbox, audit, ticket status) may have changed: refresh all of it
      if (e.type === "status" || (e.node === "finalize" && e.status === "completed") || e.status === "failed") {
        invalidateTicket(run.ticket_id, run.id);
        return;
      }
      // refresh the run (results, approval, tool calls) at most every 400 ms while events arrive
      const now = Date.now();
      if (now - last.current > 400) { last.current = now; qc.invalidateQueries({ queryKey: keys.run(run.id) }); }
    },
  });
  useEffect(() => { if (state === "done") invalidateTicket(run.ticket_id, run.id); }, [state]);  // eslint-disable-line react-hooks/exhaustive-deps

  const steps: WorkflowStep[] = useMemo(() => {
    const nodes = meta.data?.workflow ?? [];
    const base = stepsFromEvents(nodes, events.filter((e) => e.type === "node") as never);
    if (!TERMINAL.has(run.status)) return base;
    return base.map((s) => (s.status === "queued" ? { ...s, status: "skipped" as const } : s));   // branch not taken
  }, [meta.data, events, run.status]);

  return <AgentRunTimeline steps={steps} live={live && state !== "error"} title="Agent run"
    footer={<div className="flex flex-wrap items-center gap-2 text-xs text-muted">
      <StatusBadge status={run.status} />
      {run.model && <span className="font-mono">{run.model}</span>}
      <span>{run.prompt_tokens + run.completion_tokens} tokens</span>
      {state === "error" && live && <Badge tone="warn">live updates paused, polling</Badge>}
      {run.trace_url && <a href={run.trace_url} target="_blank" rel="noreferrer" className="ml-auto text-accent hover:underline">Trace ↗</a>}
    </div>} />;
}

export function RunFailure({ run }: { run: Run }) {
  const retry = useRetryRun(run.ticket_id);
  if (run.status !== "failed") return null;
  return (
    <div className="space-y-2">
      <ErrorState error={new Error(run.error ?? "The run failed.")} />
      <div className="flex items-center gap-3">
        <Button variant="primary" loading={retry.isPending} onClick={() => retry.mutate(run.id)}>Retry from last checkpoint</Button>
        <span className="text-xs text-muted">Completed steps are not repeated.</span>
      </div>
      {retry.isError && <ErrorState compact error={retry.error} />}
    </div>
  );
}
