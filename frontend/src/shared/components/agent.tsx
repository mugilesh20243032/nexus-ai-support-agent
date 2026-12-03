import { AnimatePresence, motion } from "framer-motion";
import { useEffect, useId, useRef, type ReactNode } from "react";
import { cx } from "../cx";
import { useMotionSafe } from "../hooks";
import { Badge, Button, StatusBadge } from "./primitives";

export type NodeStatus = "queued" | "running" | "completed" | "failed" | "waiting_approval" | "skipped";

export interface WorkflowStep {
  id: string;
  label: string;
  status: NodeStatus;
  detail?: ReactNode;      // concise decision / evidence summary, never internal reasoning
  durationMs?: number;
  error?: string;
}

const ICON: Record<NodeStatus, string> = { queued: "○", running: "◌", completed: "✓", failed: "✕", waiting_approval: "⏸", skipped: "–" };
const RING: Record<NodeStatus, string> = {
  queued: "border-line text-faint bg-surface",
  running: "border-info text-info bg-info/10",
  completed: "border-ok bg-ok text-white",
  failed: "border-danger bg-danger text-white",
  waiting_approval: "border-pending text-pending bg-pending/10",
  skipped: "border-line text-faint bg-surface-2",
};

export function WorkflowNode({ step, last }: { step: WorkflowStep; last: boolean }) {
  const move = useMotionSafe();
  return (
    <li className="relative flex gap-3 pb-5 last:pb-0">
      {!last && (
        <span aria-hidden className={cx("absolute left-[13px] top-7 h-[calc(100%-1.25rem)] w-px",
          step.status === "completed" ? "bg-ok/50" : "bg-line")} />
      )}
      <motion.span
        key={step.status}
        initial={move ? { scale: 0.7, opacity: 0.4 } : false}
        animate={{ scale: 1, opacity: 1 }}
        transition={{ type: "spring", stiffness: 500, damping: 28 }}
        className={cx("relative z-10 grid h-7 w-7 shrink-0 place-items-center rounded-full border-2 text-xs font-bold", RING[step.status])}
        aria-hidden>
        {step.status === "running"
          ? <span className={cx("h-3 w-3 rounded-full border-2 border-current border-r-transparent", move && "animate-spin")} />
          : ICON[step.status]}
      </motion.span>
      <div className="min-w-0 flex-1 pt-0.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className={cx("text-sm font-medium", step.status === "queued" && "text-muted")}>{step.label}</span>
          <StatusBadge status={step.status} />
          {step.durationMs !== undefined && <span className="text-xs tabular-nums text-faint">{(step.durationMs / 1000).toFixed(1)} s</span>}
        </div>
        <AnimatePresence initial={false}>
          {(step.detail || step.error) && (
            <motion.div initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }} exit={{ opacity: 0, height: 0 }}
              transition={{ duration: move ? 0.2 : 0 }} className="overflow-hidden">
              {step.error && <p className="mt-1 text-sm text-danger">{step.error}</p>}
              {step.detail && <div className="mt-1 text-sm text-muted">{step.detail}</div>}
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </li>
  );
}

/** Live workflow progress. Steps come from real backend events; the caller maps events -> steps. */
export function AgentRunTimeline({ steps, title = "Agent run", live, footer }: { steps: WorkflowStep[]; title?: string; live?: boolean; footer?: ReactNode }) {
  return (
    <section aria-label={title} className="rounded-lg border border-line bg-surface p-4 shadow-sm">
      <header className="mb-4 flex items-center justify-between">
        <h2 className="text-sm font-semibold">{title}</h2>
        {live && <Badge tone="info" dot><span className="sr-only">Live: </span>live</Badge>}
      </header>
      <ol aria-live="polite">{steps.map((s, i) => <WorkflowNode key={s.id} step={s} last={i === steps.length - 1} />)}</ol>
      {footer && <div className="mt-4 border-t border-line pt-3">{footer}</div>}
    </section>
  );
}

/** Build timeline steps from an ordered node list plus node events ({node, status, ...}). */
export function stepsFromEvents(nodes: { id: string; label: string }[], events: { node?: string; status?: string; duration_ms?: number; error?: string; summary?: string }[]): WorkflowStep[] {
  const latest = new Map<string, (typeof events)[number]>();
  for (const e of events) if (e.node) latest.set(e.node, { ...latest.get(e.node), ...e });
  return nodes.map((n) => {
    const e = latest.get(n.id);
    const status = (e?.status as NodeStatus) ?? "queued";
    return { id: n.id, label: n.label, status, durationMs: e?.duration_ms, error: e?.error, detail: e?.summary };
  });
}

