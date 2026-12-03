import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

// NEXUS journeys against the real stack and the real model. Each run registers its own simulated device so it never
// depends on (or disturbs) the seeded demo devices.

type Identity = { id: string; name: string; role: string; organization_name: string };

async function people(request: APIRequestContext): Promise<Record<string, Identity>> {
  const r = await request.get("/api/v1/identities");
  expect(r.ok()).toBeTruthy();
  const list = (await r.json()) as Identity[];
  return Object.fromEntries(list.map((i) => [i.name.split(" ")[0].toLowerCase(), i]));
}

async function actAs(page: Page, id: string) {
  await page.addInitScript((v) => localStorage.setItem("nexus-identity", v), id);
}

async function newDevice(request: APIRequestContext, ownerId: string, profile: string): Promise<{ id: string; hostname: string }> {
  const hostname = `E2E-${profile.replace(/[^a-z0-9]/gi, "").slice(0, 6).toUpperCase()}-${Date.now().toString(36).toUpperCase()}`;
  const r = await request.post("/api/v1/devices", { data: { hostname, os_type: "windows", profile }, headers: { "X-Employee-Id": ownerId } });
  expect(r.status(), await r.text()).toBe(201);
  return r.json();
}

async function startChat(page: Page, device: { id: string }, text: string) {
  await page.goto("/portal");
  await expect(page.getByRole("heading", { name: "Get IT help" })).toBeVisible();
  await page.getByLabel("Device").selectOption(device.id);
  await page.getByLabel("Message").fill(text);
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(page).toHaveURL(/\/portal\?c=/);
}

test("command center and all nine sections render for the IT manager", async ({ page, request }) => {
  const p = await people(request);
  await actAs(page, p.rachel.id);
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Autonomous IT operations" })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Acting as" })).toHaveValue(p.rachel.id);
  await expect(page.getByText("Live", { exact: true })).toBeVisible({ timeout: 15_000 });   // SSE through nginx
  await page.waitForTimeout(3000);                                                           // lazy 3D scene
  await page.screenshot({ path: "artifacts/nexus-01-command-center.png" });
  const sections: [string, string, string][] = [
    ["Support Portal", "Get IT help", "02-portal"],
    ["Device Intelligence", "Devices", "03-devices"],
    ["Agent Operations", "Agents at work", "04-agents"],
    ["Incidents", "Incidents", "05-incidents"],
    ["Workforce", "Engineers & skills", "06-workforce"],
    ["Technician Workspace", "Technician queue", "07-technician"],
    ["Approval Center", "Remediation approvals", "08-approvals"],
    ["Observability", "Runs, latency, tools and evaluation", "09-observability"],
  ];
  for (const [nav, heading, shot] of sections) {
    await page.getByRole("complementary", { name: "Main navigation" }).getByRole("link", { name: nav, exact: true }).click();
    await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
    await page.waitForTimeout(600);
    await page.screenshot({ path: `artifacts/nexus-${shot}.png` });
  }
  await page.goto("/devices");
  await page.getByRole("link", { name: /Open NW-LT-MARCUS/ }).click();
  await expect(page.getByLabel(/^Disk: /)).toBeVisible();
  await page.getByRole("button", { name: "Run read-only diagnostics" }).click();
  await expect(page.getByRole("heading", { name: "Diagnostic findings" })).toBeVisible();
  await page.screenshot({ path: "artifacts/nexus-10-device-detail.png", fullPage: true });
});

test("employee: R2 fix is proposed, approved in chat, executed and verified", async ({ page, request }) => {
  const p = await people(request);
  const dev = await newDevice(request, p.tom.id, "printer_service");
  await actAs(page, p.tom.id);
  await startChat(page, dev, "I can't print anything, the print queue seems stuck.");
  const card = page.getByRole("group", { name: /Approval: Restart a system service/ });
  await expect(card).toBeVisible({ timeout: 200_000 });
  await expect(card).toContainText("R2");
  await expect(card).toContainText("service=Spooler");
  await expect(page.getByRole("region", { name: "What the agents are doing" })).toContainText("Human approval");
  await page.screenshot({ path: "artifacts/nexus-11-approval-in-chat.png" });
  await card.getByLabel("Note (optional)").fill("go ahead");
  await card.getByRole("button", { name: /approve & run/i }).click();
  await expect(card).toContainText("Verified", { timeout: 120_000 });
  await expect(page.getByText(/I fixed and verified/i).first()).toBeVisible({ timeout: 60_000 });
  await page.screenshot({ path: "artifacts/nexus-12-verified.png" });
});

test("employee rejects: nothing runs and the incident goes to a matched engineer", async ({ page, request }) => {
  const p = await people(request);
  const dev = await newDevice(request, p.aisha.id, "dns_broken");
  await actAs(page, p.aisha.id);
  await startChat(page, dev, "Websites don't load but the Wi-Fi says connected.");
  const card = page.getByRole("group", { name: /Approval: Reset DNS configuration/ });
  await expect(card).toBeVisible({ timeout: 200_000 });
  await card.getByRole("button", { name: "Reject" }).click();
  await expect(card).toContainText("rejected", { timeout: 60_000 });
  await expect(page.getByText(/assigned it to .* \(simulated engineer\)/)).toBeVisible({ timeout: 120_000 });
  // the explainable match is visible on the incident page
  await page.getByRole("link", { name: "Incident →" }).click();
  await expect(page.getByRole("heading", { name: "Engineer matching" })).toBeVisible();
  await page.screenshot({ path: "artifacts/nexus-13-escalated-incident.png", fullPage: true });
});

test("employees cannot open IT staff views", async ({ page, request }) => {
  const p = await people(request);
  await actAs(page, p.priya.id);
  await page.goto("/agents");
  await expect(page.getByText("This view is for IT staff")).toBeVisible();
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Open the Support Portal" })).toBeVisible();
});
