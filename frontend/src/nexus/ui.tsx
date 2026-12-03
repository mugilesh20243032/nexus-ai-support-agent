import { AlertTriangle, Bot, CheckCircle2, Cpu, FlaskConical, Radio, ShieldAlert, ShieldCheck, Wrench, XCircle } from "lucide-react";
import { Fragment, type ReactNode } from "react";
import { Badge, cx, Select, type Tone } from "../shared";
import { timeAgo } from "../app/format";
import type { NexusEvent, Risk } from "../types/nexus";
import { setIdentity } from "./identity";
import { useMe } from "./queries";

export const RISK_TONE: Record<Risk, Tone> = { R0: "neutral", R1: "info", R2: "pending", R3: "danger" };
export const RISK_TEXT: Record<Risk, string> = {
  R0: "Read-only",
  R1: "Low impact: policy may authorize",
  R2: "Needs human approval",
  R3: "Blocked: specialist only",
};

export function RiskBadge({ risk }: { risk: Risk }) {
  return <Badge tone={RISK_TONE[risk] ?? "neutral"}><span className="font-mono">{risk}</span><span className="hidden sm:inline">· {RISK_TEXT[risk]}</span></Badge>;
}

/** Every simulated thing is labelled as such, everywhere it appears. */
export function SimTag({ simulated = true, real = "Real" }: { simulated?: boolean; real?: string }) {
  return simulated
    ? <Badge tone="neutral" className="gap-1"><FlaskConical aria-hidden className="h-3 w-3" />Simulated</Badge>
    : <Badge tone="ok" className="gap-1"><Radio aria-hidden className="h-3 w-3" />{real}</Badge>;
}

export function EnvTag({ environment }: { environment: string }) {
  if (environment === "simulated") return <SimTag />;
  return <SimTag simulated={false} real={environment === "host_probe" ? "Real · this computer" : "Real · container"} />;
}

