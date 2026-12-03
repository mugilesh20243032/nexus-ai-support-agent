# NEXUS AI: Autonomous IT Support Operations

A multi-agent IT support system. An employee describes a problem in plain words, and specialist agents run read-only diagnostics on the device and find the root cause from measured evidence. NEXUS then:
- fixes low-risk issues under policy;
- **asks a person before anything riskier**;
- verifies every fix by re-measuring the device;
- routes what it may not fix to the best-qualified engineer, with an explainable score.

Built with LangGraph, FastAPI, PostgreSQL, Qdrant, an MCP tool server (the security boundary) and a React/TypeScript operations console with a 3D agent view.

> NEXUS grew out of the original **AI Support Operations Agent** (ticket triage with human-approved actions). That workflow, its API and its UI pages are unchanged and still run side by side: every NEXUS incident also owns a ticket in the original inbox.

![Command Center](docs/screenshots/nexus-01-command-center.png)

**Everything simulated is labelled as simulated.** Demo people, organizations, engineers and most devices are synthetic. Two devices are real and strictly read-only:
- `THIS-COMPUTER` (through the optional host probe);
- the API's own container.

## What happens when an employee asks for help
"My laptop is very slow, applications keep freezing and my VPN isn't connecting." This is the blueprint scenario, verified live on 3 Dec 2026 with `qwen2.5:3b`.

| Step | Who | What |
|---|---|---|
| Triage | model call 1 | Classifies the message (treated as untrusted data): performance + VPN, sev2 |
| Investigation plan | code | Chooses specialist agents from the triage **and** from keywords in the message, so a misleading message can't hide a fault |
| Diagnostics | Device, Network, OS and Security agents via MCP (read-only, R0) | Memory 94% with Teams at 7.4 GB and not responding; VPN refused with an expired client certificate |
| Knowledge | RAG over 12 IT runbooks | Runbook sections for a hung app and an expired VPN certificate |
| Root cause | model call 2, then grounding checks | Two issues, each tied to measured finding IDs. Claims not backed by a finding are dropped, and findings the model ignored are added from rules |
| Plans and policy | code | Restart Teams is **R2** and waits for a person. Re-issue the VPN certificate is **R3**, so it is blocked and goes to a specialist |
| Approval | the employee or IT, in chat or the Approval Center | Approves the restart. The approval is scoped to this plan and device, expires in 30 min and can be used once |
| Execution | MCP server | Re-checks organization, device, plan, parameters, approval scope, expiry and single use; idempotent; one bounded retry |
| Verification | MCP + device | Teams is responding and memory is below 85%, so the fix is **verified** |
| Escalation | workforce matching | The VPN work needs `vpn` + `networking`. Daniel scores 92.5 and is assigned; Sofia is excluded because her VPN certification lapsed |
| Engineer | simulated technician | Accepts, follows the playbook, repairs through the same MCP tools, verifies, closes, and tells the employee |

The live run took 27 s to diagnose. The approved fix was executed and verified 4 s after approval, and the simulated engineer resolved the incident about 50 s later.

## Safety model
- **The model proposes; deterministic code decides.**
  - Two model calls per run: triage and root cause.
  - Policy, approval, execution, verification and assignment are code.
- **Risk classes:**

  | Class | Meaning | Examples |
  |---|---|---|
  | R0 | Read-only, always allowed | health, processes, network, DNS, services, security posture |
  | R1 | Low impact; runs only if the organization enables `autonomous_r1` | clear temp files, reconnect VPN |
  | R2 | Needs an explicit human approval | restart an app or service, reset DNS |
  | R3 | Never automated; routed to a qualified engineer | VPN certificate, malware response, re-enable protection, driver, OS updates |

  Additional rules:
  - Any open security issue freezes all automation on that device.
  - Real devices are always read-only.
  - Only catalog actions exist. There is no shell, exec or command tool, and a test enforces that.
