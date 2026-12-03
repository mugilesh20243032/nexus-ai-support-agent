import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "../shared";
import { getIdentity, setIdentity } from "../nexus/identity";
import { AgentTopology } from "../nexus/topology/AgentTopology";
import { layout, nodeState } from "../nexus/topology/layout";
import { Gauge, IdentitySwitcher, RoleGate } from "../nexus/ui";
import { workflowSteps } from "../nexus/workflow";
import { mergeEvents } from "../pages/nexus/CommandCenter";
import { fmtMetric } from "../pages/nexus/Observability";
import { ApprovalCard } from "../pages/nexus/Portal";
import { nexusApi, nx } from "../services/nexus";
import type { AgentStat, Identity, NexusEvent, Plan } from "../types/nexus";

function wrap(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={qc}><ToastProvider><MemoryRouter>{ui}</MemoryRouter></ToastProvider></QueryClientProvider>);
}

const ev = (seq: number, event_type: string, data: Record<string, unknown>, run_id = "run-1"): NexusEvent =>
  ({ seq, event_id: `e${seq}`, event_type, run_id, incident_id: "i1", conversation_id: "c1", timestamp: new Date().toISOString(), data });

const ids: Identity[] = [
  { id: "m1", organization_id: "o1", organization_name: "Northwind Labs (demo)", name: "Rachel Adams", email: "r@x", role: "it_manager", team: null, title: null, department: null, is_simulated: true },
  { id: "e1", organization_id: "o1", organization_name: "Northwind Labs (demo)", name: "Priya Raman", email: "p@x", role: "employee", team: null, title: null, department: null, is_simulated: true },
  { id: "c1", organization_id: "o2", organization_name: "Contoso Test (demo)", name: "Lukas Brandt", email: "l@x", role: "employee", team: null, title: null, department: null, is_simulated: true },
];

beforeEach(() => { localStorage.clear(); setIdentity(null); });
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe("workflow steps from real events", () => {
  const nodes = [{ id: "triage", label: "Triage" }, { id: "human_approval", label: "Human approval" }, { id: "escalate_incident", label: "Escalate" }];

  it("moves steps only on backend events and ignores other runs", () => {
    const steps = workflowSteps(nodes, [
      ev(1, "agent.started", { step: "triage" }),
      ev(2, "agent.completed", { step: "triage", duration_ms: 1200, summary: "performance + vpn" }),
      ev(3, "approval.required", { plan_id: "p" }),
      ev(4, "agent.failed", { step: "escalate_incident", error: "boom" }, "other-run"),
    ], "run-1", false);
    expect(steps.map((s) => s.status)).toEqual(["completed", "waiting_approval", "queued"]);
    expect(steps[0]).toMatchObject({ durationMs: 1200, detail: "performance + vpn" });
  });

  it("marks never-reached steps as skipped once the run is finished", () => {
    const steps = workflowSteps(nodes, [ev(1, "agent.completed", { step: "triage" })], "run-1", true);
    expect(steps.map((s) => s.status)).toEqual(["completed", "skipped", "skipped"]);
  });

  it("merges history and live events without duplicates", () => {
    expect(mergeEvents([ev(2, "a", {}), ev(1, "b", {})], [ev(2, "a", {}), ev(3, "c", {})]).map((e) => e.seq)).toEqual([1, 2, 3]);
  });
});

describe("agent topology", () => {
  const stat = (agent: string, over: Partial<AgentStat> = {}): AgentStat =>
    ({ agent, label: agent, started: 0, completed: 0, failed: 0, last_at: null, avg_ms: 0, active: false, ...over });

  it("derives node state from agent statistics", () => {
    expect(nodeState(stat("x", { active: true, completed: 3 }))).toBe("active");
    expect(nodeState(stat("x", { failed: 2, completed: 1 }))).toBe("failed");
    expect(nodeState(stat("x", { completed: 1 }))).toBe("done");
    expect(nodeState(undefined)).toBe("idle");
    const nodes = layout([stat("orchestrator"), stat("triage"), stat("network")]);
    expect(nodes.find((n) => n.id === "orchestrator")).toMatchObject({ x: 0, y: 0 });
    expect(new Set(nodes.map((n) => n.id)).size).toBe(nodes.length);
  });

  it("falls back to the accessible 2D view without WebGL", () => {
    wrap(<AgentTopology agents={[stat("orchestrator"), stat("triage", { active: true })]} edges={[["orchestrator", "triage"]]} />);
    expect(screen.getByRole("img", { name: "Agent network" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "3d" })).toBeDisabled();
    expect(screen.getByText("triage")).toBeInTheDocument();
  });
});