export function PageTitle({ kicker, title, description, actions }: { kicker: string; title: string; description?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        <div className="nx-kicker">{kicker}</div>
        <h1 className="mt-1 text-xl font-semibold tracking-tight">{title}</h1>
        {description && <p className="mt-1 max-w-3xl text-sm text-muted">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

export function Panel({ title, actions, children, className, padded = true, description }:
  { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; padded?: boolean; description?: ReactNode }) {
  return (
    <section className={cx("nx-panel", className)}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-3 border-b border-line px-4 py-3">
          <div className="min-w-0">
            <h2 className="text-sm font-semibold">{title}</h2>
            {description && <p className="mt-0.5 text-xs text-muted">{description}</p>}
          </div>
          {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={padded ? "p-4" : undefined}>{children}</div>
    </section>
  );
}

/** Radial gauge for a 0–100 metric. Unknown values (real devices that can't measure something) render as "unknown". */
export function Gauge({ label, value, warn = 80, danger = 90, unit = "%" }: { label: string; value: number | null | undefined; warn?: number; danger?: number; unit?: string }) {
  const known = typeof value === "number";
  const v = known ? Math.max(0, Math.min(100, value)) : 0;
  const tone = !known ? "text-faint" : v >= danger ? "text-danger" : v >= warn ? "text-warn" : "text-ok";
  const r = 34, c = 2 * Math.PI * r;
  return (
    <figure className="flex flex-col items-center gap-1" aria-label={`${label}: ${known ? `${Math.round(v)}${unit}` : "unknown"}`}>
      <svg viewBox="0 0 80 80" className="h-20 w-20 -rotate-90" aria-hidden>
        <circle cx="40" cy="40" r={r} fill="none" stroke="currentColor" strokeWidth="7" className="text-surface-2" />
        <circle cx="40" cy="40" r={r} fill="none" stroke="currentColor" strokeWidth="7" strokeLinecap="round"
          strokeDasharray={`${(v / 100) * c} ${c}`} className={cx(tone, "transition-[stroke-dasharray] duration-700")} />
      </svg>
      <div className={cx("-mt-[3.25rem] mb-6 text-sm font-semibold tabular-nums", tone)}>{known ? `${Math.round(v)}${unit}` : "n/a"}</div>
      <figcaption className="text-xs text-muted">{label}</figcaption>
    </figure>
  );
}

export function LiveIndicator({ state }: { state: string }) {
  const live = state === "live";
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-muted" aria-live="polite">
      <span className={cx("h-2 w-2 rounded-full", live ? "nx-live-dot bg-ok" : state === "reconnecting" ? "bg-warn" : "bg-faint")} />
      {live ? "Live" : state === "reconnecting" ? "Reconnecting…" : state === "connecting" ? "Connecting…" : "Offline"}
    </span>
  );
}

const EVENT_ICON: [string, ReactNode][] = [
  ["remediation.blocked", <ShieldAlert key="b" className="h-3.5 w-3.5 text-danger" />],
  ["approval.", <ShieldCheck key="a" className="h-3.5 w-3.5 text-pending" />],
  ["remediation.", <Wrench key="r" className="h-3.5 w-3.5 text-info" />],
  ["verification.", <CheckCircle2 key="v" className="h-3.5 w-3.5 text-ok" />],
  ["workflow.failed", <XCircle key="f" className="h-3.5 w-3.5 text-danger" />],
  ["incident.escalated", <AlertTriangle key="e" className="h-3.5 w-3.5 text-warn" />],
  ["diagnostic.", <Cpu key="d" className="h-3.5 w-3.5 text-accent" />],
  ["", <Bot key="x" className="h-3.5 w-3.5 text-muted" />],
];

export function eventSummary(e: Pick<NexusEvent, "event_type" | "data">): string {
  const d = e.data ?? {};
  const s = (k: string) => (typeof d[k] === "string" ? (d[k] as string) : undefined);
  return s("summary") ?? s("note") ?? s("reason") ?? s("text") ?? s("task") ?? s("label") ?? s("action_id") ?? s("status") ?? "";
}

export function EventFeed({ events, empty = "No activity yet.", max = 40 }: { events: NexusEvent[]; empty?: string; max?: number }) {
  const rows = [...events].sort((a, b) => b.seq - a.seq).slice(0, max);
  if (!rows.length) return <p className="px-4 py-6 text-center text-sm text-muted">{empty}</p>;
  return (
    <ol className="divide-y divide-line" aria-label="Event feed">
      {rows.map((e) => (
        <li key={e.seq} className="flex items-start gap-2.5 px-4 py-2 text-sm">
          <span className="mt-0.5">{EVENT_ICON.find(([p]) => e.event_type.startsWith(p))?.[1]}</span>
          <div className="min-w-0 flex-1">
            <div className="flex items-baseline justify-between gap-2">
              <span className="truncate font-mono text-xs text-ink">{e.event_type}</span>
              <time className="shrink-0 text-2xs text-faint" dateTime={e.timestamp}>{timeAgo(e.timestamp)}</time>
            </div>
            {eventSummary(e) && <p className="line-clamp-2 text-xs text-muted">{eventSummary(e)}</p>}
          </div>
        </li>
      ))}
    </ol>
  );
}

const ROLE_LABEL: Record<string, string> = { employee: "Employee", engineer: "Engineer", it_manager: "IT manager" };

/** Demo identity switcher: synthetic people only; the server derives what each may see and do. */
export function IdentitySwitcher() {
  const { me, identities } = useMe();
  if (!identities.length) return null;
  const orgs = [...new Set(identities.map((i) => i.organization_name ?? "Organization"))];
  return (
    <label className="flex min-w-0 items-center gap-2 text-xs text-muted">
      <span className="hidden whitespace-nowrap lg:inline">Acting as</span>
      <select aria-label="Acting as" value={me?.id ?? ""} onChange={(e) => setIdentity(e.target.value)}
        className="h-8 max-w-[15rem] truncate rounded-md border border-line bg-surface px-2 text-xs text-ink focus:border-accent focus:outline-none">
        {orgs.map((o) => (
          <optgroup key={o} label={o}>
            {identities.filter((i) => (i.organization_name ?? "Organization") === o).map((i) => (
              <option key={i.id} value={i.id}>{i.name} · {ROLE_LABEL[i.role] ?? i.role}</option>
            ))}
          </optgroup>
        ))}
      </select>
    </label>
  );
}

export function RoleGate({ allow, children }: { allow: boolean; children: ReactNode }) {
  if (allow) return <>{children}</>;
  return (
    <div className="nx-panel p-8 text-center">
      <ShieldAlert aria-hidden className="mx-auto h-6 w-6 text-warn" />
      <h2 className="mt-2 text-sm font-semibold">This view is for IT staff</h2>
      <p className="mt-1 text-sm text-muted">Switch “Acting as” to an engineer or the IT manager to open it. Employees use the Support Portal.</p>
    </div>
  );
}

export function KeyValue({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[auto,1fr] gap-x-4 gap-y-1.5 text-sm">
      {rows.map(([k, v]) => (
        <Fragment key={k}><dt className="text-muted">{k}</dt><dd className="min-w-0 truncate">{v}</dd></Fragment>
      ))}
    </dl>
  );
}

export function SelectFilter({ value, onChange, options, label }: { value: string; onChange: (v: string) => void; options: { value: string; label: string }[]; label: string }) {
  return <Select aria-label={label} className="w-44" value={value} onChange={(e) => onChange(e.target.value)} options={options} />;
}
