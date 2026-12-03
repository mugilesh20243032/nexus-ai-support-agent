import { useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Badge, Card, CopyButton, EmptyState, StatusBadge, cx, useMotionSafe } from "../../shared";
import type { Evidence, Run } from "../../types/api";
import { ACTION_LABEL, label, pct, URGENCY_TONE } from "../../app/format";

export function DecisionSummary({ run }: { run: Run }) {
  const r = run.result ?? {};
  const c = r.classification;
  if (!c && !r.resolution) return <EmptyState title="Waiting for the first results" description="The classification appears here as soon as that step finishes." />;
  return (
    <Card title="Decision summary" actions={r.grounded === false ? <Badge tone="warn">not grounded</Badge> : r.grounded ? <Badge tone="ok">grounded in sources</Badge> : null}>
      <dl className="grid gap-4 text-sm sm:grid-cols-2">
        {c && (
          <div>
            <dt className="text-xs font-medium text-muted">Classification</dt>
            <dd className="mt-1 flex flex-wrap items-center gap-1.5">
              <Badge tone="accent">{label(c.category)}</Badge>
              <Badge tone={URGENCY_TONE[c.urgency]}>{c.urgency} urgency</Badge>
              <Badge>{c.severity}</Badge>
              <span className="text-xs text-muted">{pct(c.confidence)} confident</span>
            </dd>
            <dd className="mt-1 text-xs text-muted">{c.reason}</dd>
          </div>
        )}
        {r.resolution && (
          <div>
            <dt className="text-xs font-medium text-muted">Recommended next step</dt>
            <dd className="mt-1 flex items-center gap-2 font-medium">
              {ACTION_LABEL[r.resolution.proposed_action]}{r.resolution.team && <Badge>{r.resolution.team}</Badge>}
            </dd>
            <dd className="mt-1 text-xs text-muted">{r.resolution.action_reason}</dd>
          </div>
        )}
        {r.investigation && (
          <div className="sm:col-span-2">
            <dt className="text-xs font-medium text-muted">Diagnosis</dt>
            <dd className="mt-1">{r.investigation.summary}</dd>
            <dd className="mt-1 text-xs text-muted">Likely cause: {r.investigation.likely_cause} · {pct(r.investigation.confidence)} confidence</dd>
          </div>
        )}
        {!!r.policy_notes?.length && (
          <div className="sm:col-span-2 rounded-md border border-warn/30 bg-warn/5 px-3 py-2 text-xs">
            <span className="font-medium text-warn">Safety policy override:</span> {r.policy_notes.join("; ")}
          </div>
        )}
        {r.resolution?.customer_reply && (
          <div className="sm:col-span-2">
            <dt className="flex items-center justify-between text-xs font-medium text-muted">Drafted customer reply <CopyButton text={r.resolution.customer_reply} /></dt>
            <dd className="mt-1 whitespace-pre-wrap rounded-md border border-line bg-surface-2/50 p-3">{r.resolution.customer_reply}</dd>
          </div>
        )}
      </dl>
    </Card>
  );
}

export function EvidencePanel({ evidence, cited, status }: { evidence: Evidence[]; cited: string[]; status?: string }) {
  const [open, setOpen] = useState<string | null>(null);
  const move = useMotionSafe();
  return (
    <Card title={`Retrieved evidence (${evidence.length})`} padded={false}
      actions={status === "insufficient" ? <Badge tone="warn">insufficient evidence</Badge> : null}>
      {!evidence.length ? <div className="p-4"><EmptyState title="No sources above the relevance threshold" description="The agent escalates instead of guessing." /></div> : (
        <ul className="divide-y divide-line">
          {evidence.map((e) => {
            const isCited = cited.includes(e.chunk_id);
            const isOpen = open === e.chunk_id;
            return (
              <li key={e.chunk_id}>
                <button type="button" aria-expanded={isOpen} onClick={() => setOpen(isOpen ? null : e.chunk_id)}
                  className="flex w-full items-start gap-3 px-4 py-3 text-left hover:bg-surface-2/50">
                  <span className={cx("mt-0.5 h-2 w-2 shrink-0 rounded-full", isCited ? "bg-accent" : "bg-line")} aria-hidden />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium">{e.title}</span>
                    <span className="block truncate text-xs text-muted">{e.section} · <span className="font-mono">{e.chunk_id}</span></span>
                  </span>
                  {isCited && <Badge tone="accent">cited</Badge>}
                  <span className="text-xs tabular-nums text-muted" title="Cosine similarity">{e.score.toFixed(2)}</span>
                </button>
                <AnimatePresence initial={false}>
                  {isOpen && (
                    <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }}
                      transition={{ duration: move ? 0.2 : 0 }} className="overflow-hidden">
                      <p className="whitespace-pre-wrap px-4 pb-3 pl-9 text-sm text-muted">{e.text}</p>
                    </motion.div>
                  )}
                </AnimatePresence>
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}

export function ToolCalls({ run }: { run: Run }) {
  if (!run.tool_calls.length) return null;
  return (
    <Card title="Tool activity (MCP)" padded={false}>
      <ul className="divide-y divide-line text-sm">
        {run.tool_calls.map((c) => (
          <li key={c.id} className="flex flex-wrap items-center gap-3 px-4 py-2.5">
            <span className="font-mono text-[13px]">{c.tool}</span>
            <StatusBadge status={c.status} />
            {c.approval_id && <Badge>approval #{c.approval_id}</Badge>}
            <span className="ml-auto text-xs tabular-nums text-muted">{c.duration_ms} ms</span>
            {c.error && <span className="w-full text-xs text-danger">{c.error}</span>}
          </li>
        ))}
      </ul>
    </Card>
  );
}
