import { expect, test, type Page } from "@playwright/test";

const shots = (name: string) => `artifacts/screenshots/${name}.png`;

async function createTicket(page: Page, subject: string, body: string) {
  await page.goto("/tickets");
  await page.getByRole("button", { name: "New ticket" }).first().click();
  const dialog = page.getByRole("dialog", { name: "New support ticket" });
  await dialog.getByLabel("Subject").fill(subject);
  await dialog.getByLabel("Description").fill(body);
  await dialog.getByLabel("Customer email").fill("e2e@customer.example");
  await dialog.getByRole("button", { name: "Create ticket" }).click();
  await expect(page.getByRole("heading", { level: 1, name: subject })).toBeVisible();
}

async function runAgentToApproval(page: Page) {
  await page.getByRole("button", { name: /^Run agent/ }).first().click();   // header action (the empty state repeats it)
  const timeline = page.getByRole("region", { name: "Agent run" });
  await expect(timeline).toBeVisible();
  // real backend events drive these: classification finishes first
  await expect(timeline.getByText("Classify ticket").locator("..")).toContainText("completed");
  await expect(page.getByText("Approval needed:")).toBeVisible();
}

async function approve(page: Page, decision: "Approve & run" | "Reject") {
  await page.getByRole("button", { name: "Review & decide" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("only runs after an approval is recorded");
  await expect(dialog.getByRole("button", { name: decision })).toBeDisabled();      // no anonymous approvals
  await dialog.getByLabel(/your name/i).fill("E2E Reviewer");
  await page.screenshot({ path: shots("approval-dialog"), fullPage: false });
  await dialog.getByRole("button", { name: decision }).click();
  await expect(dialog).toBeHidden();
}

test("dashboard renders live KPIs and charts", async ({ page }) => {
  await page.goto("/support");
  await expect(page.getByRole("heading", { name: "Operations dashboard" })).toBeVisible();
  for (const kpi of ["Open tickets", "Pending approvals", "Escalated"]) await expect(page.getByText(kpi, { exact: true })).toBeVisible();
  await expect(page.getByText("Tickets by category")).toBeVisible();
  await page.screenshot({ path: shots("dashboard"), fullPage: true });
});

test("happy path: triage, evidence, human approval, MCP action, audit", async ({ page }) => {
  const subject = `Password reset email never arrives ${Date.now()}`;
  await createTicket(page, subject, "I requested a password reset three times today and the email never arrived. I already checked spam.");
  await runAgentToApproval(page);
  await expect(page.getByRole("heading", { name: /Retrieved evidence/ })).toBeVisible();
  await expect(page.getByText("Decision summary")).toBeVisible();
  await page.screenshot({ path: shots("ticket-awaiting-approval"), fullPage: true });
  await approve(page, "Approve & run");
  await expect(page.getByText("Sent replies (simulated outbox)")).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 }).locator("..")).toContainText("resolved");
  await expect(page.getByRole("region", { name: "Agent run" })).toContainText("completed");
  await expect(page.getByText("Approval decided")).toBeVisible();      // audit trail
  await page.screenshot({ path: shots("ticket-resolved"), fullPage: true });
});

test("reject path: nothing executes and the ticket returns to the queue", async ({ page }) => {
  await createTicket(page, `Reset link says expired ${Date.now()}`, "The password reset link says invalid or expired every single time I open it.");
  await runAgentToApproval(page);
  await approve(page, "Reject");
  await expect(page.getByRole("heading", { level: 1 }).locator("..")).toContainText("open");
  await expect(page.getByText("Sent replies (simulated outbox)")).toHaveCount(0);
  await expect(page.getByText("Tool activity (MCP)")).toHaveCount(0);
});

test("failure + recovery: a tool outage is visible and retry resumes from the checkpoint", async ({ page }) => {
  // #fault markers make the MCP server fail the first call for this approval (FAULT_INJECTION_ENABLED=true)
  await createTicket(page, `Password reset not arriving ${Date.now()}`,
    "My password reset email is not arriving at all, I checked spam. #fault:send_customer_reply #fault:close_ticket");
  await runAgentToApproval(page);
  await approve(page, "Approve & run");
  await expect(page.getByText("The server ran into a problem").or(page.getByText("Something went wrong"))).toBeVisible();
  await expect(page.getByRole("alert").filter({ hasText: /simulated .* outage/ })).toBeVisible();
  await page.screenshot({ path: shots("tool-failure"), fullPage: true });
  await page.getByRole("button", { name: "Retry from last checkpoint" }).click();
  await expect(page.getByRole("region", { name: "Agent run" })).toContainText("completed");
  await expect(page.locator("section", { has: page.getByRole("heading", { name: "Tool activity (MCP)" }) })).toContainText("succeeded");
});

test("inbox: search, filter and expand rows", async ({ page }) => {
  await page.goto("/tickets");
  await page.getByLabel("Search tickets").fill("API key");
  await expect(page.getByRole("row").filter({ hasText: /API key/i }).first()).toBeVisible();
  await page.getByRole("button", { name: "Expand row" }).first().click();
  await expect(page.getByRole("button", { name: "Collapse row" }).first()).toHaveAttribute("aria-expanded", "true");
  await page.getByLabel("Status").selectOption("closed");
  await page.getByLabel("Search tickets").fill("zzz-no-match");
  await expect(page.getByText("No tickets match these filters")).toBeVisible();
  await page.screenshot({ path: shots("inbox-empty-filter"), fullPage: false });
});