// ---------------------------------------------------------------- dialog with focus trap
export function Dialog({ open, onClose, title, description, children, footer, size = "md" }: {
  open: boolean; onClose: () => void; title: string; description?: ReactNode; children?: ReactNode; footer?: ReactNode; size?: "md" | "lg";
}) {
  const move = useMotionSafe();
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const restore = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!open) return;
    restore.current = document.activeElement as HTMLElement;
    const el = ref.current;
    const focusables = () => Array.from(el?.querySelectorAll<HTMLElement>(
      'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])') ?? []);
    setTimeout(() => (focusables()[0] ?? el)?.focus(), 0);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.preventDefault(); onClose(); }
      if (e.key === "Tab") {
        const f = focusables();
        if (!f.length) return;
        const first = f[0], last = f[f.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      }
    };
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); restore.current?.focus?.(); };
  }, [open, onClose]);

  return (
    <AnimatePresence>
      {open && (
        <div className="fixed inset-0 z-50 flex items-end justify-center p-4 sm:items-center">
          <motion.div className="absolute inset-0 bg-black/45" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose} aria-hidden />
          <motion.div ref={ref} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1}
            initial={{ opacity: 0, scale: move ? 0.96 : 1, y: move ? 8 : 0 }} animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: move ? 0.97 : 1 }} transition={move ? { type: "spring", stiffness: 420, damping: 32 } : { duration: 0 }}
            className={cx("relative w-full rounded-xl border border-line bg-surface shadow-md focus:outline-none", size === "lg" ? "max-w-2xl" : "max-w-lg")}>
            <div className="border-b border-line px-5 py-4">
              <h2 id={titleId} className="text-base font-semibold">{title}</h2>
              {description && <div className="mt-1 text-sm text-muted">{description}</div>}
            </div>
            {children && <div className="max-h-[60vh] overflow-y-auto px-5 py-4">{children}</div>}
            {footer && <div className="flex flex-wrap justify-end gap-2 border-t border-line px-5 py-3">{footer}</div>}
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
}

/** Explicit approve / reject of a sensitive action, with a confirmation step and an optional note. */
export function ApprovalDialog({ open, onClose, action, children, onDecide, busy, disabled }: {
  open: boolean; onClose: () => void; action: string; children: ReactNode;
  onDecide: (decision: "approve" | "reject") => void; busy?: "approve" | "reject" | null; disabled?: boolean;
}) {
  return (
    <Dialog open={open} onClose={onClose} title={`Approve: ${action}?`} size="lg"
      description="This action affects a customer-facing system and only runs after an approval is recorded."
      footer={<>
        <Button variant="ghost" onClick={onClose} disabled={!!busy}>Cancel</Button>
        <Button variant="danger" onClick={() => onDecide("reject")} loading={busy === "reject"} disabled={!!busy || disabled}>Reject</Button>
        <Button variant="primary" onClick={() => onDecide("approve")} loading={busy === "approve"} disabled={!!busy || disabled}>Approve &amp; run</Button>
      </>}>
      {children}
    </Dialog>
  );
}

/** Concise trace view: tool calls / LLM calls with timing and status (no hidden chain-of-thought). */
export function TracePanel({ items, traceUrl }: {
  items: { id: string; kind: "llm" | "tool" | "retrieval" | "node"; name: string; status: string; durationMs?: number; tokens?: number; summary?: ReactNode }[];
  traceUrl?: string | null;
}) {
  return (
    <section aria-label="Trace" className="rounded-lg border border-line bg-surface shadow-sm">
      <header className="flex items-center justify-between border-b border-line px-4 py-3">
        <h2 className="text-sm font-semibold">Trace</h2>
        {traceUrl && <a className="text-xs text-accent hover:underline" href={traceUrl} target="_blank" rel="noreferrer">Open in Langfuse ↗</a>}
      </header>
      <ul className="divide-y divide-line">
        {items.map((it) => (
          <li key={it.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5 text-sm">
            <Badge tone={it.kind === "tool" ? "accent" : it.kind === "llm" ? "info" : "neutral"}>{it.kind}</Badge>
            <span className="font-mono text-[13px]">{it.name}</span>
            <StatusBadge status={it.status} />
            <span className="ml-auto flex gap-3 text-xs tabular-nums text-muted">
              {it.tokens !== undefined && <span>{it.tokens} tok</span>}
              {it.durationMs !== undefined && <span>{Math.round(it.durationMs)} ms</span>}
            </span>
            {it.summary && <div className="w-full text-xs text-muted">{it.summary}</div>}
          </li>
        ))}
      </ul>
    </section>
  );
}
