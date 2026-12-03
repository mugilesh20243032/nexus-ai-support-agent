import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Badge, Breadcrumbs, Button, Card, EmptyState, ErrorState, Skeleton, StatusBadge, useToast } from "../shared";
import { ApprovalReview } from "../components/agent/ApprovalReview";
import { DecisionSummary, EvidencePanel, ToolCalls } from "../components/agent/DecisionSummary";
import { RunFailure, RunTimeline } from "../components/agent/RunPanel";
import { useAudit, useOutbox, useRun, useStartRun, useTicket } from "../hooks/queries";
import { label, timeAgo, URGENCY_TONE } from "../app/format";

const ACTIVE = ["queued", "running", "waiting_approval"];

export default function TicketDetail() {
  const id = Number(useParams().id);
  const ticket = useTicket(id);
  const runId = ticket.data?.latest_run_id;
  const run = useRun(runId);
  const audit = useAudit(id);
  const outbox = useOutbox(id);
  const start = useStartRun();
  const toast = useToast();
  const [reviewing, setReviewing] = useState(false);

  if (ticket.isError) return <ErrorState error={ticket.error} onRetry={() => ticket.refetch()} />;
  if (!ticket.data) return <div className="space-y-4"><Skeleton className="h-8 w-1/2" /><Skeleton className="h-64" /></div>;
  const t = ticket.data;
  const r = run.data;
  const activeRun = !!t.latest_run_status && ACTIVE.includes(t.latest_run_status);
  const canRun = !activeRun && !["closed", "resolved"].includes(t.status);

  async function runAgent() {
    try { await start.mutateAsync(id); toast({ tone: "info", title: "Agent started", body: "Progress streams in live below." }); }
    catch (e) { toast({ tone: "danger", title: "Couldn't start the agent", body: (e as Error).message }); }
  }

  return (
    <div className="space-y-5">
      <Breadcrumbs items={[{ label: "Inbox", href: "/tickets" }, { label: `#${t.id}` }]} />
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-xl font-semibold tracking-tight">{t.subject}</h1>
          <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
            <StatusBadge status={t.status} />
            {t.urgency && <Badge tone={URGENCY_TONE[t.urgency]}>{t.urgency} urgency</Badge>}
            {t.category && <Badge tone="accent">{label(t.category)}</Badge>}
            {t.escalation_team && <Badge tone="warn">escalated → {t.escalation_team}</Badge>}
            <span className="text-xs text-muted">opened {timeAgo(t.created_at)} via {t.channel}</span>
          </div>
        </div>
        <Button variant="primary" onClick={runAgent} loading={start.isPending} disabled={!canRun}
          title={canRun ? undefined : activeRun ? "A run is already in progress" : "Closed tickets can't be re-run"}>
          {t.latest_run_id ? "Run agent again" : "Run agent"}
        </Button>
      </div>

      {r?.pending_approval && (
        <div role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-pending/30 bg-pending/5 px-4 py-3">
          <div className="text-sm"><span className="font-medium text-pending">Approval needed:</span> the agent wants to <b>{label(r.pending_approval.action)}</b>. Nothing runs until you decide.</div>
          <Button variant="primary" onClick={() => setReviewing(true)}>Review &amp; decide</Button>
        </div>
      )}

      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.35fr)_20rem]">
        <div className="space-y-5">
          <Card title="Customer issue">
            <p className="whitespace-pre-wrap text-sm leading-6">{t.body}</p>
            <p className="mt-3 text-xs text-muted">{t.customer_email}</p>
          </Card>
          {!!outbox.data?.length && (
            <Card title="Sent replies (simulated outbox)">
              <ul className="space-y-3 text-sm">
                {outbox.data.map((m) => (
                  <li key={m.id} className="rounded-md border border-line p-3">
                    <div className="text-xs text-muted">To {m.to_address} · {timeAgo(m.created_at)} · approval #{m.approval_id}</div>
                    <div className="mt-1 font-medium">{m.subject}</div>
                    <p className="mt-1 whitespace-pre-wrap text-muted">{m.body}</p>
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </div>

        <div className="space-y-5">
          {!r ? (
            run.isLoading && runId ? <Skeleton className="h-48" /> :
              <EmptyState title="The agent hasn't looked at this ticket yet" description="Run it to classify the ticket, retrieve evidence and propose a next step."
                action={canRun ? <Button variant="primary" onClick={runAgent}>Run agent</Button> : undefined} />
          ) : (
            <>
              <RunFailure run={r} />
              <DecisionSummary run={r} />
              {r.result?.evidence && <EvidencePanel evidence={r.result.evidence} cited={r.result.resolution?.cited_chunk_ids ?? []} status={r.result.retrieval_status} />}
              <ToolCalls run={r} />
            </>
          )}
        </div>

        <div className="space-y-5">
          {r && <RunTimeline key={r.id} run={r} />}
          <Card title="Audit history" padded={false}>
            {audit.data?.length ? (
              <ol className="max-h-[28rem] divide-y divide-line overflow-y-auto text-sm">
                {audit.data.slice().reverse().map((e) => (
                  <li key={e.id} className="px-4 py-2.5">
                    <div className="flex items-center justify-between gap-2"><span className="font-medium">{label(e.kind)}</span><span className="text-xs text-faint">{timeAgo(e.created_at)}</span></div>
                    <div className="text-xs text-muted">{e.actor}{typeof e.data.decision === "string" ? ` · ${e.data.decision}` : ""}{typeof e.data.status === "string" ? ` · ${label(e.data.status)}` : ""}</div>
                  </li>
                ))}
              </ol>
            ) : <div className="p-4 text-sm text-muted">No events yet.</div>}
          </Card>
          <Link to="/approvals" className="block text-xs text-accent hover:underline">All pending approvals →</Link>
        </div>
      </div>

      {r?.pending_approval && <ApprovalReview approval={r.pending_approval} open={reviewing} onClose={() => setReviewing(false)} />}
    </div>
  );
}
