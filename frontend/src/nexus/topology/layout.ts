import type { AgentStat } from "../../types/nexus";

export interface TopoNode { id: string; label: string; x: number; y: number; z: number; state: "active" | "failed" | "done" | "idle"; weight: number; stat?: AgentStat }

/** Pipeline order around the orchestrator; the four specialists fan out from "diagnostics". */
const RING = ["triage", "diagnostics", "knowledge", "root_cause", "remediation", "policy", "approval", "verification", "assignment", "communication"];
const SPECIALISTS = ["device_diagnostic", "network", "os", "security"];

export function nodeState(s?: AgentStat): TopoNode["state"] {
  if (!s) return "idle";
  if (s.active) return "active";
  if (s.failed > 0 && s.failed >= s.completed) return "failed";
  if (s.completed > 0) return "done";
  return "idle";
}

/** Deterministic layout in a unit-free plane centred on (0, 0): x/y in [-1, 1], z used only by the 3D view. */
export function layout(agents: AgentStat[]): TopoNode[] {
  const by = new Map(agents.map((a) => [a.agent, a]));
  const ring = [...RING, ...agents.map((a) => a.agent).filter((a) => a !== "orchestrator" && !RING.includes(a) && !SPECIALISTS.includes(a))];
  const nodes: TopoNode[] = [];
  const mk = (id: string, x: number, y: number, z: number) => {
    const s = by.get(id);
    nodes.push({ id, label: s?.label ?? id.replaceAll("_", " "), x, y, z, state: nodeState(s), weight: Math.log2(2 + (s?.completed ?? 0)), stat: s });
  };
  mk("orchestrator", 0, 0, 0);
  ring.forEach((id, i) => {
    const a = -Math.PI / 2 + (i / ring.length) * Math.PI * 2;
    mk(id, Math.cos(a) * 0.62, Math.sin(a) * 0.62, Math.sin(i * 1.7) * 0.18);
  });
  const d = nodes.find((n) => n.id === "diagnostics")!;
  const base = Math.atan2(d.y, d.x);
  SPECIALISTS.forEach((id, i) => {
    const a = base + (i - 1.5) * 0.42;
    mk(id, Math.cos(a) * 1.02, Math.sin(a) * 1.02, 0.25 - i * 0.12);
  });
  return nodes;
}

export const STATE_COLOR: Record<TopoNode["state"], string> = { active: "#22d3ee", failed: "#fb7185", done: "#34d399", idle: "#5c6a8c" };
