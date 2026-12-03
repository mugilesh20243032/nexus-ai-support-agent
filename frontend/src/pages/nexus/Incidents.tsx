import { AlarmClock, ArrowUpRight, ClipboardList, Users } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { AgentRunTimeline, ApiError, Badge, Button, DataTable, ErrorState, Select, StatusBadge, useToast, type Column } from "../../shared";
import { label, timeAgo } from "../../app/format";
import { useMeta } from "../../hooks/queries";
import { nexusApi } from "../../services/nexus";
import { useMe, useNexusStream, useNx, useNxMutation, useNxOne } from "../../nexus/queries";
import { EventFeed, KeyValue, LiveIndicator, PageTitle, Panel, RiskBadge } from "../../nexus/ui";
import { workflowSteps } from "../../nexus/workflow";
import type { Assignment, Incident, NexusEvent } from "../../types/nexus";
import { ApprovalCard } from "./Portal";

export function SlaChip({ due, status }: { due: string | null; status: string }) {
  if (!due || status === "resolved" || status === "closed") return null;
  const mins = Math.round((new Date(due).getTime() - Date.now()) / 60000);
  const tone = mins < 0 ? "danger" : mins < 60 ? "warn" : "neutral";
  return <Badge tone={tone} className="gap-1"><AlarmClock aria-hidden className="h-3 w-3" />{mins < 0 ? `SLA breached ${-mins} min ago` : mins < 120 ? `SLA in ${mins} min` : `SLA in ${Math.round(mins / 60)} h`}</Badge>;
}

const STATUSES = ["", "open", "diagnosing", "awaiting_approval", "remediating", "escalated", "assigned", "in_progress", "resolved", "failed"];

export function Incidents() {
  const nav = useNavigate();
  const [status, setStatus] = useState("");
  const list = useNx("incidents", { refetchInterval: 10_000 });
  const rows = (list.data?.items ?? []).filter((i) => !status || i.status === status);
  const columns: Column<Incident>[] = [
    { key: "title", header: "Incident", cell: (i) => <div className="min-w-0"><div className="truncate font-medium">{i.title}</div><div className="text-xs text-muted">{i.employee_name ?? "—"} · {i.device_hostname ?? "no device"}</div></div> },
    { key: "category", header: "Category", cell: (i) => label(i.category) },
    { key: "severity", header: "Severity", cell: (i) => i.severity ? <Badge tone={i.severity === "sev1" ? "danger" : i.severity === "sev2" ? "warn" : "neutral"}>{i.severity}</Badge> : "—" },
    { key: "status", header: "Status", cell: (i) => <span className="flex flex-wrap items-center gap-1.5"><StatusBadge status={i.status} /><SlaChip due={i.sla_due_at} status={i.status} /></span> },
    { key: "assigned", header: "Engineer", cell: (i) => i.assigned_engineer ?? <span className="text-faint">—</span> },
    { key: "created", header: "Opened", cell: (i) => <span className="text-xs text-muted">{timeAgo(i.created_at)}</span> },
  ];
  return (
    <div>
      <PageTitle kicker="Incident Management" title="Incidents" description="Every conversation that needs work becomes an incident (and a ticket in the original inbox)."
        actions={<Select aria-label="Filter by status" className="w-48" value={status} onChange={(e) => setStatus(e.target.value)} options={STATUSES.map((s) => ({ value: s, label: s ? label(s) : "All statuses" }))} />} />
      {list.error ? <ErrorState error={list.error} onRetry={() => list.refetch()} /> : (
        <div className="nx-panel overflow-hidden">
          <DataTable rows={rows} columns={columns} rowKey={(i) => i.id} loading={list.isLoading} onRowClick={(i) => nav(`/incidents/${i.id}`)}
            caption="Incidents" empty={<p className="p-6 text-center text-sm text-muted">No incidents yet. Start a conversation in the Support Portal.</p>} />
        </div>
      )}
    </div>
  );
}