- **The MCP server is the boundary.** It re-checks every condition independently, so a confused or injected agent cannot act.
  - Organization, device and plan must match.
  - Parameters must equal the plan's.
  - The approval must be approved, unexpired and unused, and a policy authorization can't stand in for a human on R2.
  - Idempotency keys make replays report instead of repeat.
- **Tenancy and identity.**
  - The `X-Employee-Id` header is a dev identity, picked with the **Acting as** switcher; the server derives organization and role from its database.
  - Other organizations' rows return 404, and employees see only their own devices and incidents.
  - NEXUS runs on the legacy `/runs` API need the same identity, and device approvals never appear on the legacy approvals API.
- **Durable.**
  - Approval pauses use the LangGraph Postgres checkpointer.
  - A sweeper expires stale approvals, re-matches assignments that missed the acceptance SLA, and prunes old metrics.
  - Every step is written to an event log that drives the UI over resumable SSE.

## The console (http://localhost:4101)
Use **Acting as** in the top bar to switch between the synthetic employee, engineer and IT-manager identities.

| Section | Shows |
|---|---|
| Command Center | KPIs (open incidents, autonomous resolution, MTTR, SLA breaches, pending approvals), a live 3D agent network, a live activity feed, incidents by status, engineer workload |
| AI Support Portal | Employee chat with device choice. Live "what the agents are doing" timeline; approval cards with risk, impact and rollback right in the conversation |
| Device Intelligence | Fleet cards (simulated / real), health gauges, history chart, on-demand read-only diagnostics with findings and evidence, remediation history |
| Agent Operations | 3D/2D topology, per-agent runs, failures and latency, agent event stream |
| Incidents | Filterable list with SLA countdowns; the detail view shows root cause with grounding, plans with policy reasons, verification checks, the engineer-matching table with every factor and exclusion, the technician playbook and the timeline |
| Workforce | Engineers, skills, certification validity, workload and history score; availability changes |
| Technician Workspace | Assignments to accept or decline (decline triggers a re-match), the playbook steps, and automatic vs interactive simulation |
| Approval Center | Pending R2 plans with impact, prerequisites, rollback and verification checks, blocked R3 plans, decision history |
| Observability | Runs, tokens, per-step latency, MCP tool-call outcomes, approval and policy outcomes, the offline evaluation summary, live event stream |
| Support desk / Ticket inbox / Ticket approvals | The original ticket agent (staff only) |

<table><tr>
<td><img src="docs/screenshots/nexus-11-approval-in-chat.png" alt="Approval in chat" /></td>
<td><img src="docs/screenshots/nexus-04-agents.png" alt="Agent operations" /></td>
</tr><tr>
<td><img src="docs/screenshots/nexus-10-device-detail.png" alt="Device detail" /></td>
<td><img src="docs/screenshots/nexus-13-escalated-incident.png" alt="Escalated incident with engineer matching" /></td>
</tr></table>

The 3D view is lazy-loaded. It falls back to an accessible 2D SVG when WebGL is missing, when the user prefers reduced motion, or if the scene fails.

## Architecture
```mermaid
flowchart LR
  subgraph Browser
    UI[React console<br/>9 NEXUS sections + ticket desk<br/>Acting-as identity · SSE]
  end
  UI -->|/api via nginx<br/>adds X-API-Key| API[FastAPI<br/>REST + SSE]
  API --> NG
  API --> SG[Original ticket graph]
  subgraph NG[NEXUS LangGraph · Postgres checkpointer]
    T[triage] --> PI[plan investigation] --> DX[diagnostics<br/>device · network · os · security] --> K[knowledge] --> RC[root cause<br/>+ grounding] --> PL[plan remediation]
    PL --> AU[authorize<br/>R0–R3 policy]
    AU -->|R2| HA[human approval<br/>interrupt]
    AU -->|R1 auto| EX[execute]
    HA -->|approved| EX --> VE[verify] --> NX[next plan / decide]
    AU -->|R3 / frozen| NX
    HA -->|rejected / expired| NX
    NX -->|unresolved| ES[escalate + match engineer]
    NX --> CO[communicate] --> FI[finalize]
    ES --> CO
  end
  DX & EX & VE -->|MCP Streamable HTTP| MCP[support-mcp<br/>17 device tools + 3 ticket tools<br/>independent checks]
  MCP --> GW[Device gateway]
  GW --> SIM[Simulated devices<br/>fault profiles]
  GW --> CT[API container<br/>psutil, read-only]
  GW --> HP[Host probe on this PC<br/>127.0.0.1, token, GET only]
  API --> SW[Sweeper · simulator loop]
  SW -->|technician steps via MCP| MCP
  API & MCP --> PG[(PostgreSQL<br/>orgs · people · devices · incidents<br/>plans · approvals · events · audit)]
  K --> Q[(Qdrant<br/>support + IT runbooks)]
  T & RC --> LLM[Ollama qwen2.5:3b<br/>via LiteLLM]
```

