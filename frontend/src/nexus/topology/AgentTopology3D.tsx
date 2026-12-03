import { Html, Line, OrbitControls } from "@react-three/drei";
import { Canvas, useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import type { Mesh } from "three";
import type { AgentStat } from "../../types/nexus";
import { layout, STATE_COLOR, type TopoNode } from "./layout";

const S = 4.2; // scene scale (vertical)
const SX = 6.4; // panels are wide: spread horizontally

function AgentNode({ n }: { n: TopoNode }) {
  const ref = useRef<Mesh>(null);
  const r = n.id === "orchestrator" ? 0.34 : 0.14 + n.weight * 0.04;
  useFrame(({ clock }) => {
    if (ref.current && n.state === "active") {
      const k = 1 + Math.sin(clock.elapsedTime * 4) * 0.15;
      ref.current.scale.set(k, k, k);
    }
  });
  return (
    <group position={[n.x * SX, -n.y * S, n.z * S]}>
      <mesh ref={ref}>
        <sphereGeometry args={[r, 32, 32]} />
        <meshStandardMaterial color={STATE_COLOR[n.state]} emissive={STATE_COLOR[n.state]} emissiveIntensity={n.state === "active" ? 1.2 : 0.35}
          roughness={0.35} metalness={0.2} transparent opacity={n.state === "idle" ? 0.6 : 1} />
      </mesh>
      <Html center distanceFactor={9} position={[0, -r - 0.22, 0]} style={{ pointerEvents: "none" }}>
        <span className="whitespace-nowrap rounded bg-bg/70 px-1.5 py-0.5 text-[11px] font-medium text-ink">{n.label}</span>
      </Html>
    </group>
  );
}

/** WebGL agent network. Loaded lazily; the 2D view is used when WebGL is missing or the user prefers reduced motion. */
export default function AgentTopology3D({ agents, edges, height = 360 }: { agents: AgentStat[]; edges: [string, string][]; height?: number }) {
  const nodes = useMemo(() => layout(agents), [agents]);
  const pos = new Map(nodes.map((n) => [n.id, [n.x * SX, -n.y * S, n.z * S] as [number, number, number]]));
  const state = new Map(nodes.map((n) => [n.id, n.state]));
  return (
    <div style={{ height }} className="w-full" role="img" aria-label="Agent network (3D)">
      <Canvas camera={{ position: [0, 0, 10.5], fov: 50 }} dpr={[1, 1.75]}>
        <color attach="background" args={["#060a18"]} />
        <ambientLight intensity={0.5} />
        <pointLight position={[6, 6, 8]} intensity={60} color="#a78bfa" />
        <pointLight position={[-6, -4, 6]} intensity={40} color="#22d3ee" />
        {edges.map(([a, b]) => {
          const p = pos.get(a), q = pos.get(b);
          if (!p || !q) return null;
          const hot = state.get(a) === "active" || state.get(b) === "active";
          return <Line key={`${a}-${b}`} points={[p, q]} color={hot ? "#22d3ee" : "#3b4a78"} lineWidth={hot ? 2.4 : 1} transparent opacity={hot ? 1 : 0.55} />;
        })}
        {nodes.map((n) => <AgentNode key={n.id} n={n} />)}
        <OrbitControls enablePan={false} enableZoom={false} autoRotate autoRotateSpeed={0.6} />
      </Canvas>
    </div>
  );
}
