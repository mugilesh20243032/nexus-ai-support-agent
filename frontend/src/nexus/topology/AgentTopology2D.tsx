import { useMemo } from "react";
import type { AgentStat } from "../../types/nexus";
import { layout, STATE_COLOR } from "./layout";

/** Accessible 2D agent network (also the fallback when WebGL or motion is unavailable). */
export default function AgentTopology2D({ agents, edges, height = 360 }: { agents: AgentStat[]; edges: [string, string][]; height?: number }) {
  const nodes = useMemo(() => layout(agents), [agents]);
  const pos = new Map(nodes.map((n) => [n.id, n]));
  const W = 1000, H = 700, sx = (x: number) => W / 2 + x * 430, sy = (y: number) => H / 2 + y * 300;
  return (
    <svg role="img" aria-label="Agent network" viewBox={`0 0 ${W} ${H}`} style={{ height }} className="w-full">
      <title>Agent network: {nodes.filter((n) => n.state === "active").map((n) => n.label).join(", ") || "idle"}</title>
      <defs>
        <radialGradient id="nx-glow2d"><stop offset="0%" stopColor="#22d3ee" stopOpacity="0.45" /><stop offset="100%" stopColor="#22d3ee" stopOpacity="0" /></radialGradient>
      </defs>
      {edges.map(([a, b]) => {
        const p = pos.get(a), q = pos.get(b);
        if (!p || !q) return null;
        const hot = q.state === "active" || p.state === "active";
        return <line key={`${a}-${b}`} x1={sx(p.x)} y1={sy(p.y)} x2={sx(q.x)} y2={sy(q.y)} stroke={hot ? "#22d3ee" : "currentColor"}
          strokeOpacity={hot ? 0.9 : 0.18} strokeWidth={hot ? 3 : 1.5} className="text-ink" />;
      })}
      {nodes.map((n) => (
        <g key={n.id} transform={`translate(${sx(n.x)} ${sy(n.y)})`}>
          {n.state === "active" && <circle r={48} fill="url(#nx-glow2d)" className="nx-live-dot" />}
          <circle r={n.id === "orchestrator" ? 26 : 12 + n.weight * 3} fill={STATE_COLOR[n.state]} fillOpacity={n.state === "idle" ? 0.45 : 0.9}
            stroke="#0b1226" strokeWidth={3} />
          <text y={n.id === "orchestrator" ? 48 : 36} textAnchor="middle" className="fill-current text-ink" fontSize={22} fontWeight={500}>{n.label}</text>
          {n.stat && (n.stat.completed > 0 || n.stat.failed > 0) && (
            <text y={n.id === "orchestrator" ? 72 : 58} textAnchor="middle" className="fill-current text-muted" fontSize={17}>
              {n.stat.completed} done{n.stat.failed ? ` · ${n.stat.failed} failed` : ""}
            </text>
          )}
        </g>
      ))}
    </svg>
  );
}
