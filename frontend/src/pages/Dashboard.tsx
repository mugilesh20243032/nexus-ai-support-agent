import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { AnimatedCard, Card, ChartPanel, EmptyState, ErrorState, MetricCard, PageHeader, Skeleton, StaggeredList, StatusBadge, Badge } from "../shared";
import { useStats, useTickets } from "../hooks/queries";
import { label, timeAgo, URGENCY_TONE } from "../app/format";

const URGENCY_ORDER = ["critical", "high", "medium", "low", "unclassified"];
const URGENCY_COLOR: Record<string, string> = {
  critical: "rgb(var(--danger))", high: "rgb(var(--warn))", medium: "rgb(var(--info))", low: "rgb(var(--faint))", unclassified: "rgb(var(--line))",
};

export default function Dashboard() {
  const stats = useStats();
  const recent = useTickets({ limit: 6, sort: "updated_at", order: "desc" });

  if (stats.isError) return <ErrorState error={stats.error} onRetry={() => stats.refetch()} />;
  const s = stats.data;
  const categories = s ? Object.entries(s.by_category).map(([k, v]) => ({ name: label(k), value: v })).sort((a, b) => b.value - a.value) : [];
  const urgency = s ? URGENCY_ORDER.filter((k) => s.by_urgency[k]).map((k) => ({ name: k, value: s.by_urgency[k] })) : [];

  return (
    <div>
      <PageHeader title="Operations dashboard" description="Live view of the support queue and agent activity." />
      <StaggeredList className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        {s ? (
          <>
            <AnimatedCard interactive><MetricCard label="Open tickets" value={s.open_tickets} /></AnimatedCard>
            <AnimatedCard interactive><MetricCard label="Urgent (high + critical)" value={s.urgent_tickets} tone={s.urgent_tickets ? "warn" : undefined} /></AnimatedCard>
            <AnimatedCard interactive>
              <Link to="/approvals" className="block h-full rounded-lg focus-visible:outline-none">
                <MetricCard label="Pending approvals" value={s.pending_approvals} tone={s.pending_approvals ? "info" : undefined} hint={s.pending_approvals ? "Review now →" : "Queue is clear"} />
              </Link>
            </AnimatedCard>
            <AnimatedCard interactive><MetricCard label="Escalated" value={s.escalated} /></AnimatedCard>
            <AnimatedCard interactive><MetricCard label="Resolved / closed" value={s.resolved} tone="ok" /></AnimatedCard>
          </>
        ) : Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-24" />)}
      </StaggeredList>

      <div className="mt-6 grid gap-4 lg:grid-cols-2">
        <ChartPanel title="Tickets by category" description="All tickets, as classified by the agent or an operator">
          {categories.length ? (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={categories} layout="vertical" margin={{ left: 24, right: 16 }}>
                <CartesianGrid horizontal={false} stroke="rgb(var(--line))" />
                <XAxis type="number" allowDecimals={false} tick={{ fill: "rgb(var(--muted))", fontSize: 12 }} />
                <YAxis type="category" dataKey="name" width={110} tick={{ fill: "rgb(var(--muted))", fontSize: 12 }} />
                <Tooltip cursor={{ fill: "rgb(var(--surface-2))" }} contentStyle={{ background: "rgb(var(--surface))", border: "1px solid rgb(var(--line))", borderRadius: 8 }} />
                <Bar dataKey="value" name="Tickets" fill="rgb(var(--accent))" radius={[0, 4, 4, 0]} animationDuration={500} />
              </BarChart>
            </ResponsiveContainer>
          ) : <EmptyState title="No tickets yet" description="Create a ticket from the inbox to get started." />}
        </ChartPanel>
        <ChartPanel title="Urgency mix" description="Count per urgency level">
          {urgency.length ? (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={urgency} margin={{ top: 8, right: 8 }}>
                <CartesianGrid vertical={false} stroke="rgb(var(--line))" />
                <XAxis dataKey="name" tick={{ fill: "rgb(var(--muted))", fontSize: 12 }} />
                <YAxis allowDecimals={false} tick={{ fill: "rgb(var(--muted))", fontSize: 12 }} />
                <Tooltip cursor={{ fill: "rgb(var(--surface-2))" }} contentStyle={{ background: "rgb(var(--surface))", border: "1px solid rgb(var(--line))", borderRadius: 8 }} />
                <Bar dataKey="value" name="Tickets" radius={[4, 4, 0, 0]} animationDuration={500}>
                  {urgency.map((u) => <Cell key={u.name} fill={URGENCY_COLOR[u.name]} />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          ) : <EmptyState title="Nothing classified yet" />}
        </ChartPanel>
      </div>

      <Card className="mt-6" title="Recently updated" actions={<Link to="/tickets" className="text-xs text-accent hover:underline">Open inbox →</Link>} padded={false}>
        {recent.isLoading ? <div className="space-y-2 p-4">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-10" />)}</div>
          : recent.data?.items.length ? (
            <ul className="divide-y divide-line">
              {recent.data.items.map((t) => (
                <li key={t.id}>
                  <Link to={`/tickets/${t.id}`} className="flex flex-wrap items-center gap-3 px-4 py-3 text-sm hover:bg-surface-2/60">
                    <span className="font-mono text-xs text-faint">#{t.id}</span>
                    <span className="min-w-0 flex-1 truncate font-medium">{t.subject}</span>
                    {t.urgency && <Badge tone={URGENCY_TONE[t.urgency]}>{t.urgency}</Badge>}
                    <StatusBadge status={t.status} />
                    <span className="w-20 text-right text-xs text-muted">{timeAgo(t.updated_at)}</span>
                  </Link>
                </li>
              ))}
            </ul>
          ) : <div className="p-4"><EmptyState title="No tickets yet" /></div>}
      </Card>
    </div>
  );
}
