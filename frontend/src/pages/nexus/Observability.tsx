import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Badge, ErrorState, MetricCard, Skeleton } from "../../shared";
import { label, pct } from "../../app/format";
import { useIsStaff, useNexusStream, useNx } from "../../nexus/queries";
import { EventFeed, LiveIndicator, PageTitle, Panel, RoleGate } from "../../nexus/ui";
import { mergeEvents } from "./CommandCenter";

const axis = { fontSize: 11, fill: "rgb(var(--muted))" };
const tip = { background: "rgb(var(--surface))", border: "1px solid rgb(var(--line))", fontSize: 12 };

function Counts({ data }: { data: Record<string, number> }) {
  const e = Object.entries(data);
  if (!e.length) return <span className="text-sm text-muted">none</span>;
  return <div className="flex flex-wrap gap-1.5">{e.map(([k, v]) => <Badge key={k}>{label(k)}: <span className="tabular-nums">{v}</span></Badge>)}</div>;
}

export default function Observability() {
  const staff = useIsStaff();
  const a = useNx("analytics", { enabled: staff, refetchInterval: 15_000 });
  const recent = useNx("recentEvents", { enabled: staff });
  const live = useNexusStream(staff ? "/operations/events" : null);
  const d = a.data;
  const ev = d?.evaluation;
  return (
    <RoleGate allow={staff}>
      <PageTitle kicker="Observability" title="Runs, latency, tools and evaluation" description="Measured from the run log, tool-call log and event stream. Evaluation numbers come from evals/run_nexus_eval.py, not from this page."
        actions={<LiveIndicator state={live.state} />} />
      {a.error ? <ErrorState error={a.error} onRetry={() => a.refetch()} /> : !d ? <Skeleton className="h-64" /> : (
        <>
          <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
            <div className="nx-panel"><MetricCard label="Workflow runs" value={d.runs} hint={<Counts data={d.runs_by_status} />} /></div>
            <div className="nx-panel"><MetricCard label="Prompt tokens" value={d.prompt_tokens.toLocaleString()} hint="2 model calls per run" /></div>
            <div className="nx-panel"><MetricCard label="Completion tokens" value={d.completion_tokens.toLocaleString()} /></div>
            <div className="nx-panel"><MetricCard label="Tool calls" value={d.tool_calls.reduce((s, t) => s + t.count, 0)} hint={`${d.tool_calls.filter((t) => t.status !== "succeeded").reduce((s, t) => s + t.count, 0)} not succeeded`} /></div>
          </div>
          <div className="grid gap-4 xl:grid-cols-2">
            <Panel title="Average latency per workflow step" description="ms; triage and root cause are the model calls">
              <div className="h-72">
                <ResponsiveContainer>
                  <BarChart data={d.node_latency} layout="vertical" margin={{ left: 40, right: 12 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="rgb(var(--line))" horizontal={false} />
                    <XAxis type="number" tick={axis} />
                    <YAxis type="category" dataKey="node" tick={axis} width={110} />
                    <Tooltip contentStyle={tip} cursor={{ fill: "rgb(var(--surface-2))" }} />
                    <Bar dataKey="avg_ms" name="avg ms" fill="rgb(var(--accent))" radius={[0, 4, 4, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Panel>
            <Panel title="MCP tool calls" padded={false}>
              <div className="max-h-72 overflow-y-auto">
                <table className="w-full text-left text-sm">
                  <thead className="sticky top-0 bg-surface text-xs text-muted"><tr><th className="px-4 py-2 font-medium">Tool</th><th className="font-medium">Status</th><th className="text-right font-medium">Calls</th><th className="px-4 text-right font-medium">Avg</th></tr></thead>
                  <tbody>{d.tool_calls.map((t) => (
                    <tr key={`${t.tool}-${t.status}`} className="border-t border-line"><td className="px-4 py-1.5 font-mono text-xs">{t.tool}</td>
                      <td><Badge tone={t.status === "succeeded" ? "ok" : t.status === "denied" ? "danger" : "warn"}>{t.status}</Badge></td>
                      <td className="text-right tabular-nums">{t.count}</td><td className="px-4 text-right tabular-nums text-muted">{t.avg_ms} ms</td></tr>))}</tbody>
                </table>
              </div>
            </Panel>
            <Panel title="Safety outcomes">
              <div className="space-y-3 text-sm">
                <div><div className="mb-1 text-xs text-muted">Remediation plans</div><Counts data={d.plans_by_status} /></div>
                <div><div className="mb-1 text-xs text-muted">Approvals</div><Counts data={d.approvals_by_status} /></div>
                <div><div className="mb-1 text-xs text-muted">Policy authorizations (R1)</div><Counts data={d.policy_authorizations} /></div>
              </div>
            </Panel>
            <Panel title="Offline evaluation" description={ev ? `${ev.scenarios ?? "?"} scenarios · ${ev.model ?? ""} · ${ev.generated_at ? new Date(ev.generated_at).toLocaleString() : ""}` : "Run evals/run_nexus_eval.py to populate"}>
              {ev?.metrics ? (
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                  {Object.entries(ev.metrics).map(([k, v]) => (
                    <div key={k} className="rounded-md border border-line p-2.5"><div className="text-2xs text-muted">{label(k)}</div>
                      <div className="text-lg font-semibold tabular-nums">{fmtMetric(k, v)}</div></div>
                  ))}
                </div>
              ) : <p className="text-sm text-muted">No evaluation results yet.</p>}
            </Panel>
          </div>
          <Panel className="mt-4" title="Event stream" padded={false}><div className="max-h-96 overflow-y-auto"><EventFeed events={mergeEvents(recent.data, live.events)} max={80} /></div></Panel>
        </>
      )}
    </RoleGate>
  );
}

/** Counts, latencies and token totals are numbers; everything else in the evaluation summary is a rate in [0, 1]. */
export function fmtMetric(key: string, v: number | null): string {
  if (v === null || v === undefined) return "n/a";
  if (/latency/.test(key)) return `${v.toFixed(1)} s`;
  if (/executions|actions|failures|errors|tokens/.test(key)) return Math.round(v).toLocaleString();
  return pct(v);
}
