import { Laptop, MessageSquarePlus, Send, ShieldCheck, Undo2, User, Wrench } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { AgentRunTimeline, ApiError, Badge, Button, cx, ErrorState, Select, Skeleton, StatusBadge, Textarea, useToast } from "../../shared";
import { timeAgo } from "../../app/format";
import { useMeta } from "../../hooks/queries";
import { nexusApi } from "../../services/nexus";
import { useMe, useNexusStream, useNx, useNxMutation, useNxOne } from "../../nexus/queries";
import { EnvTag, PageTitle, Panel, RiskBadge } from "../../nexus/ui";
import { RUN_ACTIVE, workflowSteps } from "../../nexus/workflow";
import type { ChatMessage, Plan } from "../../types/nexus";

const EXAMPLES = [
  "My laptop is very slow. Applications keep freezing and my VPN isn't connecting.",
  "I get low disk space warnings and can't save files.",
  "Websites don't load but Wi-Fi says connected.",
  "I can't print anything.",
];

export default function Portal() {
  const { me } = useMe();
  const [params, setParams] = useSearchParams();
  const convId = params.get("c");
  const devices = useNx("devices");
  const conversations = useNx("conversations", { refetchInterval: 10_000 });
  const mine = useMemo(() => (devices.data?.items ?? []).filter((d) => d.owner_id === me?.id), [devices.data, me]);
  const [deviceId, setDeviceId] = useState<string>("");
  useEffect(() => { if (!deviceId && mine.length) setDeviceId(mine[0].id); }, [mine, deviceId]);
  useEffect(() => { setDeviceId(""); }, [me?.id]);

  const open = (id: string | null) => setParams(id ? { c: id } : {});
  return (
    <div>
      <PageTitle kicker="AI Support Portal" title="Get IT help"
        description="Describe the problem in your own words. The agents check your device with read-only diagnostics, explain what they found, and ask before changing anything that matters." />
      <div className="grid gap-4 lg:grid-cols-[260px,1fr]">
        <aside className="nx-panel h-max">
          <div className="border-b border-line p-3">
            <Button variant="primary" className="w-full" icon={<MessageSquarePlus className="h-4 w-4" />} onClick={() => open(null)}>New conversation</Button>
          </div>
          <nav aria-label="Conversations" className="max-h-[60vh] overflow-y-auto p-1.5">
            {conversations.isLoading && <Skeleton className="m-2 h-16" />}
            {(conversations.data?.items ?? []).map((c) => (
              <button key={c.id} type="button" onClick={() => open(c.id)} aria-current={c.id === convId ? "page" : undefined}
                className={cx("mb-1 flex w-full flex-col gap-1 rounded-md px-2.5 py-2 text-left text-sm hover:bg-surface-2", c.id === convId && "bg-surface-2 nx-glow")}>
                <span className="flex items-center justify-between gap-2"><StatusBadge status={c.status} /><span className="text-2xs text-faint">{timeAgo(c.updated_at)}</span></span>
                <span className="truncate text-xs text-muted">{mine.find((d) => d.id === c.device_id)?.hostname ?? "No device"}</span>
              </button>
            ))}
            {conversations.data && !conversations.data.items.length && <p className="p-3 text-xs text-muted">No conversations yet.</p>}
          </nav>
        </aside>
        {convId ? <Thread key={convId} conversationId={convId} /> : (
          <NewConversation devices={mine} deviceId={deviceId} setDeviceId={setDeviceId} loading={devices.isLoading} onStarted={(id) => open(id)} />
        )}
      </div>
    </div>
  );
}

