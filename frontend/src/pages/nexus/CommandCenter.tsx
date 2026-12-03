import { Activity, AlarmClock, Bot, CheckCircle2, Gauge as GaugeIcon, ShieldCheck } from "lucide-react";
import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Badge, Button, ErrorState, MetricCard, Skeleton, StaggerItem, StaggeredList } from "../../shared";
import { pct } from "../../app/format";
import { useIsStaff, useMe, useNexusStream, useNx } from "../../nexus/queries";
import { AgentTopology } from "../../nexus/topology/AgentTopology";
import { EventFeed, LiveIndicator, PageTitle, Panel } from "../../nexus/ui";
import type { NexusEvent } from "../../types/nexus";

export function mergeEvents(a: NexusEvent[] = [], b: NexusEvent[] = []): NexusEvent[] {
  const m = new Map<number, NexusEvent>();
  [...a, ...b].forEach((e) => m.set(e.seq, e));
  return [...m.values()].sort((x, y) => x.seq - y.seq);
}

const fmtDuration = (s: number | null | undefined) =>
  s == null ? "—" : s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`;

export default function CommandCenter() {
  const staff = useIsStaff();
  const { me } = useMe();
  const overview = useNx("overview", { enabled: staff, refetchInterval: 15_000 });
  const agents = useNx("agents", { enabled: staff, refetchInterval: 5_000 });
  const recent = useNx("recentEvents", { enabled: staff });
  const load = useNx("engineerLoad", { enabled: staff });
  const sim = useNx("simulation", { enabled: staff });
  const live = useNexusStream(staff ? "/operations/events" : null);

  if (me && !staff) {
    return (
      <div className="mx-auto max-w-xl">
        <PageTitle kicker="NEXUS AI" title={`Hi ${me.name.split(" ")[0]}`} description="Describe an IT problem and the agents will diagnose your device, fix what is safe to fix, and bring in an engineer when needed." />
        <Link to="/portal"><Button variant="primary">Open the Support Portal</Button></Link>
      </div>
    );
  }

  const o = overview.data;
  const events = mergeEvents(recent.data, live.events);
  const byStatus = Object.entries(o?.incidents_by_status ?? {}).map(([k, v]) => ({ name: k.replaceAll("_", " "), value: v }));
  return (
    <div>
      <PageTitle kicker="NEXUS AI · Command Center" title="Autonomous IT operations"
        description="Agents diagnose devices through read-only tools, fix low-risk issues under policy, ask a person for anything riskier, and route the rest to the best-matched engineer."
        actions={<><LiveIndicator state={live.state} />{sim.data && <Badge tone="neutral">Simulation: {sim.data.mode}</Badge>}</>} />

      {overview.error ? <ErrorState error={overview.error} onRetry={() => overview.refetch()} /> : (
        <StaggeredList className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
          {[
            { label: "Open incidents", value: o?.open_incidents, icon: <Activity className="h-4 w-4" /> },
            { label: "Resolved autonomously", value: o ? pct(o.autonomous_resolution_rate) : undefined, hint: o ? `${o.resolved_autonomously} by agents · ${o.resolved_by_engineer} by engineers` : undefined, tone: "ok" as const, icon: <Bot className="h-4 w-4" /> },
            { label: "Mean time to resolve", value: o ? fmtDuration(o.mean_time_to_resolve_s) : undefined, icon: <CheckCircle2 className="h-4 w-4" /> },
            { label: "SLA breaches", value: o?.sla_breaches, tone: o?.sla_breaches ? ("danger" as const) : undefined, icon: <AlarmClock className="h-4 w-4" /> },
            { label: "Awaiting approval", value: o?.pending_approvals, tone: o?.pending_approvals ? ("warn" as const) : undefined, icon: <ShieldCheck className="h-4 w-4" /> },
            { label: "Active agent runs", value: o?.active_runs, tone: o?.active_runs ? ("info" as const) : undefined, icon: <GaugeIcon className="h-4 w-4" /> },
          ].map((m) => (
            <StaggerItem key={m.label} className="nx-panel">
              {m.value === undefined ? <div className="p-4"><Skeleton className="h-4 w-24" /><Skeleton className="mt-2 h-7 w-16" /></div>
                : <MetricCard label={m.label} value={m.value} hint={m.hint} tone={m.tone} icon={m.icon} />}
            </StaggerItem>
          ))}
        </StaggeredList>
      )}

      <div className="grid gap-4 xl:grid-cols-[1.6fr,1fr]">
        <Panel title="Agent network" description="Live state of the orchestrator and its specialist agents (last 24 h)" padded={false} className="overflow-hidden">
          {agents.data ? <AgentTopology agents={agents.data.agents} edges={agents.data.edges} height={380} />
            : agents.error ? <ErrorState error={agents.error} compact /> : <Skeleton className="m-4 h-[348px]" />}
        </Panel>
        <Panel title="Live activity" actions={<Link className="text-xs text-accent hover:underline" to="/observability">Observability →</Link>} padded={false}>
          <div className="max-h-[380px] overflow-y-auto"><EventFeed events={events} max={30} empty="No activity yet. Start a conversation in the Support Portal." /></div>
        </Panel>
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Panel title="Incidents by status">
          <div className="h-56">
            {byStatus.length ? (
              <ResponsiveContainer>
                <BarChart data={byStatus} margin={{ left: -20, right: 8, top: 4 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgb(var(--line))" vertical={false} />
                  <XAxis dataKey="name" tick={{ fontSize: 11, fill: "rgb(var(--muted))" }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: "rgb(var(--muted))" }} />
                  <Tooltip contentStyle={{ background: "rgb(var(--surface))", border: "1px solid rgb(var(--line))", fontSize: 12 }} cursor={{ fill: "rgb(var(--surface-2))" }} />
                  <Bar dataKey="value" radius={[4, 4, 0, 0]}>
                    {byStatus.map((d) => <Cell key={d.name} fill={d.name === "resolved" ? "rgb(var(--ok))" : d.name.includes("approval") ? "rgb(var(--pending))" : "rgb(var(--accent))"} />)}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            ) : <p className="pt-16 text-center text-sm text-muted">No incidents yet.</p>}
          </div>
        </Panel>
        <Panel title="Engineer workload" actions={<Link className="text-xs text-accent hover:underline" to="/workforce">Workforce →</Link>}>
          <ul className="space-y-2.5">
            {(load.data ?? []).map((e) => (
              <li key={e.id} className="text-sm">
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate">{e.name} <span className="text-xs text-muted">· {e.team?.replaceAll("_", " ")}</span></span>
                  <span className="text-xs text-muted">{e.active}/{e.capacity} · {e.availability}</span>
                </div>
                <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-surface-2" role="progressbar" aria-label={`${e.name} workload`} aria-valuenow={Math.round(e.utilization * 100)} aria-valuemin={0} aria-valuemax={100}>
                  <div className="h-full rounded-full bg-accent transition-all" style={{ width: `${Math.min(100, e.utilization * 100)}%` }} />
                </div>
              </li>
            ))}
            {load.isLoading && <Skeleton className="h-24" />}
          </ul>
        </Panel>
      </div>
    </div>
  );
}
