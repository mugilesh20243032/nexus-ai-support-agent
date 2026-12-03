import { Cpu, HardDrive, Laptop, Monitor, Plus, Server, Stethoscope } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { AnimatedCard, ApiError, Badge, Button, Dialog, EmptyState, ErrorState, Field, Input, Select, Skeleton, StatusBadge, useToast } from "../../shared";
import { label, timeAgo } from "../../app/format";
import { nexusApi } from "../../services/nexus";
import { useMe, useNx, useNxMutation, useNxOne } from "../../nexus/queries";
import { EnvTag, Gauge, KeyValue, PageTitle, Panel, RiskBadge } from "../../nexus/ui";
import type { DiagnosticsResult, Finding } from "../../types/nexus";

const PROFILES = ["healthy", "demo_slow_vpn", "memory_leak", "disk_full", "dns_broken", "vpn_dropped", "vpn_cert", "printer_service",
  "app_crash", "high_cpu", "weak_wifi", "updates_pending", "malware", "protection_off", "offline"];

function DeviceIcon({ os, env }: { os: string; env: string }) {
  const I = env === "container" ? Server : os === "linux" ? Monitor : Laptop;
  return <I aria-hidden className="h-5 w-5 text-accent" />;
}

export function Devices() {
  const devices = useNx("devices", { refetchInterval: 20_000 });
  const [adding, setAdding] = useState(false);
  return (
    <div>
      <PageTitle kicker="Device Intelligence" title="Devices"
        description="Simulated devices behave like real endpoints with injectable faults. THIS-COMPUTER (host probe) and the API container are real and strictly read-only."
        actions={<Button variant="primary" icon={<Plus className="h-4 w-4" />} onClick={() => setAdding(true)}>Register simulated device</Button>} />
      {devices.error ? <ErrorState error={devices.error} onRetry={() => devices.refetch()} /> : devices.isLoading ? (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">{Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-32" />)}</div>
      ) : !devices.data?.items.length ? <EmptyState title="No devices" description="Register a simulated device to try the workflow." /> : (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {devices.data.items.map((d) => (
            <AnimatedCard key={d.id} interactive className="nx-panel p-0">
              <Link to={`/devices/${d.id}`} className="block p-4" aria-label={`Open ${d.hostname}`}>
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2.5"><DeviceIcon os={d.os_type} env={d.environment} />
                    <div><div className="font-mono text-sm font-semibold">{d.hostname}</div><div className="text-xs text-muted">{d.owner_name ?? "Unassigned"}</div></div>
                  </div>
                  <StatusBadge status={d.status === "online" ? "completed" : "failed"} label={d.status} />
                </div>
                <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-muted">
                  <EnvTag environment={d.environment} /><span>{d.os_type}{d.os_version ? ` · ${d.os_version}` : ""}</span>
                </div>
              </Link>
            </AnimatedCard>
          ))}
        </div>
      )}
      <RegisterDialog open={adding} onClose={() => setAdding(false)} />
    </div>
  );
}

function RegisterDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { me } = useMe();
  const toast = useToast();
  const [hostname, setHostname] = useState("");
  const [os, setOs] = useState("windows");
  const [profile, setProfile] = useState("healthy");
  const create = useNxMutation(() => nexusApi.registerDevice({ hostname, os_type: os, profile }));
  const valid = /^[A-Za-z0-9][A-Za-z0-9.-]{1,79}$/.test(hostname);
  return (
    <Dialog open={open} onClose={onClose} title="Register a simulated device" description={`Owned by ${me?.name ?? "you"}. Simulated devices are clearly labelled and never touch a real machine.`}
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" disabled={!valid} loading={create.isPending}
        onClick={() => create.mutate(undefined, {
          onSuccess: (d) => { toast({ tone: "ok", title: `${d.hostname} registered` }); setHostname(""); onClose(); },
          onError: (e) => toast({ tone: "danger", title: "Not registered", body: e instanceof ApiError ? e.message : String(e) }),
        })}>Register</Button></>}>
      <div className="space-y-3">
        <Field label="Hostname" htmlFor="dev-host" error={hostname && !valid ? "Letters, digits, dots and dashes (2–80)" : undefined}>
          <Input id="dev-host" value={hostname} onChange={(e) => setHostname(e.target.value)} placeholder="NW-LT-NEW" />
        </Field>
        <Field label="Operating system" htmlFor="dev-os"><Select id="dev-os" value={os} onChange={(e) => setOs(e.target.value)} options={[{ value: "windows", label: "Windows" }, { value: "linux", label: "Linux" }, { value: "macos", label: "macOS" }]} /></Field>
        <Field label="Fault profile" htmlFor="dev-profile" hint="what the simulator will make wrong"><Select id="dev-profile" value={profile} onChange={(e) => setProfile(e.target.value)} options={PROFILES.map((p) => ({ value: p, label: label(p) }))} /></Field>
      </div>
    </Dialog>
  );
}

const SEV_TONE = { info: "neutral", warning: "warn", critical: "danger" } as const;

export function FindingList({ findings }: { findings: Finding[] }) {
  if (!findings.length) return <p className="text-sm text-muted">No problems found in the measured data.</p>;
  return (
    <ul className="space-y-2">
      {findings.map((f) => (
        <li key={f.id} className="rounded-md border border-line p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-sm font-medium">{f.summary}</span>
            <span className="flex items-center gap-1.5"><Badge tone="neutral">{label(f.agent)}</Badge><Badge tone={SEV_TONE[f.severity]}>{f.severity}</Badge></span>
          </div>
          <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 font-mono text-2xs text-muted">
            {Object.entries(f.evidence).map(([k, v]) => <span key={k}>{k}={typeof v === "object" ? JSON.stringify(v) : String(v)}</span>)}
          </div>
          {f.suggests.length > 0 && <div className="mt-1 text-2xs text-faint">may indicate: {f.suggests.map(label).join(", ")}</div>}
        </li>
      ))}
    </ul>
  );
}