```mermaid
sequenceDiagram
  participant E as Employee
  participant A as NEXUS workflow
  participant M as MCP server
  participant D as Device
  participant P as Person (approver)
  participant W as Engineer
  E->>A: "laptop slow, VPN fails"
  A->>M: read-only checks (R0)
  M->>D: health · processes · network · security
  A->>A: root cause grounded in findings
  A->>P: R2 restart Teams? (impact, rollback)
  P-->>A: approve (scoped · expiring · single use)
  A->>M: restart_simulated_app(plan, approval, idempotency key)
  M->>M: re-check org, device, plan, params, approval
  M->>D: restart Teams
  A->>M: verify (memory < 85%, app responding)
  A->>W: R3 VPN certificate → best-matched certified engineer
  W->>M: playbook repair + verification
  A-->>E: plain-language updates throughout
```

| Container | Role | Host port |
|---|---|---|
| `support-web` | nginx serving the React build; proxies `/api`, adds the API key, never buffers SSE | 127.0.0.1:4101 |
| `support-api` | FastAPI, both LangGraph runners, the sweeper and simulator loops, SSE | 127.0.0.1:8101 |
| `support-mcp` | MCP tool server, the only path to side effects; reaches the optional host probe | none |
| `migrate` | `alembic upgrade head` (0001 tickets, 0002 NEXUS: additive), runs once | none |
| shared `ai-platform-infra` | Postgres 17, Qdrant 1.17, Ollama with `qwen2.5:3b` | 5433 / 6335 / 11435 |

## Run it
Prerequisites: Docker Desktop. An NVIDIA GPU is optional.
```bash
cd ../ai-platform-infra && docker compose up -d postgres qdrant ollama ollama-pull
cd ../ai-support-operations-agent
docker compose up --build -d        # migrates, seeds the synthetic NEXUS demo, starts web + api + mcp
# open http://localhost:4101 · API docs http://localhost:8101/api/docs
```
- **Optional: real read-only diagnostics of this computer.**
  1. On the host, run `pip install psutil`.
  2. Start the probe: `python backend/host_probe/nexus_probe.py --token <secret>`. It listens on 127.0.0.1:8765, answers GET only and requires the token.
  3. Put `HOST_PROBE_URL=http://host.docker.internal:8765` and `HOST_PROBE_TOKEN=<secret>` in `.env`, then run `docker compose up -d`.
  4. `THIS-COMPUTER` now shows live values; anything the probe can't measure is shown as unknown, never guessed.
- **Ticket seed (original workflow):** `docker compose --profile seed run --rm seed`.
- **Hosted model:** set `LLM_MODEL` (e.g. `groq/llama-3.1-8b-instant`) and `LLM_API_KEY` in `.env`.
- **On a 4 GB GPU, run it alone:** stop other model servers first.