export function IncidentDetail() {
  const { id = "" } = useParams();
  const { me } = useMe();
  const toast = useToast();
  const meta = useMeta();
  const inc = useNxOne("incident", id, nexusApi.incident, { refetchInterval: 8_000 });
  const timeline = useNxOne("timeline", id, nexusApi.timeline, { refetchInterval: 8_000 });
  const plans = useNxOne("incidentPlans", id, nexusApi.incidentPlans, { refetchInterval: 8_000 });
  const verifs = useNxOne("verifications", id, nexusApi.incidentVerifications);
  const asg = useNxOne("assignments", id, nexusApi.incidentAssignments, { refetchInterval: 8_000 });
  const tasks = useNxOne("tasks", id, nexusApi.incidentTasks, { refetchInterval: 5_000 });
  const live = useNexusStream(`/incidents/${id}/events`);
  const escalate = useNxMutation(() => nexusApi.escalate(id, "Escalated manually from the incident view"));
  const assign = useNxMutation(() => nexusApi.assign(id));

  if (inc.error) return <ErrorState error={inc.error} onRetry={() => inc.refetch()} />;
  const i = inc.data;
  const events = (timeline.data ?? []).filter((e) => e.kind !== "audit") as NexusEvent[];
  const finished = !!i && ["resolved", "escalated", "assigned", "in_progress", "failed", "closed"].includes(i.status);
  const steps = workflowSteps(meta.data?.nexus_workflow ?? [], events, i?.run_id, finished);
  const err = (title: string) => (e: unknown) => toast({ tone: "danger", title, body: e instanceof ApiError ? e.message : String(e) });
  return (
    <div>
      <PageTitle kicker="Incident" title={i?.title ?? "Incident"}
        description={i && <span className="inline-flex flex-wrap items-center gap-2"><StatusBadge status={i.status} />{i.severity && <Badge>{i.severity}</Badge>}<SlaChip due={i.sla_due_at} status={i.status} />
          <span>{i.employee_name} · {i.device_hostname ?? "no device"}</span>{i.ticket_id && <Link className="text-accent hover:underline" to={`/tickets/${i.ticket_id}`}>ticket #{i.ticket_id}</Link>}</span>}
        actions={<>
          <LiveIndicator state={live.state} />
          {me?.role !== "employee" && i && !["resolved", "closed", "assigned", "in_progress"].includes(i.status) && (
            <Button size="sm" loading={escalate.isPending} onClick={() => escalate.mutate(undefined, { onError: err("Not escalated") })}>Escalate</Button>)}
          {me?.role === "it_manager" && i?.status === "escalated" && (
            <Button size="sm" variant="primary" loading={assign.isPending} onClick={() => assign.mutate(undefined, { onError: err("No eligible engineer") })}>Auto-assign</Button>)}
        </>} />

      <div className="grid gap-4 xl:grid-cols-[1fr,340px]">
        <div className="space-y-4">
          <Panel title="Root cause" description={i?.root_cause?.method ? `method: ${i.root_cause.method}${i.root_cause.evidence_sufficient === false ? " · evidence insufficient" : ""}` : undefined}>
            {i?.root_cause?.issues?.length ? (
              <ul className="space-y-2">
                {i.root_cause.issues.map((r) => (
                  <li key={r.issue_code} className="rounded-md border border-line p-3 text-sm">
                    <div className="flex flex-wrap items-center justify-between gap-2"><span className="font-medium">{label(r.issue_code)}</span>
                      <span className="flex gap-1.5"><Badge tone={r.method === "llm" ? "accent" : "neutral"}>{r.method === "llm" ? "model, grounded" : "rules"}</Badge><Badge>{Math.round(r.confidence * 100)}%</Badge></span></div>
                    <p className="mt-1 text-muted">{r.explanation}</p>
                    <p className="mt-1 font-mono text-2xs text-faint">findings: {r.finding_ids.join(", ")}{r.chunk_ids.length ? ` · runbooks: ${r.chunk_ids.join(", ")}` : ""}</p>
                  </li>
                ))}
              </ul>
            ) : <p className="text-sm text-muted">{i?.root_cause?.note ?? "No root cause recorded yet."}</p>}
          </Panel>

          <Panel title="Remediation plans" description="Each plan names its risk class; the policy decides auto / approval / blocked, and MCP re-checks every condition." padded={false}>
            {(plans.data ?? []).length ? (
              <ul className="divide-y divide-line">
                {(plans.data ?? []).map((p) => (
                  <li key={p.id} className="space-y-2 p-4 text-sm">
                    <div className="flex flex-wrap items-center justify-between gap-2"><span className="font-medium">{p.plan.title ?? p.action_id} <span className="text-xs text-muted">for {label(p.issue_code)}</span></span>
                      <span className="flex items-center gap-1.5"><RiskBadge risk={p.risk_level} /><StatusBadge status={p.status} /></span></div>
                    {p.policy.reason && <p className="text-xs text-muted">Policy: {p.policy.reason}</p>}
                    {p.status === "awaiting_approval" && <ApprovalCard planId={p.id} compact />}
                    {p.executions.map((x, n) => <p key={n} className="font-mono text-2xs text-muted">execution: {x.status ?? "?"} · {x.execution_mode ?? ""} {x.idempotency_key ? `· key ${x.idempotency_key.slice(0, 18)}…` : ""}</p>)}
                    {p.verification && (
                      <div className="flex flex-wrap gap-1.5">{p.verification.checks.map((c) => <Badge key={c.check} tone={c.passed ? "ok" : "danger"}>{c.check}: {String(c.actual)} ({c.expected})</Badge>)}</div>
                    )}
                  </li>
                ))}
              </ul>
            ) : <p className="px-4 py-6 text-center text-sm text-muted">No plans.</p>}
          </Panel>

          {(asg.data ?? []).length > 0 && <AssignmentPanel rows={asg.data ?? []} />}

          {(tasks.data ?? []).length > 0 && (
            <Panel title={<span className="flex items-center gap-2"><ClipboardList aria-hidden className="h-4 w-4 text-accent" />Technician playbook</span>} padded={false}>
              <ol className="divide-y divide-line">
                {(tasks.data ?? []).map((t) => (
                  <li key={t.id} className="flex items-center justify-between gap-2 px-4 py-2 text-sm">
                    <span className="min-w-0 truncate">{t.sequence}. {t.task_name} <span className="text-xs text-muted">· {label(t.task_state)}</span></span>
                    <span className="flex items-center gap-1.5">{t.is_simulated && <Badge>simulated</Badge>}<StatusBadge status={t.status === "done" ? "completed" : t.status === "active" ? "running" : t.status} label={t.status} /></span>
                  </li>
                ))}
              </ol>
            </Panel>
          )}

          {(verifs.data ?? []).length > 0 && (
            <Panel title="Verifications">
              <ul className="space-y-1.5 text-sm">{(verifs.data ?? []).map((v) => (
                <li key={v.id} className="flex items-center justify-between gap-2"><span>{v.checks.map((c) => c.check).join(", ")} <span className="text-xs text-muted">by {v.verified_by}</span></span>
                  <Badge tone={v.success ? "ok" : "danger"}>{v.success ? "passed" : "failed"}</Badge></li>))}</ul>
            </Panel>
          )}
        </div>
        <div className="space-y-4">
          <AgentRunTimeline title="Agent workflow" steps={steps} />
          <Panel title="Timeline" padded={false}><div className="max-h-[480px] overflow-y-auto"><EventFeed events={[...events, ...live.events]} max={80} /></div></Panel>
          {i && <Panel title="Details"><KeyValue rows={[["Category", label(i.category)], ["Skills", i.required_skills.join(", ") || "—"], ["Resolution", label(i.resolution)], ["Opened", timeAgo(i.created_at)]]} /></Panel>}
        </div>
      </div>
    </div>
  );
}

export function AssignmentPanel({ rows }: { rows: Assignment[] }) {
  const latest = rows[rows.length - 1];
  const cands = latest.breakdown.candidates ?? [];
  return (
    <Panel title={<span className="flex items-center gap-2"><Users aria-hidden className="h-4 w-4 text-accent" />Engineer matching</span>}
      description="Hard filters first (skills, certification, availability, capacity), then S = 0.35·skill + 0.20·availability + 0.20·workload + 0.15·history + 0.10·certification">
      <p className="mb-3 text-sm">{latest.reason}</p>
      {cands.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="text-muted"><tr><th className="py-1 pr-3 font-medium">Engineer</th><th className="pr-3 font-medium">Score</th><th className="pr-3 font-medium">K · A · W · H · C</th><th className="font-medium">Why not</th></tr></thead>
            <tbody>
              {cands.map((c) => (
                <tr key={c.name} className="border-t border-line">
                  <td className="py-1.5 pr-3">{c.name}{c.name === latest.engineer_name && <ArrowUpRight aria-label="assigned" className="ml-1 inline h-3 w-3 text-ok" />}</td>
                  <td className="pr-3 tabular-nums">{c.eligible && c.score != null ? c.score.toFixed(1) : "—"}</td>
                  <td className="pr-3 font-mono tabular-nums text-muted">{c.factors ? ["K", "A", "W", "H", "C"].map((k) => Math.round(c.factors![k] ?? 0)).join(" · ") : "—"}</td>
                  <td className="text-muted">{c.excluded_because?.join("; ") || ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {rows.length > 1 && <p className="mt-3 text-xs text-muted">History: {rows.map((r) => `${r.engineer_name} (${r.status})`).join(" → ")}</p>}
    </Panel>
  );
}