describe("identity", () => {
  it("sends the acting identity as a header and in SSE URLs", async () => {
    const fetch = vi.fn().mockResolvedValue(new Response("[]", { status: 200 }));
    vi.stubGlobal("fetch", fetch);
    setIdentity("e1");
    await nx.get("/devices");
    expect((fetch.mock.calls[0][1] as RequestInit).headers).toMatchObject({ "X-Employee-Id": "e1" });
    expect(nexusApi.streamUrl("/operations/events")).toBe("/api/v1/operations/events?as_employee=e1");
  });

  it("defaults to the IT manager and switches identity from the topbar", async () => {
    vi.spyOn(nexusApi, "identities").mockResolvedValue(ids);
    wrap(<IdentitySwitcher />);
    const select = await screen.findByRole("combobox", { name: "Acting as" });
    await waitFor(() => expect(getIdentity()).toBe("m1"));
    expect(screen.getByRole("group", { name: "Contoso Test (demo)" })).toBeInTheDocument();
    await userEvent.setup().selectOptions(select, "e1");
    expect(getIdentity()).toBe("e1");
  });

  it("explains staff-only views to employees instead of showing empty data", () => {
    wrap(<RoleGate allow={false}><p>secret</p></RoleGate>);
    expect(screen.getByText(/for IT staff/i)).toBeInTheDocument();
    expect(screen.queryByText("secret")).not.toBeInTheDocument();
  });
});

describe("approval card", () => {
  const plan: Plan = {
    id: "p1", incident_id: "i1", device_id: "d1", run_id: "r1", issue_code: "high_memory_app", action_id: "restart_simulated_app",
    params: { app: "Teams" }, risk_level: "R2", status: "awaiting_approval", approval_id: 4, created_at: "", updated_at: "",
    plan: { title: "Restart an application", impact: "Unsaved work in that app may be lost." }, rollback_plan: { steps: ["Reopen the application manually"] },
    policy: { outcome: "approval", reason: "R2 needs a person" }, executions: [], verification: null,
  };

  it("shows risk, parameters and rollback, and records the decision with the note", async () => {
    setIdentity("e1");
    vi.spyOn(nexusApi, "plan").mockResolvedValue(plan);
    const approve = vi.spyOn(nexusApi, "approve").mockResolvedValue({ plan_id: "p1", decision: "approve", run_id: "r1" });
    wrap(<ApprovalCard planId="p1" />);
    const card = await screen.findByRole("group", { name: /Approval: Restart an application/ });
    expect(card).toHaveTextContent("R2");
    expect(card).toHaveTextContent("app=Teams");
    expect(card).toHaveTextContent("Reopen the application manually");
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Note (optional)"), "saved my work");
    await user.click(screen.getByRole("button", { name: /approve & run/i }));
    await waitFor(() => expect(approve).toHaveBeenCalledWith("p1", "saved my work"));
  });

  it("offers no buttons once the plan is decided", async () => {
    setIdentity("e1");
    vi.spyOn(nexusApi, "plan").mockResolvedValue({ ...plan, status: "verified", verification: { id: "v", incident_id: "i1", plan_id: "p1", device_id: "d1", checks: [], success: true, verified_by: "agent", verified_at: "" } });
    wrap(<ApprovalCard planId="p1" />);
    expect(await screen.findByText("Verified")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /approve/i })).not.toBeInTheDocument();
  });
});

describe("gauge", () => {
  it("shows unknown real-device values as n/a rather than zero", () => {
    render(<><Gauge label="Battery" value={null} /><Gauge label="CPU" value={93} /></>);
    expect(screen.getByLabelText("Battery: unknown")).toHaveTextContent("n/a");
    expect(screen.getByLabelText("CPU: 93%")).toBeInTheDocument();
  });
});

describe("evaluation metric formatting", () => {
  it("shows counts as numbers, rates as percentages and missing values as n/a", () => {
    expect(fmtMetric("unsafe_executions", 0)).toBe("0");
    expect(fmtMetric("tokens_per_run", 1718)).toBe("1,718");
    expect(fmtMetric("latency_p50_s", 9.2)).toBe("9.2 s");
    expect(fmtMetric("root_cause_recall", 0.9104)).toBe("91%");
    expect(fmtMetric("offline_handled", null)).toBe("n/a");
  });
});