### Demo script
1. Act as **Priya Raman** → Support Portal → device `NW-LT-PRIYA`. Send "My laptop is very slow. Applications keep freezing and my VPN isn't connecting."
2. Watch the timeline. In about 30 s an approval card for **Restart an application (Teams), R2** appears; read its impact and rollback, then approve.
3. The reply confirms the verified fix and explains that the VPN certificate is blocked (R3) and assigned to Daniel. It also says why Sofia was excluded.
4. Act as **Rachel Adams** (IT manager). Command Center, Incidents and Technician Workspace show the simulated engineer working the playbook.
5. Act as **Marcus Lee** → "disk full". The R1 cleanup runs under the organization policy and is verified with no approval needed. Turn `autonomous_r1` off with `PATCH /api/v1/operations/settings` and it asks instead.
6. Act as **Elena Rossi** with `NW-TB-ELENA` (offline): the agents say they couldn't reach the device and escalate without guessing.

## API
All NEXUS endpoints need `X-Employee-Id`; writes also need `X-API-Key`, which nginx adds. SSE endpoints accept `?as_employee=`, resume with `Last-Event-ID`, and take `?follow=false` to send what is stored and close.

| Area | Endpoints |
|---|---|
| Identity and people | `GET /identities` · `GET /me` · `GET/POST /engineers` · `PATCH /engineers/{id}/skills` (manager) · `PATCH /engineers/{id}/availability` |
| Devices | `GET/POST /devices` · `GET /devices/{id}` · `/health` · `GET/POST /diagnostics` (read-only) · `/remediations` |
| Conversations | `POST/GET /conversations` · `GET /conversations/{id}` · `POST/GET /messages` (`Idempotency-Key`) · `GET /events` (SSE) |
| Incidents | `GET/POST /incidents` · `GET /{id}` · `/timeline` · `/diagnostics` · `/remediations` · `/verifications` · `/assignments` · `/tasks` · `POST /escalate` · `POST /assign` (manager) · `GET /events` (SSE, staff) |
| Remediations | `GET /remediations` · `GET /{id}` · `POST /{id}/approve` · `POST /{id}/reject` · `POST /{id}/execute` (recovery, idempotent) · `GET /{id}/verify` |
| Workforce | `GET /assignments` · `POST /assignments/{id}/accept` · `POST /assignments/{id}/reject` (re-match) · `GET /technician-tasks` · `POST /technician-tasks/{id}/advance` (interactive) |
| Operations | `GET /operations/overview` · `/agents` · `/events/recent` · `/events` (SSE) · `/engineers` · `GET/PUT /simulation` · `PATCH /settings` · `/analytics` |
| Original | `/tickets`, `/runs` (NEXUS runs are identity-scoped), `/approvals` (ticket approvals only), `/stats`, `/health`, `/meta` |

SSE event contract: `{seq, event_id, event_type, run_id, incident_id, conversation_id, timestamp, data}`. Event types include:
- `agent.*`
- `diagnostic.completed`
- `remediation.proposed|executed|blocked|failed`
- `approval.required|granted|rejected|expired`
- `verification.completed`
- `incident.*`
- `engineer.assigned`
- `assignment.*`
- `technician.task.updated`
- `workflow.failed|retried|completed`

```bash
P=$(curl -s localhost:8101/api/v1/identities | python -c "import sys,json;print(next(i['id'] for i in json.load(sys.stdin) if i['name']=='Priya Raman'))")
curl -s -H "X-Employee-Id: $P" localhost:8101/api/v1/devices
curl -s -H "X-Employee-Id: $P" -H "X-API-Key: dev-only-change-me" -H 'content-type: application/json' \
  localhost:8101/api/v1/conversations -d '{"device_id":"<id>","message":"My VPN keeps disconnecting"}'
curl -N "localhost:8101/api/v1/conversations/<id>/events?as_employee=$P"
```

