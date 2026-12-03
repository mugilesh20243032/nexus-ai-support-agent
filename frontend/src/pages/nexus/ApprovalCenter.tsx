import { ShieldAlert, ShieldCheck, Undo2 } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, Badge, Button, ErrorState, Skeleton, StatusBadge, Tabs, Textarea, useToast } from "../../shared";
import { label, timeAgo } from "../../app/format";
import { nexusApi } from "../../services/nexus";
import { useIsStaff, useNx, useNxMutation } from "../../nexus/queries";
import { PageTitle, Panel, RiskBadge, RISK_TEXT } from "../../nexus/ui";
import type { Plan } from "../../types/nexus";

type View = "pending" | "blocked" | "history";

export default function ApprovalCenter() {
  const staff = useIsStaff();
  const plans = useNx("plans", { refetchInterval: 8_000 });
  const [view, setView] = useState<View>("pending");
  const all = plans.data ?? [];
  const groups: Record<View, Plan[]> = {
    pending: all.filter((p) => p.status === "awaiting_approval"),
    blocked: all.filter((p) => p.status === "blocked"),
    history: all.filter((p) => !["awaiting_approval", "blocked", "proposed"].includes(p.status)),
  };
  return (
    <div>
      <PageTitle kicker="Approval Center" title="Remediation approvals"
        description={staff ? "R2 actions wait here for a person. Approvals are scoped to one plan and device, expire, and can be used once; the MCP server re-checks all of that before acting."
          : "Actions on your own devices that need your OK. Nothing runs until you approve."} />
      <Tabs value={view} onChange={setView} label="Approval views" tabs={[
        { id: "pending", label: <>Pending {groups.pending.length > 0 && <Badge tone="pending" className="ml-1">{groups.pending.length}</Badge>}</> },
        { id: "blocked", label: <>Blocked (R3) {groups.blocked.length > 0 && <Badge tone="danger" className="ml-1">{groups.blocked.length}</Badge>}</> },
        { id: "history", label: "History" },
      ]} />
      <div className="mt-4 space-y-3">
        {plans.error ? <ErrorState error={plans.error} onRetry={() => plans.refetch()} /> : plans.isLoading ? <Skeleton className="h-40" /> :
          !groups[view].length ? <p className="nx-panel p-8 text-center text-sm text-muted">{view === "pending" ? "Nothing is waiting for approval." : view === "blocked" ? "No blocked actions." : "No decisions yet."}</p> :
          groups[view].map((p) => <PlanCard key={p.id} p={p} />)}
      </div>
    </div>
  );
}

function PlanCard({ p }: { p: Plan }) {
  const toast = useToast();
  const [note, setNote] = useState("");
  const decide = useNxMutation((approve: boolean) => (approve ? nexusApi.approve(p.id, note) : nexusApi.reject(p.id, note)));
  const pending = p.status === "awaiting_approval";
  const act = (approve: boolean) => decide.mutate(approve, {
    onSuccess: () => toast({ tone: approve ? "ok" : "info", title: approve ? "Approved: the agent is running and verifying it" : "Rejected: nothing changed; the incident goes to an engineer" }),
    onError: (e) => toast({ tone: "danger", title: "Decision not recorded", body: e instanceof ApiError ? e.message : String(e) }),
  });
  return (
    <Panel className={pending ? "nx-glow" : undefined}
      title={<span className="flex items-center gap-2">{p.risk_level === "R3" ? <ShieldAlert aria-hidden className="h-4 w-4 text-danger" /> : <ShieldCheck aria-hidden className="h-4 w-4 text-pending" />}{p.plan.title ?? p.action_id}</span>}
      description={<>{p.device_hostname ?? "device"} · <Link className="text-accent hover:underline" to={`/incidents/${p.incident_id}`}>{p.incident_title ?? "incident"}</Link> · {timeAgo(p.created_at)}</>}
      actions={<><RiskBadge risk={p.risk_level} /><StatusBadge status={p.status} /></>}>
      <div className="grid gap-4 md:grid-cols-2">
        <div className="space-y-2 text-sm">
          <p><span className="text-muted">Fixes:</span> {label(p.issue_code)}</p>
          {p.plan.impact && <p><span className="text-muted">Impact:</span> {p.plan.impact}</p>}
          {Object.keys(p.params).length > 0 && <p className="font-mono text-xs">{Object.entries(p.params).map(([k, v]) => `${k}=${String(v)}`).join("  ")}</p>}
          {!!p.plan.prerequisites?.length && <p><span className="text-muted">Before:</span> {p.plan.prerequisites.join("; ")}</p>}
          {!!p.plan.expected?.length && <p><span className="text-muted">Verified by:</span> {p.plan.expected.map(label).join(", ")}</p>}
        </div>
        <div className="space-y-2 text-sm">
          {!!p.rollback_plan.steps?.length && <p className="flex gap-1.5"><Undo2 aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-muted" /><span><span className="text-muted">Rollback:</span> {p.rollback_plan.steps.join("; ")}</span></p>}
          <p><span className="text-muted">Policy:</span> {p.policy.reason ?? RISK_TEXT[p.risk_level]}</p>
          {p.verification && <p><span className="text-muted">Verification:</span> <Badge tone={p.verification.success ? "ok" : "danger"}>{p.verification.success ? "passed" : "failed"}</Badge></p>}
        </div>
      </div>
      {pending && (
        <div className="mt-4 flex flex-col gap-2 border-t border-line pt-3 sm:flex-row sm:items-end">
          <Textarea aria-label="Decision note" rows={1} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note for the audit trail (optional)" maxLength={500} />
          <div className="flex gap-2">
            <Button disabled={decide.isPending} onClick={() => act(false)}>Reject</Button>
            <Button variant="primary" loading={decide.isPending} onClick={() => act(true)}>Approve & run</Button>
          </div>
        </div>
      )}
    </Panel>
  );
}