export function DeviceDetail() {
  const { id = "" } = useParams();
  const device = useNxOne("device", id, nexusApi.device);
  const health = useNxOne("health", id, nexusApi.deviceHealth, { refetchInterval: 10_000 });
  const plans = useNxOne("devicePlans", id, nexusApi.deviceRemediations);
  const toast = useToast();
  const [diag, setDiag] = useState<DiagnosticsResult | null>(null);
  const run = useNxMutation(() => nexusApi.runDiagnostics(id));

  if (device.error) return <ErrorState error={device.error} onRetry={() => device.refetch()} />;
  const d = device.data;
  const h = health.data;
  const history = [...(h?.history ?? [])].sort((a, b) => a.collected_at.localeCompare(b.collected_at)).map((m) => ({ t: new Date(m.collected_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }), CPU: m.cpu_usage, Memory: m.memory_usage, Disk: m.disk_usage }));
  return (
    <div>
      <PageTitle kicker="Device Intelligence" title={d?.hostname ?? "Device"}
        description={d ? <span className="inline-flex flex-wrap items-center gap-2">{d.owner_name ?? "Unassigned"} · {d.os_type} {d.os_version ?? ""} · {d.model ?? ""} <EnvTag environment={d.environment} /></span> : undefined}
        actions={<Button variant="primary" icon={<Stethoscope className="h-4 w-4" />} loading={run.isPending}
          onClick={() => run.mutate(undefined, { onSuccess: setDiag, onError: (e) => toast({ tone: "danger", title: "Diagnostics failed", body: e instanceof ApiError ? e.message : String(e) }) })}>
          Run read-only diagnostics</Button>} />
      <div className="grid gap-4 lg:grid-cols-[1fr,1.4fr]">
        <Panel title="Health now" description={h ? `source: ${h.source}` : undefined}>
          {health.isLoading ? <Skeleton className="h-28" /> : h?.error ? (
            <p className="text-sm text-warn">{h.error}</p>
          ) : (
            <div className="flex flex-wrap justify-around gap-4">
              <Gauge label="CPU" value={h?.current?.cpu} />
              <Gauge label="Memory" value={h?.current?.memory} warn={80} danger={88} />
              <Gauge label="Disk" value={h?.current?.disk} warn={80} danger={90} />
              <Gauge label="Battery" value={h?.current?.battery} warn={101} danger={101} />
            </div>
          )}
          {d && <div className="mt-4"><KeyValue rows={[["Status", d.status], ["Environment", label(d.environment)], ["Last seen", d.last_seen_at ? timeAgo(d.last_seen_at) : "—"],
            ["Uptime", h?.current?.uptime_hours != null ? `${h.current.uptime_hours} h` : "—"]]} /></div>}
        </Panel>
        <Panel title="History" description="Samples recorded each time a health check runs">
          <div className="h-56">
            {history.length > 1 ? (
              <ResponsiveContainer>
                <LineChart data={history} margin={{ left: -20, right: 8, top: 4 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgb(var(--line))" />
                  <XAxis dataKey="t" tick={{ fontSize: 11, fill: "rgb(var(--muted))" }} />
                  <YAxis domain={[0, 100]} tick={{ fontSize: 11, fill: "rgb(var(--muted))" }} />
                  <Tooltip contentStyle={{ background: "rgb(var(--surface))", border: "1px solid rgb(var(--line))", fontSize: 12 }} />
                  <Legend wrapperStyle={{ fontSize: 12 }} />
                  <Line type="monotone" dataKey="CPU" stroke="rgb(var(--accent))" dot={false} isAnimationActive={false} />
                  <Line type="monotone" dataKey="Memory" stroke="rgb(var(--pending))" dot={false} isAnimationActive={false} />
                  <Line type="monotone" dataKey="Disk" stroke="rgb(var(--warn))" dot={false} isAnimationActive={false} />
                </LineChart>
              </ResponsiveContainer>
            ) : <p className="pt-16 text-center text-sm text-muted">Not enough samples yet; they accumulate every 10 s while this page is open.</p>}
          </div>
        </Panel>
      </div>
      {diag && (
        <Panel className="mt-4" title={<span className="flex items-center gap-2"><Cpu aria-hidden className="h-4 w-4 text-accent" />Diagnostic findings</span>}
          description="Specialist agents analysed the measured values; nothing here comes from the language model.">
          <FindingList findings={diag.findings} />
          <details className="mt-3 text-xs text-muted"><summary className="cursor-pointer">Raw read-only results</summary>
            <pre className="mt-2 max-h-72 overflow-auto rounded bg-surface-2 p-2 font-mono text-2xs">{JSON.stringify(diag.results, null, 2)}</pre></details>
        </Panel>
      )}
      <Panel className="mt-4" title={<span className="flex items-center gap-2"><HardDrive aria-hidden className="h-4 w-4 text-accent" />Remediation history</span>} padded={false}>
        {(plans.data ?? []).length ? (
          <ul className="divide-y divide-line">
            {(plans.data ?? []).map((p) => (
              <li key={p.id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-sm">
                <span>{p.plan.title ?? p.action_id} <span className="text-xs text-muted">· {label(p.issue_code)}</span></span>
                <span className="flex items-center gap-2"><RiskBadge risk={p.risk_level} /><StatusBadge status={p.status} /><Link className="text-xs text-accent hover:underline" to={`/incidents/${p.incident_id}`}>incident</Link></span>
              </li>
            ))}
          </ul>
        ) : <p className="px-4 py-6 text-center text-sm text-muted">No remediations on this device.</p>}
      </Panel>
    </div>
  );
}
