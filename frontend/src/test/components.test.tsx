import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { ApiError, createApiClient, DataTable, ErrorState, StatusBadge, ToastProvider, stepsFromEvents, type Column } from "../shared";
import { ApprovalReview } from "../components/agent/ApprovalReview";
import { api } from "../services/api";
import type { Approval } from "../types/api";

function wrap(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={qc}><ToastProvider>{ui}</ToastProvider></QueryClientProvider>);
}

const approval: Approval = {
  id: 7, run_id: "r1", ticket_id: 3, action: "send_customer_reply", status: "pending",
  payload: { customer_reply: "Please reset your password using the link.", internal_steps: ["check logs"], action_reason: "covered by KB", cited_chunk_ids: ["login-password-reset#overview"] },
  decided_by: null, decision_note: null, decided_at: null, created_at: new Date().toISOString(),
};

describe("ApprovalReview", () => {
  beforeEach(() => localStorage.clear());

  it("shows the exact message that will be sent and blocks decisions until a name is given", async () => {
    const decide = vi.spyOn(api, "decide").mockResolvedValue({ ...approval, status: "approved" });
    const user = userEvent.setup();
    wrap(<ApprovalReview approval={approval} open onClose={() => {}} />);
    expect(screen.getByRole("dialog")).toHaveTextContent("Please reset your password using the link.");
    const approve = screen.getByRole("button", { name: /approve & run/i });
    expect(approve).toBeDisabled();
    expect(screen.getByRole("button", { name: /reject/i })).toBeDisabled();
    await user.type(screen.getByLabelText(/your name/i), "Dana Ops");
    expect(approve).toBeEnabled();
    await user.click(approve);
    await waitFor(() => expect(decide).toHaveBeenCalledWith(7, { decision: "approve", approver: "Dana Ops", note: undefined }));
  });

  it("closes on Escape", async () => {
    const onClose = vi.fn();
    wrap(<ApprovalReview approval={approval} open onClose={onClose} />);
    await userEvent.setup().keyboard("{Escape}");
    expect(onClose).toHaveBeenCalled();
  });
});

describe("api client", () => {
  it("turns the backend error envelope into a typed ApiError", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({
      error: { code: "conflict", message: "Approval 7 is already approved", request_id: "abc123", details: null } }), { status: 409 })));
    const c = createApiClient("/api/v1");
    const err = await c.post("/approvals/7/decision", {}).catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 409, code: "conflict", requestId: "abc123", message: "Approval 7 is already approved" });
    vi.unstubAllGlobals();
  });

  it("reports network failures and non-JSON gateway errors clearly", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(createApiClient("/api").get("/x")).rejects.toMatchObject({ code: "network_error" });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("<html>bad gateway</html>", { status: 502 })));
    await expect(createApiClient("/api").get("/x")).rejects.toMatchObject({ code: "upstream_unavailable" });
    vi.unstubAllGlobals();
  });

  it("times out", async () => {
    vi.stubGlobal("fetch", vi.fn((_u: string, init: RequestInit) => new Promise((_, rej) => {
      init.signal?.addEventListener("abort", () => rej(new DOMException("aborted", "AbortError")));
    })));
    await expect(createApiClient("/api", { timeoutMs: 20 }).get("/slow")).rejects.toMatchObject({ code: "timeout" });
    vi.unstubAllGlobals();
  });
});

describe("ErrorState", () => {
  it("distinguishes validation errors (no retry) from server errors (retry)", async () => {
    const retry = vi.fn();
    const { rerender } = render(<ErrorState error={new ApiError(422, "validation_error", "Request validation failed")} onRetry={retry} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Some input wasn't accepted");
    expect(screen.queryByRole("button", { name: /retry/i })).toBeNull();
    rerender(<ErrorState error={new ApiError(0, "timeout", "slow")} onRetry={retry} />);
    expect(screen.getByRole("alert")).toHaveTextContent("That took too long");
    await userEvent.setup().click(screen.getByRole("button", { name: /retry/i }));
    expect(retry).toHaveBeenCalled();
  });
});

describe("DataTable", () => {
  const rows = [{ id: "a", n: 3 }, { id: "b", n: 1 }, { id: "c", n: 2 }];
  type Row = { id: string; n: number };
  const cols: Column<Row>[] = [{ key: "n", header: "Number", cell: (r) => String(r.n), sortValue: (r) => r.n }];

  it("sorts with aria-sort and expands rows accessibly", async () => {
    const user = userEvent.setup();
    render(<DataTable rows={rows} columns={cols} rowKey={(r) => r.id} expand={(r) => <span>details {r.id}</span>} />);
    await user.click(screen.getByRole("button", { name: /number/i }));
    expect(screen.getByRole("columnheader", { name: /number/i })).toHaveAttribute("aria-sort", "ascending");
    expect(screen.getAllByRole("cell").filter((c) => /^\d$/.test(c.textContent ?? "")).map((c) => c.textContent)).toEqual(["1", "2", "3"]);
    const [first] = screen.getAllByRole("button", { name: /expand row/i });
    await user.click(first);
    expect(first).toHaveAttribute("aria-expanded", "true");
    expect(await screen.findByText("details b")).toBeInTheDocument();
  });

  it("shows an empty state instead of a blank table", () => {
    render(<DataTable rows={[]} columns={cols} rowKey={(r) => r.id} empty={<p>Nothing to show</p>} />);
    expect(screen.getByText("Nothing to show")).toBeInTheDocument();
  });
});

describe("workflow status mapping", () => {
  it("builds timeline steps from real node events", () => {
    const steps = stepsFromEvents(
      [{ id: "classify_ticket", label: "Classify" }, { id: "retrieve_knowledge", label: "Retrieve" }, { id: "human_approval", label: "Approve" }],
      [{ node: "classify_ticket", status: "running" }, { node: "classify_ticket", status: "completed", duration_ms: 900, summary: "billing" },
       { node: "retrieve_knowledge", status: "failed", error: "KB down" }]);
    expect(steps.map((s) => s.status)).toEqual(["completed", "failed", "queued"]);
    expect(steps[0]).toMatchObject({ durationMs: 900, detail: "billing" });
    expect(steps[1].error).toBe("KB down");
  });

  it("colours statuses consistently", () => {
    render(<><StatusBadge status="waiting_approval" /><StatusBadge status="failed" /></>);
    expect(screen.getByText("waiting approval")).toBeInTheDocument();
    expect(screen.getByText("failed").className).toMatch(/danger/);
    expect(screen.getByText("waiting approval").className).toMatch(/pending/);
  });
});