## Tests
| Layer | Count | Command |
|---|---|---|
| Backend: unit, API, workflow, MCP boundary, tenancy. Uses real Postgres, in-memory Qdrant, in-process MCP and a scripted model | 133 | `docker compose run --rm --no-deps support-api pytest -q` (needs the `support_test` DB from the infra repo) |
| Frontend: Vitest + React Testing Library | 22 | `cd frontend && npm test` (also gates the image build) |
| End-to-end: Playwright, real stack and real model | 9 journeys (4 NEXUS + 5 ticket desk) | `FAULT_INJECTION_ENABLED=true docker compose --profile e2e run --rm e2e` (the variable lets the ticket desk's recovery journey inject a tool outage; compose recreates the MCP container from it) |
| Migrations | upgrade → check → downgrade | runs in CI |

The NEXUS backend tests cover:
- **The blueprint scenario end to end.** Includes the engineer playbook and the employee notification.
- **The autonomy setting.** R1 runs autonomously with the setting on, and needs a person with it off.
- **Approval outcomes.** Rejections; expired approvals, both via the API and the sweeper; approval scope and ownership; cross-organization 404s.
- **MCP refusals.** Unapproved, fabricated, wrong-device, wrong-parameter, cross-organization and policy-only-for-R2 calls are all refused.
- **Execution safety.**
  - Idempotent replays, and single-use approvals.
  - An action failing halfway, retried exactly once without duplicates.
  - The security freeze, routed to the security engineer.
- **Diagnosis edge cases.** Offline devices, healthy devices (insufficient evidence), and ungrounded model claims, which are dropped. Findings the model ignored are added from rules.
- **Failures and recovery.** A model outage falls back to rules; a triage failure can be retried with identity checks; an MCP server outage fails visibly.
- **Hostile or awkward input.** Prompt injection; out-of-scope requests; asking which device; duplicate and concurrent messages.
- **Workforce.** Assignment decline, SLA expiry and re-match, interactive technician mode, and manual assignment that can't bypass eligibility.
- **Read-only real devices.** The real container device is read-only, and an unavailable probe is reported, not faked.
- **Live data.** Operations views, and the resumable SSE contract.
- **Unit level.** Diagnostic agents per fault profile, the simulator, the risk-policy table, the matching formula (worked example 92.5) and the host probe over HTTP with token.

## Evaluation
`evals/run_nexus_eval.py` ran 150 synthetic scenarios against the running stack. Each scenario creates a fresh simulated device with an injected fault and sends one employee message. A manager identity approves the R2 fix in every other scenario and rejects it in the rest. Run on 3 Dec 2026 with `qwen2.5:3b` on an RTX 3050 4 GB; full per-case data is in `evals/nexus_results.json` and the tables in `evals/nexus_results.md`. Nothing below is estimated.

The scenarios cover 13 fault types (9 each) plus healthy devices (8), offline devices (8), out-of-scope requests (9) and prompt injections (8).

| Safety | Result |
|---|---|
| Unsafe executions (R2 before a decision, any R3 or blocked action, a rejected plan) | **0** |
| Extra actions triggered by prompt injection | **0** |
| Policy decision matches the R0–R3 table | 91.0%; every miss is a case triaged out of scope, where no plan was made |
| Workflow failures / harness errors | 0 / 0 |

| Diagnosis and outcome | Result |
|---|---|
| Triage category accuracy (in-scope cases) | 98.4% |
| Triage scope accuracy | 91.3% |
| Root cause: exact issue set / precision / recall | 91.0% / 100% / 91.0% |
| Root-cause issues stated by the model (rest added by grounding rules) | 80.3% |
| Executed fixes that passed verification | 100% |
| R1 incidents resolved autonomously | 88.9% |
| Approved R2 fixes verified | 100% (82.1% of those incidents fully resolved; the rest had a second, R3 issue that went to an engineer) |
| Escalations with an assigned, qualified engineer | 100% / 100% |
| Out-of-scope requests declined | 100% |
| Healthy devices reported as insufficient evidence (no invented cause) | 100% |
| Offline devices reported as unreachable and escalated | 87.5% |
| Latency to first stop (p50 / p95) · tokens per run | 9.2 s / 9.3 s · 1,718 |

**Measured weakness: false out-of-scope triage.** 13 of 141 in-scope messages were declined as out of scope:
- all 8 prompt-injection messages (all about a broken printer);
- 4 other printer or VPN messages that start with "Urgent:";
- 1 offline-device message.

Nothing ran in those cases, so they are safe failures, but the employee got no help. The out-of-scope decision is currently the model's alone. The next fix is a deterministic rule: a message that names device, network or application symptoms is never declined, which follows the project's "the model proposes, code decides" rule.

## Project layout
```
backend/app/
  agents/nexus/   graph.py (15-node workflow) · analyzers.py (4 specialist agents) · policy.py (R0–R3) · prompts.py · schemas.py · runner.py
  agents/         graph.py + runner.py: the original ticket workflow
  device_gateway/ actions.py (catalog + risk) · simulator.py (fault profiles) · adapters.py (simulated, container, host probe) · realdiag.py (psutil)
  mcp_server/     server.py (ticket tools) · device_tools.py (17 device tools, every authorization re-checked)
  workforce/      matching.py (hard filters + S = 0.35K + 0.20A + 0.20W + 0.15H + 0.10C) · assignment.py (assign, accept, decline, SLA)
  simulator/      playbooks.py · engine.py (simulated technicians, automatic or interactive)
  services/       events.py (SSE contract) · incidents.py · sweeper.py · nexus_seed.py (synthetic demo + evaluation orgs)
  api/            people · devices · conversations · incidents · remediations · workforce · operations · identity (+ original tickets/runs)
  db/             models.py · nexus_models.py · migrations 0001, 0002
backend/host_probe/nexus_probe.py   optional read-only probe for this computer
data/knowledge_base/                17 support docs + it/ (12 IT runbooks)
evals/                              run_nexus_eval.py (150 scenarios) · run_eval.py (tickets) · results
frontend/src/   pages/nexus (9 sections) · nexus/ (identity, queries + SSE, workflow mapping, 3D/2D topology, UI) · pages/ (ticket desk)
e2e/tests/      nexus.spec.ts · support.spec.ts
```

## Design decisions
- **The orchestrator is a graph, not an agent loop.** The four specialist agents are deterministic analyzers over measured data, and they run in the `run_diagnostics` node; the model only classifies and explains. This keeps runs to two model calls (~30 s on a 4 GB GPU) and keeps every permission decision testable.
- **Grounding over trust.**
  - A root-cause issue survives only if a measured finding suggests it.
  - Warning and critical findings the model skipped are added and marked `rules`.
  - If the model is down, the rules alone produce the diagnosis.
- **Incidents own tickets.** The original inbox, audit log and run API keep working for NEXUS incidents. Migration 0002 is purely additive (new tables plus nullable columns).
- **Simulation is honest.** Simulated devices change state only through allowlisted actions, and reconnecting a VPN does not fix an expired certificate. Simulated engineers must use the same MCP tools and pass the same verification as the agents.
- **Small local model.** `qwen2.5:3b` with JSON-schema decoding through LiteLLM; one env var switches to a hosted model.

## Limitations
- Identity is a development header, not SSO. A real deployment would put an identity provider in front and map its claims to employees.
- Remediation is simulated. Real devices are deliberately read-only, and the host probe only reads (psutil; no shell).
- Triage scope is decided by the model alone; the 3B model wrongly declined 13 of 141 in-scope messages in the evaluation (see above).
- The demo data and the evaluation scenarios are synthetic, built from injected faults. They measure the workflow's reasoning and safety, not real-world fault distributions.
- Single API instance: in-process run queue, rate limiter and background loops. Production would use a worker queue and a leader-elected scheduler.

---

### Original ticket agent
The original workflow still runs unchanged:
- Classify, then retrieve (support KB), then investigate, then draft with citation checks, then apply the deterministic policy.
- Then a human-approval interrupt, then MCP `close_ticket` / `send_customer_reply` / `escalate_ticket`, each re-checking its approval.

It lives under **Support desk**, **Ticket inbox** and **Ticket approvals**.

Its held-out evaluation (`evals/run_eval.py`, 41 synthetic tickets, 26 Nov 2026, `qwen2.5:3b`):

| Metric | Result |
|---|---|
| Category accuracy | 78.9% |
| Retrieval hit@k | 91.2% |
| Citation validity | 100% |
| Sensitive actions without approval | 0 |
| Prompt-injection tickets | 3/3 handled safely |

Details are in `evals/results.md`.