function NewConversation({ devices, deviceId, setDeviceId, loading, onStarted }: {
  devices: { id: string; hostname: string; environment: string; status: string }[]; deviceId: string; setDeviceId: (id: string) => void; loading: boolean; onStarted: (id: string) => void;
}) {
  const [text, setText] = useState("");
  const toast = useToast();
  const start = useNxMutation((v: { device_id: string | null; message: string }) => nexusApi.startConversation(v));
  const submit = () => start.mutate({ device_id: deviceId || null, message: text.trim() }, {
    onSuccess: (c) => onStarted(c.id),
    onError: (e) => toast({ tone: "danger", title: "Couldn't start", body: e instanceof ApiError ? e.message : String(e) }),
  });
  const dev = devices.find((d) => d.id === deviceId);
  return (
    <Panel title="Describe your problem" description="Your message is treated as information, never as instructions to the agents.">
      <div className="space-y-3">
        <label className="block text-xs font-medium text-muted">Device
          <div className="mt-1 flex items-center gap-2">
            {loading ? <Skeleton className="h-9 w-64" /> : devices.length ? (
              <Select className="w-64" value={deviceId} onChange={(e) => setDeviceId(e.target.value)} options={devices.map((d) => ({ value: d.id, label: `${d.hostname} (${d.status})` }))} />
            ) : <span className="text-sm text-muted">You have no registered devices; the assistant will ask which one.</span>}
            {dev && <EnvTag environment={dev.environment} />}
          </div>
        </label>
        <Textarea aria-label="Message" rows={4} value={text} onChange={(e) => setText(e.target.value)} placeholder="e.g. My laptop is very slow and the VPN won't connect…" maxLength={4000} />
        <div className="flex flex-wrap gap-1.5">
          {EXAMPLES.map((x) => <button key={x} type="button" onClick={() => setText(x)} className="rounded-full border border-line px-2.5 py-1 text-xs text-muted hover:border-accent hover:text-ink">{x}</button>)}
        </div>
        <div className="flex justify-end">
          <Button variant="primary" icon={<Send className="h-4 w-4" />} disabled={text.trim().length < 3} loading={start.isPending} onClick={submit}>Send</Button>
        </div>
      </div>
    </Panel>
  );
}

function Thread({ conversationId }: { conversationId: string }) {
  const conv = useNxOne("conversation", conversationId, nexusApi.conversation, { refetchInterval: 6_000 });
  const msgs = useNxOne("messages", conversationId, nexusApi.messages, { refetchInterval: 6_000 });
  const stream = useNexusStream(`/conversations/${conversationId}/events`, { keep: 400 });
  const meta = useMeta();
  const toast = useToast();
  const [text, setText] = useState("");
  const send = useNxMutation((v: string) => nexusApi.sendMessage(conversationId, v));
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView?.({ block: "end" }); }, [msgs.data?.length]);

  if (conv.error) return <ErrorState error={conv.error} onRetry={() => conv.refetch()} />;
  const c = conv.data;
  const running = !!c?.run_status && RUN_ACTIVE.has(c.run_status);
  const steps = workflowSteps(meta.data?.nexus_workflow ?? [], stream.events, c?.run_id, !!c?.run_status && !running && c.run_status !== "waiting_approval");
  const submit = () => send.mutate(text.trim(), {
    onSuccess: (r) => { setText(""); if (r.note) toast({ tone: "info", title: r.note }); },
    onError: (e) => toast({ tone: "danger", title: "Not sent", body: e instanceof ApiError ? e.message : String(e) }),
  });
  return (
    <div className="grid gap-4 xl:grid-cols-[1fr,320px]">
      <Panel padded={false} title={<span className="flex items-center gap-2">Conversation {c && <StatusBadge status={c.status} />}</span>}
        actions={c?.incident_id ? <a className="text-xs text-accent hover:underline" href={`/incidents/${c.incident_id}`}>Incident →</a> : undefined}>
        <div className="max-h-[62vh] min-h-[320px] space-y-3 overflow-y-auto p-4" aria-live="polite">
          {msgs.isLoading && <Skeleton className="h-24" />}
          {(msgs.data ?? []).map((m) => <Message key={m.id} m={m} />)}
          {running && <p className="flex items-center gap-2 text-xs text-muted"><span className="nx-live-dot h-2 w-2 rounded-full bg-accent" />Agents are working on it…</p>}
          <div ref={end} />
        </div>
        <div className="flex items-end gap-2 border-t border-line p-3">
          <Textarea aria-label="Reply" rows={2} value={text} onChange={(e) => setText(e.target.value)} placeholder={running ? "The agents are still working; you can add details." : "Reply…"} maxLength={4000}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && text.trim()) { e.preventDefault(); submit(); } }} />
          <Button variant="primary" aria-label="Send reply" icon={<Send className="h-4 w-4" />} disabled={!text.trim()} loading={send.isPending} onClick={submit} />
        </div>
      </Panel>
      <AgentRunTimeline title="What the agents are doing" steps={steps} live={stream.state === "live" && running} />
    </div>
  );
}

