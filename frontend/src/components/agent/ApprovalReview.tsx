import { useState } from "react";
import { ApprovalDialog, Field, Input, Textarea, useLocalStorage, useToast, ErrorState } from "../../shared";
import { useDecide } from "../../hooks/queries";
import type { Approval } from "../../types/api";
import { ACTION_LABEL } from "../../app/format";

/** Shows exactly what will run if approved: the server executes this payload, not a re-generated one. */
export function ApprovalReview({ approval, open, onClose }: { approval: Approval; open: boolean; onClose: () => void }) {
  const [approver, setApprover] = useLocalStorage("approver-name", "");
  const [note, setNote] = useState("");
  const decide = useDecide();
  const toast = useToast();
  const busy = decide.isPending ? (decide.variables?.decision ?? null) : null;
  const nameOk = approver.trim().length >= 2;

  async function onDecide(decision: "approve" | "reject") {
    if (!nameOk) return;
    try {
      await decide.mutateAsync({ approvalId: approval.id, decision, approver: approver.trim(), note: note || undefined });
      toast({ tone: decision === "approve" ? "ok" : "info", title: decision === "approve" ? "Approved. Running the action…" : "Rejected. Nothing was executed." });
      setNote("");
      onClose();
    } catch { /* shown inline below */ }
  }

  return (
    <ApprovalDialog open={open} onClose={onClose} action={ACTION_LABEL[approval.action] ?? approval.action} onDecide={onDecide} busy={busy} disabled={!nameOk}>
      <div className="space-y-4 text-sm">
        {approval.payload.customer_reply && approval.action === "send_customer_reply" && (
          <div>
            <div className="mb-1 text-xs font-medium text-muted">Message that will be sent (simulated outbox)</div>
            <div className="whitespace-pre-wrap rounded-md border border-line bg-surface-2/50 p-3">{approval.payload.customer_reply}</div>
          </div>
        )}
        {!!approval.payload.internal_steps?.length && (
          <div>
            <div className="mb-1 text-xs font-medium text-muted">Internal steps</div>
            <ul className="list-disc space-y-0.5 pl-5">{approval.payload.internal_steps.map((s, i) => <li key={i}>{s}</li>)}</ul>
          </div>
        )}
        <p className="text-xs text-muted">Reason: {approval.payload.action_reason?.replace(/\.+$/, "")}. Sources cited: {approval.payload.cited_chunk_ids?.join(", ") || "none"}.</p>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Your name (recorded in the audit log)" htmlFor="approver" error={approver && !nameOk ? "At least 2 characters" : undefined}>
            <Input id="approver" value={approver} onChange={(e) => setApprover(e.target.value)} autoComplete="name" />
          </Field>
          <Field label="Note (optional)" htmlFor="note">
            <Textarea id="note" rows={1} value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
          </Field>
        </div>
        {!nameOk && <p className="text-xs text-warn">Enter your name to approve or reject.</p>}
        {decide.isError && <ErrorState compact error={decide.error} />}
      </div>
    </ApprovalDialog>
  );
}
