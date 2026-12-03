import { useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Badge, Button, Card, DataTable, EmptyState, ErrorState, FilterBar, PageHeader, SearchInput, Select, StatusBadge, useDebounced,
  type Column } from "../shared";
import { NewTicketDialog } from "../components/tickets/NewTicketDialog";
import { useTickets } from "../hooks/queries";
import type { Ticket } from "../types/api";
import { label, timeAgo, URGENCY_TONE } from "../app/format";

const PAGE = 15;
const opt = (vals: string[], all: string) => [{ value: "", label: all }, ...vals.map((v) => ({ value: v, label: label(v) }))];

export default function Inbox() {
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState(params.get("q") ?? "");
  const [creating, setCreating] = useState(false);
  const navigate = useNavigate();
  const debounced = useDebounced(q);
  const status = params.get("status") ?? "";
  const category = params.get("category") ?? "";
  const urgency = params.get("urgency") ?? "";
  const offset = Number(params.get("offset") ?? 0);
  const sort = params.get("sort") ?? "created_at";
  const order = (params.get("order") as "asc" | "desc") ?? "desc";
  const set = (k: string, v: string) => { const n = new URLSearchParams(params); if (v) n.set(k, v); else n.delete(k); if (k !== "offset") n.delete("offset"); setParams(n, { replace: true }); };

  const tickets = useTickets({ status, category, urgency, q: debounced, sort, order, limit: PAGE, offset });

  const columns: Column<Ticket>[] = [
    { key: "id", header: "#", cell: (t) => <span className="font-mono text-xs text-faint">{t.id}</span>, className: "w-12" },
    { key: "subject", header: "Subject", cell: (t) => <span className="font-medium">{t.subject}</span> },
    { key: "category", header: "Category", cell: (t) => <span className="text-muted">{label(t.category)}</span> },
    { key: "urgency", header: "Priority", cell: (t) => t.urgency ? <Badge tone={URGENCY_TONE[t.urgency]}>{t.urgency}</Badge> : <span className="text-faint">—</span> },
    { key: "status", header: "Status", cell: (t) => <StatusBadge status={t.status} /> },
    { key: "agent", header: "Agent run", cell: (t) => t.latest_run_status ? <StatusBadge status={t.latest_run_status} /> : <span className="text-xs text-faint">not run</span> },
    { key: "updated_at", header: "Updated", cell: (t) => <span className="whitespace-nowrap text-xs text-muted">{timeAgo(t.updated_at)}</span> },
  ];

  const data = tickets.data;
  return (
    <div>
      <PageHeader title="Ticket inbox" description="Search, filter and open tickets. Expand a row to preview it."
        actions={<Button variant="primary" onClick={() => setCreating(true)}>New ticket</Button>} />
      <Card padded={false}>
        <FilterBar>
          <SearchInput value={q} onChange={(v) => { setQ(v); set("q", v); }} placeholder="Search subject, text or email" label="Search tickets" />
          <Select aria-label="Status" className="w-40" value={status} onChange={(e) => set("status", e.target.value)}
            options={opt(["open", "in_progress", "waiting_approval", "escalated", "resolved", "closed"], "All statuses")} />
          <Select aria-label="Category" className="w-40" value={category} onChange={(e) => set("category", e.target.value)}
            options={opt(["billing", "login", "bug", "outage", "feature_request", "account", "security"], "All categories")} />
          <Select aria-label="Urgency" className="w-36" value={urgency} onChange={(e) => set("urgency", e.target.value)}
            options={opt(["critical", "high", "medium", "low"], "Any priority")} />
        </FilterBar>
        {tickets.isError ? <div className="p-4"><ErrorState error={tickets.error} onRetry={() => tickets.refetch()} /></div> : (
          <DataTable rows={data?.items} columns={columns} rowKey={(t) => String(t.id)} loading={tickets.isLoading} caption="Support tickets"
            rowVersion={(t) => `${t.status}|${t.latest_run_status}|${t.updated_at}`}
            sort={{ key: sort, dir: order }} onSortChange={(s) => { const n = new URLSearchParams(params); n.set("sort", s.key === "subject" ? "created_at" : s.key); n.set("order", s.dir); n.delete("offset"); setParams(n, { replace: true }); }}
            onRowClick={(t) => navigate(`/tickets/${t.id}`)}
            expand={(t) => (
              <div className="space-y-2 text-sm">
                <p className="whitespace-pre-wrap text-muted">{t.body.length > 600 ? `${t.body.slice(0, 600)}…` : t.body}</p>
                <div className="flex flex-wrap gap-3 text-xs text-faint"><span>{t.customer_email}</span><span>via {t.channel}</span>
                  {t.escalation_team && <span>escalated to {t.escalation_team}</span>}</div>
              </div>
            )}
            empty={<EmptyState title={q || status || category || urgency ? "No tickets match these filters" : "The inbox is empty"}
              description={q || status || category || urgency ? "Try clearing a filter." : "Create a ticket to try the agent."}
              action={<Button onClick={() => setCreating(true)}>New ticket</Button>} />} />
        )}
        {data && data.total > PAGE && (
          <div className="flex items-center justify-between border-t border-line px-4 py-3 text-sm text-muted">
            <span>{offset + 1}–{Math.min(offset + PAGE, data.total)} of {data.total}</span>
            <div className="flex gap-2">
              <Button size="sm" disabled={offset === 0} onClick={() => set("offset", String(Math.max(0, offset - PAGE)))}>Previous</Button>
              <Button size="sm" disabled={offset + PAGE >= data.total} onClick={() => set("offset", String(offset + PAGE))}>Next</Button>
            </div>
          </div>
        )}
      </Card>
      <NewTicketDialog open={creating} onClose={() => setCreating(false)} onCreated={(t) => { setCreating(false); navigate(`/tickets/${t.id}`); }} />
    </div>
  );
}
