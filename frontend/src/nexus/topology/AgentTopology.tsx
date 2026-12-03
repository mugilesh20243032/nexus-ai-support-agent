import { Component, lazy, Suspense, useState, type ReactNode } from "react";
import { useLocalStorage, useMotionSafe } from "../../shared";
import type { AgentStat } from "../../types/nexus";
import AgentTopology2D from "./AgentTopology2D";

const AgentTopology3D = lazy(() => import("./AgentTopology3D"));

export function webglAvailable(): boolean {
  try {
    const c = document.createElement("canvas");
    return !!(c.getContext("webgl2") || c.getContext("webgl"));
  } catch {
    return false;
  }
}

/** If the 3D scene throws (driver, context loss), fall back to 2D instead of breaking the page. */
class Fallback extends Component<{ fallback: ReactNode; children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() { return this.state.failed ? this.props.fallback : this.props.children; }
}

export function AgentTopology({ agents, edges, height = 360 }: { agents: AgentStat[]; edges: [string, string][]; height?: number }) {
  const motionOk = useMotionSafe();
  const [gl] = useState(webglAvailable);
  const [pref, setPref] = useLocalStorage<"3d" | "2d">("nexus-topology", "3d");
  const can3d = gl && motionOk;
  const mode = can3d ? pref : "2d";
  const flat = <AgentTopology2D agents={agents} edges={edges} height={height} />;
  return (
    <div className="relative">
      <div className="absolute right-2 top-2 z-10 inline-flex rounded-md border border-line bg-surface/80 p-0.5 text-xs backdrop-blur" role="group" aria-label="Topology view">
        {(["3d", "2d"] as const).map((m) => (
          <button key={m} type="button" aria-pressed={mode === m} disabled={m === "3d" && !can3d} onClick={() => setPref(m)}
            title={m === "3d" && !can3d ? (gl ? "3D is off because reduced motion is on" : "3D needs WebGL") : undefined}
            className={`rounded px-2 py-1 font-medium uppercase disabled:opacity-40 ${mode === m ? "bg-accent text-accent-ink" : "text-muted hover:text-ink"}`}>{m}</button>
        ))}
      </div>
      {mode === "3d" ? (
        <Fallback fallback={flat}><Suspense fallback={flat}><AgentTopology3D agents={agents} edges={edges} height={height} /></Suspense></Fallback>
      ) : flat}
    </div>
  );
}
