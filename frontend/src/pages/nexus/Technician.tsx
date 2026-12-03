import { Check, Play, X } from "lucide-react";
import { Link } from "react-router-dom";
import { ApiError, Badge, Button, ErrorState, Skeleton, StatusBadge, Tabs, useToast } from "../../shared";
import { label, timeAgo } from "../../app/format";
import { nexusApi } from "../../services/nexus";
import { useIsStaff, useMe, useNx, useNxMutation } from "../../nexus/queries";
import { PageTitle, Panel, RoleGate } from "../../nexus/ui";
import type { Assignment, TechTask } from "../../types/nexus";

export default function Technician() {
  const staff = useIsStaff();
  const { me } = useMe();
  const toast = useToast();
  const sim = useNx("simulation", { enabled: staff, refetchInterval: 6_000 });
  const asg = useNx("assignments", { enabled: staff, refetchInterval: 5_000 });
  const tasks = useNx("tasks", { enabled: staff, refetchInterval: 4_000 });
  const setMode = useNxMutation((m: "automatic" | "interactive") => nexusApi.setSimulation(m));
  const mine = (a: Assignment) => me?.role === "it_manager" || a.employee_id === me?.id;
  const open = (asg.data ?? []).filter((a) => ["assigned", "accepted"].includes(a.status) && mine(a));
  const err = (t: string) => (e: unknown) => toast({ tone: "danger", title: t, body: e instanceof ApiError ? e.message : String(e) });
  const interactive = sim.data?.mode === "interactive";
  return (
    <RoleGate allow={staff}>
      <PageTitle kicker="Technician Workspace" title={me?.role === "engineer" ? `${me.name.split(" ")[0]}'s queue` : "Technician queue"}
        description="Simulated engineers follow a playbook and repair only through the same MCP tools, so every step is checked and audited. In interactive mode you perform the steps yourself."
        actions={sim.data && (
          <div className="flex items-center gap-2">
            <Tabs label="Simulation mode" value={sim.data.mode} onChange={(m) => setMode.mutate(m, { onError: err("Mode not changed") })}
              tabs={[{ id: "automatic", label: "Automatic" }, { id: "interactive", label: "Interactive" }]} />
          </div>
        )} />
      {sim.data && <p className="mb-4 text-xs text-muted">{sim.data.note}</p>}
      {asg.error ? <ErrorState error={asg.error} onRetry={() => asg.refetch()} /> : asg.isLoading ? <Skeleton className="h-40" /> : !open.length ? (
        <p className="nx-panel p-8 text-center text-sm text-muted">No open assignments{me?.role === "engineer" ? " for you" : ""}. Escalated incidents appear here once matched.</p>
      ) : (
        <div className="space-y-4">
          {open.map((a) => <AssignmentCard key={a.id} a={a} tasks={(tasks.data ?? []).filter((t) => t.assignment_id === a.id)} interactive={interactive} canAct={a.employee_id === me?.id} />)}
        </div>
      )}
    </RoleGate>
  );
}

function AssignmentCard({ a, tasks, interactive, canAct }: { a: Assignment; tasks: TechTask[]; interactive: boolean; canAct: boolean }) {
  const toast = useToast();
  const accept = useNxMutation(() => nexusApi.acceptAssignment(a.id));
  const reject = useNxMutation(() => nexusApi.rejectAssignment(a.id, "Declined from the technician workspace"));
  const advance = useNxMutation((id: string) => nexusApi.advanceTask(id));
  const err = (t: string) => (e: unknown) => toast({ tone: "danger", title: t, body: e instanceof ApiError ? e.message : String(e) });
  const active = tasks.find((t) => t.status === "active");
  const sorted = [...tasks].sort((x, y) => x.sequence - y.sequence);
  return (
    <Panel title={<Link className="hover:underline" to={`/incidents/${a.incident_id}`}>{a.incident_title ?? "Incident"}</Link>}
      description={<>{a.engineer_name} · score {a.matching_score.toFixed(1)} · attempt {a.attempt}{a.accept_deadline && a.status === "assigned" ? ` · accept by ${new Date(a.accept_deadline).toLocaleTimeString()}` : ""}</>}
      actions={<StatusBadge status={a.status === "assigned" ? "pending" : "running"} label={a.status} />}>
      <p className="mb-3 text-sm text-muted">{a.reason}</p>
      {a.status === "assigned" && (
        canAct ? (
          <div className="flex gap-2">
            <Button variant="primary" icon={<Check className="h-4 w-4" />} loading={accept.isPending} onClick={() => accept.mutate(undefined, { onError: err("Not accepted") })}>Accept</Button>
            <Button icon={<X className="h-4 w-4" />} loading={reject.isPending} onClick={() => reject.mutate(undefined, { onError: err("Not declined") })}>Decline (re-match)</Button>
          </div>
        ) : <p className="text-xs text-muted">Waiting for {a.engineer_name} to accept. Switch “Acting as” to them to respond.</p>
      )}
      {sorted.length > 0 && (
        <ol className="mt-3 space-y-1.5">
          {sorted.map((t) => (
            <li key={t.id} className="flex items-center justify-between gap-2 rounded-md border border-line px-3 py-2 text-sm">
              <span className="min-w-0"><span className="text-muted">{t.sequence < 100 ? `${t.sequence}.` : "!"}</span> {t.task_name}
                <span className="ml-1 text-xs text-faint">· {label(t.task_state)}</span>
                {typeof t.result?.note === "string" && <span className="block text-xs text-muted">{t.result.note}</span>}</span>
              <span className="flex shrink-0 items-center gap-1.5">
                {t.is_simulated && <Badge>simulated</Badge>}
                <StatusBadge status={t.status === "done" ? "completed" : t.status === "active" ? "running" : t.status} label={t.status} />
                {t.id === active?.id && interactive && canAct && (
                  <Button size="sm" variant="primary" icon={<Play className="h-3.5 w-3.5" />} loading={advance.isPending} onClick={() => advance.mutate(t.id, { onError: err("Step failed") })}>Do step</Button>
                )}
              </span>
            </li>
          ))}
        </ol>
      )}
      {a.status === "accepted" && !interactive && active && <p className="mt-2 text-xs text-muted">Automatic mode: the simulated engineer advances one step every few seconds ({timeAgo(active.updated_at)}).</p>}
    </Panel>
  );
}