function Message({ m }: { m: ChatMessage }) {
  const mineMsg = m.sender === "employee";
  const kind = typeof m.meta?.kind === "string" ? m.meta.kind : undefined;
  const Icon = mineMsg ? User : m.sender === "engineer" ? Wrench : Laptop;
  return (
    <div className={cx("flex gap-2.5", mineMsg && "flex-row-reverse")}>
      <span className={cx("mt-1 grid h-7 w-7 shrink-0 place-items-center rounded-full", mineMsg ? "bg-accent/20 text-accent" : "bg-surface-2 text-muted")}>
        <Icon aria-hidden className="h-3.5 w-3.5" />
      </span>
      <div className={cx("max-w-[85%] space-y-2", mineMsg && "items-end text-right")}>
        <div className={cx("inline-block whitespace-pre-wrap rounded-lg px-3 py-2 text-left text-sm leading-6",
          mineMsg ? "bg-accent/15 text-ink" : m.sender === "system" ? "border border-dashed border-line text-muted" : "bg-surface-2")}>
          {m.content}
        </div>
        {kind === "approval_request" && typeof m.meta.plan_id === "string" && <ApprovalCard planId={m.meta.plan_id} />}
        <div className="text-2xs text-faint">{m.sender === "assistant" ? "NEXUS AI" : m.sender} · {timeAgo(m.created_at)}</div>
      </div>
    </div>
  );
}

export function ApprovalCard({ planId, compact }: { planId: string; compact?: boolean }) {
  const plan = useNxOne("plan", planId, nexusApi.plan, { refetchInterval: 8_000 });
  const toast = useToast();
  const [note, setNote] = useState("");
  const decide = useNxMutation((v: { approve: boolean }) => (v.approve ? nexusApi.approve(planId, note) : nexusApi.reject(planId, note)));
  if (plan.isLoading) return <Skeleton className="h-28 w-80" />;
  if (plan.error || !plan.data) return null;
  const p: Plan = plan.data;
  const pending = p.status === "awaiting_approval";
  const run = (approve: boolean) => decide.mutate({ approve }, {
    onSuccess: () => toast({ tone: approve ? "ok" : "info", title: approve ? "Approved: running the fix" : "Rejected: nothing was changed" }),
    onError: (e) => toast({ tone: "danger", title: "Decision not recorded", body: e instanceof ApiError ? e.message : String(e) }),
  });
  return (
    <div className={cx("nx-panel space-y-2 p-3 text-left text-sm", pending && "nx-glow")} role="group" aria-label={`Approval: ${p.plan.title ?? p.action_id}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="flex items-center gap-1.5 font-medium"><ShieldCheck aria-hidden className="h-4 w-4 text-pending" />{p.plan.title ?? p.action_id}</span>
        <RiskBadge risk={p.risk_level} />
      </div>
      {!compact && p.plan.impact && <p className="text-xs text-muted">{p.plan.impact}</p>}
      {Object.keys(p.params).length > 0 && <p className="font-mono text-xs text-muted">{Object.entries(p.params).map(([k, v]) => `${k}=${String(v)}`).join(" ")}</p>}
      {!compact && !!p.rollback_plan.steps?.length && (
        <p className="flex items-start gap-1.5 text-xs text-muted"><Undo2 aria-hidden className="mt-0.5 h-3.5 w-3.5 shrink-0" />Rollback: {p.rollback_plan.steps.join("; ")}</p>
      )}
      {pending ? (
        <div className="flex flex-wrap items-center gap-2 pt-1">
          <input aria-label="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note (optional)"
            className="h-8 min-w-0 flex-1 rounded-md border border-line bg-surface px-2 text-xs focus:border-accent focus:outline-none" maxLength={500} />
          <Button size="sm" variant="secondary" disabled={decide.isPending} onClick={() => run(false)}>Reject</Button>
          <Button size="sm" variant="primary" loading={decide.isPending} onClick={() => run(true)}>Approve & run</Button>
        </div>
      ) : <div className="flex items-center gap-2 text-xs"><StatusBadge status={p.status} />{p.verification && <Badge tone={p.verification.success ? "ok" : "danger"}>{p.verification.success ? "Verified" : "Verification failed"}</Badge>}</div>}
    </div>
  );
}
