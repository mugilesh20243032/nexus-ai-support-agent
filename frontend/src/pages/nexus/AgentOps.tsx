import { DataTable, ErrorState, Skeleton, StatusBadge, type Column } from "../../shared";
import { timeAgo } from "../../app/format";
import { useIsStaff, useNexusStream, useNx } from "../../nexus/queries";
import { AgentTopology } from "../../nexus/topology/AgentTopology";
import { EventFeed, LiveIndicator, PageTitle, Panel, RoleGate } from "../../nexus/ui";
import type { AgentStat } from "../../types/nexus";
import { mergeEvents } from "./CommandCenter";

const ROLE: Record<string, string> = {
  orchestrator: "Routes the run through the graph and decides the outcome",
  triage: "Model call 1: classifies the message (untrusted input) into category, severity, symptoms",
  diagnostics: "Runs the planned read-only MCP checks",
  device_diagnostic: "CPU, memory, disk, battery, processes",
  network: "Connectivity, DNS, VPN tunnel and certificate, Wi-Fi",
  os: "Services, crashed or hung apps, pending updates",
  security: "Endpoint protection, firewall, suspicious processes",
  knowledge: "Retrieves IT runbooks (RAG, domain-filtered)",
  root_cause: "Model call 2: explains findings; ungrounded claims are dropped",
  remediation: "Maps issues to catalog actions; executes via MCP",
  policy: "Deterministic R0–R3 risk policy",
  approval: "Pauses the run for a human decision (durable)",
  verification: "Re-measures the device to prove the fix",
  assignment: "Explainable skill-based engineer matching",
  communication: "Plain-language reply to the employee",
};

export default function AgentOps() {
  const staff = useIsStaff();
  const agents = useNx("agents", { enabled: staff, refetchInterval: 4_000 });
  const recent = useNx("recentEvents", { enabled: staff });
  const live = useNexusStream(staff ? "/operations/events" : null);
  const events = mergeEvents(recent.data, live.events).filter((e) => e.event_type.startsWith("agent.") || e.event_type.startsWith("workflow."));
  const columns: Column<AgentStat>[] = [
    { key: "agent", header: "Agent", cell: (a) => <div><div className="font-medium">{a.label}</div><div className="text-xs text-muted">{ROLE[a.agent] ?? ""}</div></div> },
    { key: "state", header: "State", cell: (a) => <StatusBadge status={a.active ? "running" : a.failed && a.failed >= a.completed ? "failed" : a.completed ? "completed" : "queued"} label={a.active ? "working" : a.completed || a.failed ? "idle" : "not used yet"} /> },
    { key: "completed", header: "Completed", align: "right", cell: (a) => a.completed, sortValue: (a) => a.completed },
    { key: "failed", header: "Failed", align: "right", cell: (a) => <span className={a.failed ? "text-danger" : ""}>{a.failed}</span>, sortValue: (a) => a.failed },
    { key: "avg", header: "Avg time", align: "right", cell: (a) => (a.avg_ms ? (a.avg_ms > 1500 ? `${(a.avg_ms / 1000).toFixed(1)} s` : `${a.avg_ms} ms`) : "—"), sortValue: (a) => a.avg_ms },
    { key: "last", header: "Last active", cell: (a) => <span className="text-xs text-muted">{a.last_at ? timeAgo(a.last_at) : "—"}</span> },
  ];
  return (
    <RoleGate allow={staff}>
      <PageTitle kicker="Agent Operations" title="Agents at work" description="Two model calls per run; everything that grants permission or changes a device is deterministic code behind MCP."
        actions={<LiveIndicator state={live.state} />} />
      <Panel padded={false} className="mb-4 overflow-hidden">
        {agents.data ? <AgentTopology agents={agents.data.agents} edges={agents.data.edges} height={440} /> : agents.error ? <ErrorState error={agents.error} compact /> : <Skeleton className="m-4 h-[408px]" />}
      </Panel>
      <div className="grid gap-4 xl:grid-cols-[1.5fr,1fr]">
        <div className="nx-panel overflow-hidden"><DataTable rows={agents.data?.agents} columns={columns} rowKey={(a) => a.agent} loading={agents.isLoading} caption="Agents (last 24 h)" /></div>
        <Panel title="Agent events" padded={false}><div className="max-h-[520px] overflow-y-auto"><EventFeed events={events} max={50} /></div></Panel>
      </div>
    </RoleGate>
  );
}
