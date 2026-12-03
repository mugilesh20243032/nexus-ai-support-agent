import { useState } from "react";
import { Link } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import { Badge, Button, Card, EmptyState, ErrorState, PageHeader, Skeleton, Tabs, useMotionSafe } from "../shared";
import { ApprovalReview } from "../components/agent/ApprovalReview";
import { useApprovals } from "../hooks/queries";
import type { Approval } from "../types/api";
import { ACTION_LABEL, timeAgo, URGENCY_TONE } from "../app/format";

export default function Approvals() {
  const [tab, setTab] = useState<"pending" | "decided">("pending");
  const list = useApprovals(tab === "pending" ? "pending" : "approved,rejected,consumed");
  const [active, setActive] = useState<Approval | null>(null);
  const move = useMotionSafe();

  return (
    <div>
      <PageHeader title="Approval queue" description="Sensitive actions (closing a ticket, replying to a customer) wait here for a human decision." />
      <div className="mb-4"><Tabs value={tab} onChange={setTab} tabs={[{ id: "pending", label: "Pending" }, { id: "decided", label: "Decided" }]} /></div>
      {list.isError ? <ErrorState error={list.error} onRetry={() => list.refetch()} /> :
        list.isLoading ? <div className="space-y-3">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-20" />)}</div> :
          !list.data?.length ? <EmptyState title={tab === "pending" ? "Nothing waiting for approval" : "No decisions yet"}
            description={tab === "pending" ? "When the agent proposes a sensitive action, it appears here." : undefined} /> : (
            <ul className="space-y-3">
              <AnimatePresence initial={false}>
                {list.data.map((a) => (
                  <motion.li key={a.id} layout={move} initial={{ opacity: 0, y: move ? 6 : 0 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, x: move ? 24 : 0 }}>
                    <Card>
                      <div className="flex flex-wrap items-center gap-3">
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-medium">{ACTION_LABEL[a.action]}</span>
                            {a.ticket_urgency && <Badge tone={URGENCY_TONE[a.ticket_urgency]}>{a.ticket_urgency}</Badge>}
                            {tab === "decided" && <Badge tone={a.status === "rejected" ? "danger" : "ok"}>{a.status === "consumed" ? "approved · executed" : a.status}</Badge>}
                          </div>
                          <Link to={`/tickets/${a.ticket_id}`} className="mt-0.5 block truncate text-sm text-muted hover:text-ink">#{a.ticket_id} · {a.ticket_subject}</Link>
                          <p className="mt-1 line-clamp-2 text-xs text-muted">{a.payload.action_reason}</p>
                        </div>
                        <div className="text-right text-xs text-faint">
                          {tab === "pending" ? `requested ${timeAgo(a.created_at)}` : `${a.decided_by ?? "?"} · ${a.decided_at ? timeAgo(a.decided_at) : ""}`}
                        </div>
                        {tab === "pending" && <Button variant="primary" onClick={() => setActive(a)}>Review</Button>}
                      </div>
                    </Card>
                  </motion.li>
                ))}
              </AnimatePresence>
            </ul>
          )}
      {active && <ApprovalReview approval={active} open={!!active} onClose={() => setActive(null)} />}
    </div>
  );
}
