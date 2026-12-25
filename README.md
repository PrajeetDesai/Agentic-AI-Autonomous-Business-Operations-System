# Agentic AI Autonomous Business Operations System

**AI Business Ops** runs day-to-day business operations with eight cooperating AI agents:
- It triages email and reads documents.
- It creates, prioritises and assigns tasks.
- It runs workflows, writes reports and watches operational health.

Sensitive external actions, such as sending email or changing a calendar, always wait for a human decision in the Approval Center.

You don't need API keys or accounts to try it. By default it uses SQLite, a built-in **Mock AI** engine and mock integrations.

![AI Business Ops executive dashboard](docs/screenshots/02-dashboard.png)

**Contents:** [Features](#features) · [Screenshots](#screenshots) · [How it works: input to output](#how-it-works-input-to-output) · [Try it in 5 minutes](#try-it-in-5-minutes) · [Tech stack](#tech-stack) · [Installation](#installation) · [Running](#running) · [Using each module](#using-each-module) · [API documentation](#api-documentation) · [Testing](#testing) · [Security summary](#security-summary) · [License](#license)

## Features

- **8 AI agents:** Manager (a LangGraph coordinator), Email, Document, Task, Priority, Workflow, Reporting and Monitoring. Each agent validates its AI output with Pydantic, logs every run, and can be paused or enabled.
- **6 built-in workflows:** Email → Task, Document → Task, Automatic Task Assignment, Overdue Escalation, Daily Summary and Department Performance. A visual builder lets you add your own.
- **Human approval:** every external send or write goes through the Approval Center. Each decision is signed, so it can be verified later.
- **Reports:** daily, weekly and monthly reports, with PDF and CSV export.
- **Monitoring:** a health score, alerts and notifications.
- **Integrations:** Gmail, Outlook (Microsoft Graph), Google Drive and Google Calendar via OAuth 2.0. Each has a mock provider, and live connections are read-only by default.
- **Interface:** light and dark themes, a responsive layout for desktop and mobile, and three roles (Admin, Manager, Employee).

## Screenshots

All screenshots come from the running app with its demo data in Mock AI mode.

| | |
|---|---|
| ![Sign-in page](docs/screenshots/01-login.png) **Sign in.** The demo accounts are listed on the page. | ![Dashboard in dark theme](docs/screenshots/02-dashboard-dark.png) **Executive Dashboard, dark theme.** Health score, alerts, KPIs and trends. |
| ![AI Agent Control Center](docs/screenshots/03-agents.png) **AI Agent Control Center.** Status, success rate and run history of all 8 agents. | ![Task board](docs/screenshots/30-task-board.png) **Task Management.** Kanban board with 0–100 priority scores. |
| ![Workflow list](docs/screenshots/40-workflows.png) **Workflow Automation.** Event and scheduled workflows. | ![Workflow run history](docs/screenshots/41-workflow-runs.png) **Run history.** Every run, its status and progress. |
| ![Business reports](docs/screenshots/60-reports.png) **Business Reports.** Daily, weekly and monthly statistics with PDF and CSV export. | ![Monitoring](docs/screenshots/61-monitoring.png) **Monitoring.** Health score and active alerts. |
| ![Activity logs](docs/screenshots/70-activity-logs.png) **Activity Logs.** Audit trail of users, agents, workflows and the system. | ![Integrations](docs/screenshots/80-integrations.png) **Integrations.** Gmail, Outlook, Drive and Calendar, read-only by default. |
| ![Swagger API docs](docs/screenshots/95-api-docs.png) **API documentation.** Interactive Swagger UI at `/docs`. | <img src="docs/screenshots/90-mobile-dashboard.png" alt="Mobile dashboard" width="48%"> <img src="docs/screenshots/91-mobile-menu.png" alt="Mobile menu" width="48%"><br>**Mobile layout.** The dashboard and the slide-in menu. |

## How it works: input to output

### The big picture

Every input becomes an **event**. The workflow engine finds the workflows that listen for that event and runs their steps through the AI agents. Every step is recorded. Anything that would leave the system, such as an email or a calendar event, stops at an **approval gate** until a person decides.

```mermaid
flowchart LR
    subgraph IN["Inputs"]
        E["Email<br/>import, Gmail, Outlook"]
        D["Document<br/>upload, Google Drive"]
        S["Schedule<br/>hourly, daily, weekly"]
        U["People<br/>new task, Run now, goals"]
    end
    subgraph AG["AI agents"]
        MG["Manager Agent<br/>LangGraph coordinator"]
        EA["Email Agent"]
        DA["Document Agent"]
        TA["Task Agent"]
        PA["Priority Agent"]
        WA["Workflow Agent"]
        RA["Reporting Agent"]
        MA["Monitoring Agent"]
    end
    subgraph OUT["Outputs"]
        T["Prioritised, assigned tasks"]
        N["Notifications and alerts"]
        AP["Approval requests"]
        X["Approved external actions<br/>send email, create event"]
        R["Reports, PDF and CSV<br/>health score"]
    end
    E --> EA --> TA
    D --> DA --> TA
    U --> TA
    U --> MG
    MG -.-> EA & DA & TA & PA & RA & MA
    TA --> PA --> T
    S --> WA
    WA --> RA --> R
    WA --> MA --> N
    WA --> AP -->|"a person approves"| X
    T --> N
```

### Architecture

```mermaid
flowchart TB
    B["Browser<br/>HTML, CSS, vanilla JS, Chart.js"] -->|"REST + JWT"| API["FastAPI routers under /api"]
    API --> SV["Services<br/>business rules and validation"]
    SV --> WF["Workflow engine<br/>conditions, retries, approval gates"]
    SCH["Background scheduler"] --> WF
    WF --> AG["8 AI agents<br/>Pydantic-validated output"]
    SV --> AG
    AG --> AI["AI provider<br/>Mock AI by default, Claude, OpenAI-compatible, Ollama"]
    SV --> DB[("SQLite via SQLAlchemy")]
    SV --> INT["Integrations<br/>Gmail, Outlook, Drive, Calendar<br/>mock providers by default"]
    SV --> AUD["Audit log and HMAC-signed approvals"]
```

### The six built-in workflows

| Workflow | Starts when | Steps | Output |
|---|---|---|---|
| **Email to Task Creation** | An email arrives (import, or Gmail and Outlook sync) | Analyse the email → create tasks from action items → score priorities → alert leadership about urgent email | Analysed email, tasks, alerts |
| **Document to Task Creation** | A document is uploaded or imported from Drive | Analyse the document → turn requests into tasks → score priorities → notify leadership | Extracted data, tasks |
| **Automatic Task Assignment** | A task is created | Assign by department and workload → notify assignees | Assigned tasks |
| **Overdue Task Escalation** | Every hour | Detect overdue tasks → escalate them → email an escalation summary (**approval required**) | Escalated tasks, an approval request |
| **Daily Business Summary** | Every day | Generate the summary → notify leadership → email it (**approval required**) | Daily summary, an approval request |
| **Department Performance Reporting** | Every week | Generate the department report → share it with leadership | Saved report |

You can add your own workflows in the visual builder (**Workflow Automation → New workflow**).

### Example 1: an email becomes prioritised, assigned tasks

**Input.** On **Email Intelligence**, click **Import email** and paste a customer email. Gmail or Outlook sync starts the same flow.

```text
From:    Daniel Reed <daniel.reed@northwind-supplies.com>
Subject: URGENT: Warehouse inventory server down - orders blocked

Our warehouse inventory server has been down since this morning and no orders can be shipped.
Please restore the system as soon as possible and send us a root-cause report by tomorrow.
Also, please schedule a call with our operations manager this week to review the incident.
```

![Import an email](docs/screenshots/10-email-import.png)

**Step 1: the Email Agent analyses it.** The analysis panel shows the result as soon as the import finishes.

![Email analysis](docs/screenshots/11-email-analysis.png)

| Output | Result |
|---|---|
| Category and flags | Support, **Urgent**, Action Required, Neutral sentiment |
| Urgency | 100/100. It mentions "urgent", "as soon as possible" and "tomorrow", with a deadline within 48 hours |
| Department | Operations |
| Summary | One paragraph describing the outage and the two requests |
| Action items | 2, each with a priority and a due date |
| Deadlines | 2: "tomorrow" and "this week" |

**Step 2: the Task, Priority and assignment steps turn the action items into work.**

![Task created from the email](docs/screenshots/12-email-task-created.png)

| Task | Priority | Score | Assigned to |
|---|---|---|---|
| Restore the system as soon as possible and send us a root-cause report by tomorrow | Critical | 89 | Emma Wilson (Operations) |
| Also, please schedule a call with our operations manager this week to review the incident | Critical | 81 | Ethan Clark (Operations) |

Due dates are worked out from the day the email arrives, so scores depend on the date. This run was on a Friday: "this week" meant the same day, which pushed the second task to Critical.

The task drawer shows why a task got its score. For the first task:

| Factor | Points |
|---|---|
| Base priority (critical) | +55 |
| Due within 3 days | +18 |
| Urgency keywords ("urgent") | +8 |
| Originated from an urgent email | +8 |
| **Total** | **89** |

The task also links back to the email it came from.

**Step 3: every step is recorded.** The run shows each step, its result and how long it took. Creating the tasks fires a `task.created` event, which starts **Automatic Task Assignment**.

![Workflow run with all steps](docs/screenshots/13-email-workflow-run.png)

```mermaid
sequenceDiagram
    actor User
    participant UI as Email Intelligence
    participant API as FastAPI
    participant WF as Workflow engine
    participant EA as Email Agent
    participant TA as Task Agent
    participant PA as Priority Agent
    User->>UI: Import email
    UI->>API: POST /api/emails
    API->>WF: event email.received
    WF->>EA: 1. Analyse the email
    EA-->>WF: category, urgency, action items, deadlines, summary
    WF->>TA: 2. Create tasks from action items
    WF->>PA: 3. Score task priorities
    WF-->>User: 4. Alert leadership (urgent email)
    TA->>WF: event task.created
    WF->>TA: Automatic Task Assignment (department and workload)
    UI-->>User: analysis panel, new tasks on the board
```

### Example 2: a document becomes tasks

**Input.** On **Document Intelligence**, drop a file onto the upload area with **Analyse immediately** ticked. Accepted types are PDF, DOCX, XLSX, CSV and TXT. The file used here is [`docs/Vendor-contract-renewal.txt`](docs/Vendor-contract-renewal.txt):

```text
This agreement between Acme Ltd and Northwind Supplies (the parties) covers warehouse logistics services.
The current agreement expires on January 31, 2027. The renewal has an effective date of February 1, 2027
and includes a 6% price increase ($48,000 per year). ...

Next steps
- Finance must approve the revised budget by January 10, 2027.
- Legal team, please review the updated liability terms before January 15, 2027.
- Procurement needs to collect two competing quotes by January 20, 2027.
- Send the signed renewal to the vendor no later than January 28, 2027.
```

The file is checked for extension, size and signature before the Document Agent reads it.

![Document Intelligence page](docs/screenshots/20-documents.png)

**Output.** The document drawer opens straight away and updates by itself while the workflow runs. It goes from *Uploaded* to *Processed*, and then the created tasks appear.

| Output | Result |
|---|---|
| Document type | Contract, so it is routed to the **Legal** department |
| Summary | What the agreement covers and when it expires |
| Deadlines | 6: Jan 31 (expiry), Feb 1 (effective date), Jan 10, Jan 15, Jan 20 and Jan 28 |
| Requests | 4, which became **4 tasks** with due dates |
| Entities | Acme Ltd, $48,000 and six dates |

| Analysis | Tasks created |
|---|---|
| ![Document analysis](docs/screenshots/21-document-analysis.png) | ![Tasks created from the document](docs/screenshots/22-document-tasks.png) |

### Example 3: a sensitive action waits for a human

**Input.** Something wants to act outside the system. Examples are a reply to a customer (**Request send** on an email) or a workflow step such as "Email escalation summary (approval required)".

1. **Pending.** The request appears in the **Approval Center** with its risk level.
   ![Pending approvals](docs/screenshots/50-approvals-pending.png)
2. **Details.** The drawer shows exactly what will happen: the recipient, the subject and the full text.
   ![Approval details](docs/screenshots/51-approval-details.png)
3. **Decide.** **Approve** takes an optional note; **Reject** needs a reason. People cannot approve their own requests unless they are an admin.
   ![Approve with a note](docs/screenshots/52-approval-approve.png)
4. **Output.** The action runs; in Mock mode the send is simulated, and nothing leaves your machine. A paused workflow continues. The decision is HMAC-signed, and **Verify record** confirms it has not been changed.
   ![Approved, executed and verified](docs/screenshots/53-approval-verified.png)

### Example 4: scheduled workflows run on their own

While the app is running, the background scheduler starts due workflows: escalation every hour, the summary daily and the department report weekly. The terminal shows lines like these:

```text
INFO bizops: [workflow:Overdue Task Escalation] workflow.step_completed - 'Overdue Task Escalation' run #4: Detect overdue tasks completed
INFO bizops: [agent:Reporting Agent] agent.reporting.completed - Generated Daily Business Summary - Dec 24, 2026: 0 tasks completed (0.0% completion rate), 8 overdue
INFO bizops: [system:Overdue Task Escalation (Workflow Agent)] approval.requested - Approval requested: Send email: Escalation: 2 overdue task(s)
INFO bizops: [agent:Workflow Agent] agent.workflow.completed - Run #4 waiting for approval #3 (Email escalation summary (approval required))
```

"Waiting for approval" is expected. The run pauses at its approval gate. Once someone decides in the **Approval Center**, the run finishes.

### Example 5: the Manager Agent runs a full operations cycle

On **AI Agent Control**, choose a goal and click **Run Manager Agent**. The **Run operations cycle** button on the dashboard does the same. The Manager Agent is a LangGraph graph:
1. A **planner** looks at the current workload and picks only the agents the goal needs. For example, the Reporting Agent joins when **Include a report** is ticked.
2. The graph routes work from one agent to the next.
3. A final step compiles the operations summary.

```mermaid
flowchart LR
    P["Planner"] --> E["Email Agent"] --> T["Task Agent"] --> PR["Priority Agent"] --> M["Monitoring Agent"] --> F["Finalize"]
```

In the run shown below, the agents reported:
- Email Agent: processed 3 emails (1 urgent, 2 needing action).
- Task Agent: created and assigned 3 tasks.
- Priority Agent: scored 33 open tasks (11 high or critical, 6 overdue).
- Monitoring Agent: health score 80/100 with 1 alert.

![Manager Agent execution trace](docs/screenshots/04-manager-agent-trace.png)

### Example 6: reports and monitoring

- **Business Reports.** Live daily, weekly and monthly statistics by department, employee, agent and workflow. Export any period to PDF or CSV. **Generate report** saves a report written by the AI provider.
- **Monitoring.** The health score (0–100) comes from overdue work, stale emails and approvals, failed workflows and agent errors. Alerts appear on the dashboard and in notifications.

## Try it in 5 minutes

1. Install and start the app (see [Installation](#installation) and [Running](#running)). Open http://localhost:5173 and sign in as `admin@opspilot.local` with password `OpsPilot@123`.
2. **Email Intelligence → Import email.** Paste the email from [Example 1](#example-1-an-email-becomes-prioritised-assigned-tasks) and click **Import**.
3. **Task Management.** The new tasks are on the board with their scores and assignees.
4. **Document Intelligence.** Drop [`docs/Vendor-contract-renewal.txt`](docs/Vendor-contract-renewal.txt) onto the upload area.
5. **Approval Center.** Open a pending request, click **Approve**, then **History → Verify record**.
6. **Business Reports.** Export the weekly report as a PDF.

## Tech stack

| Layer | Technology |
|---|---|
| Frontend | HTML5, CSS3, vanilla JavaScript, Chart.js |
| Backend | Python 3.11+ (tested on 3.12), FastAPI, Uvicorn |
| Data | SQLite (default) with SQLAlchemy 2 |
| AI | LangGraph orchestration, Pydantic output validation. Providers: Mock AI (default), Anthropic Claude, OpenAI-compatible endpoints, Ollama |
| Security | JWT (HS256), bcrypt, HMAC-signed approvals, Fernet-encrypted OAuth tokens |
| Exports | fpdf2 (PDF), CSV |

## Project structure

```
backend/
  requirements.txt
  app/
    main.py         FastAPI app: /api routes, /docs, serves the frontend too
    api/            REST routers, one per module
    agents/         the 8 agents, LLM providers, Mock AI heuristics
    core/           config, JWT/bcrypt/signing, roles and permissions
    database/       SQLAlchemy models, session, demo seed
    integrations/   Gmail, Outlook, Drive, Calendar, mock providers, OAuth 2.0
    schemas/        Pydantic request, AI-output and response models
    services/       business logic and the background scheduler
    workflows/      workflow engine, steps, conditions, events, built-ins
frontend/
  index.html        sign-in and registration
  app.html          single-page app shell
  css/main.css      design system (light and dark)
  js/               API client, UI kit, charts, router, one file per page
  vendor/           Chart.js
tests/              pytest suite (213 tests)
docs/               README screenshots and the sample document used in the examples
run.py              starts the frontend (5173) and backend (8070)
.env.example        every setting, with defaults
data/               created on first run: SQLite database and secret key
```

## Installation

```bash
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
python -m pip install -r backend/requirements.txt
```

VS Code picks up `.venv` automatically through `.vscode/settings.json`. `pyrightconfig.json` tells Pylance where the backend code is and sets the type-checking level for the project.

## Environment setup

No configuration is needed for local use. To change settings, copy the example file and edit it:

```bash
cp .env.example .env        # Windows: copy .env.example .env
```

Key variables:

| Variable | Default | Purpose |
|---|---|---|
| `OPSPILOT_SECRET_KEY` | auto-generated in `data/.secret_key` | JWT and signing key. Set it explicitly in production |
| `OPSPILOT_DATABASE_URL` | SQLite at `data/opspilot.db` | Database |
| `OPSPILOT_CORS_ORIGINS` | localhost on ports 5173 and 8070 | Browser origins allowed to call the API |
| `OPSPILOT_FRONTEND_URL` | `http://localhost:5173` | Where OAuth callbacks send the user back |
| `OPSPILOT_SEED_DEMO_DATA` | `true` (always off in production) | Seeds the demo accounts and data |
| `OPSPILOT_DEMO_PASSWORD` | `OpsPilot@123` | Password for the demo accounts |
| `AI_PROVIDER` | `mock` | `mock`, `anthropic`, `openai` or `ollama` |
| `OAUTH_REDIRECT_BASE` | `http://localhost:8070` | Base URL for the OAuth redirect URI |

Admins can change the AI provider, automation switches and thresholds at runtime under **Settings**.

## Running

```bash
python run.py
```

| What | URL |
|---|---|
| Frontend | http://localhost:5173 |
| Backend API | http://localhost:8070/api |
| API documentation | http://localhost:8070/docs |

On first start, the app creates `data/opspilot.db` and seeds demo data. Stop it with Ctrl+C.

Options:
- `python run.py --backend-only` starts only the backend. You can still open the app at http://localhost:8070, because the backend also serves the frontend.
- `python run.py --reload` restarts the backend automatically when backend code changes.
- `--port` and `--frontend-port` change the two ports.

To serve the frontend separately, use any static server on port 5173, for example `python -m http.server 5173 --directory frontend`. It then calls the API on port 8070 automatically.

### Demo accounts (password `OpsPilot@123`)

| Role | Email | Can |
|---|---|---|
| Admin | `admin@opspilot.local` | Everything, including users, settings and integrations |
| Manager | `manager@opspilot.local` | Decide approvals, manage workflows and agents, export reports |
| Employee | `employee@opspilot.local` | Own and department work, uploads, read-only views |

## Using each module

| Page | How to use it |
|---|---|
| **Executive Dashboard** | Shows the health score, alerts, KPIs and charts. **Run operations cycle** makes the Manager agent run every agent once. Click a KPI to open the filtered list behind it |
| **AI Agent Control Center** | Shows each agent's status, success rate and run history. **Run now** starts one agent, and the switch pauses or enables it. **Run Manager Agent** sends a goal to the Manager agent and shows its trace |
| **Email Intelligence** | Select an email to see its category, urgency, deadlines, action items and a summary. **Re-analyse**, **Create tasks**, **Archive**, **Schedule meeting**, **Save draft** and **Request send** are available; sending creates an approval request. **Sync inbox** pulls mail from Gmail or Outlook, and **Process new** analyses unprocessed mail |
| **Document Intelligence** | Upload a PDF, DOCX, XLSX, CSV or TXT file (10 MB limit), or use **Import from Google Drive**. The Document agent extracts a summary, key data and deadlines. **Create selected tasks** turns them into tasks, and **Re-analyse** runs it again |
| **Task Management** | Board or table view with search and filters. Priority scores run from 0 to 100. Click a task to edit, assign, comment or see its history. **New task** warns about duplicates; **Find duplicates** and **Recalculate priorities** run the agents |
| **Workflow Automation** | **Run now** starts a workflow, and each workflow can be paused or resumed. **New workflow** opens the builder for triggers, conditions, steps, retries and approval gates. The **Runs** tab shows each step, with **Retry** and **Cancel run** |
| **Approval Center** | Approve or reject pending requests with a note. A paused workflow resumes after the decision. **History** lists past decisions, and **Verify record** checks a decision's signature |
| **Business Reports** | Live daily, weekly and monthly statistics by department, employee, agent and workflow. **Generate report** saves a report written by the AI provider. Export any period or saved report to PDF or CSV. The **Monitoring** tab has **Run monitoring check** |
| **Activity Logs** | The audit trail of user, agent, workflow and system actions, with filters, details and CSV export. Admin only |
| **Settings** | Profile and password. Admins also get users, departments, AI and automation settings, integrations (Connect, Allow write actions, Reconnect, Sync now, Disconnect), **Test connection** for the AI provider, and system status |

The bell icon opens notifications, `/` focuses the global search, and the moon icon switches the theme.

## API documentation

Interactive Swagger docs are at **http://localhost:8070/docs**, and the raw schema is at `/api/openapi.json`. All routes are under `/api`, and all except sign-in need `Authorization: Bearer <token>`.

| Area | Main endpoints |
|---|---|
| Auth | `POST /auth/login`, `POST /auth/register`, `GET /auth/me`, `POST /auth/change-password` |
| Dashboard and search | `GET /dashboard/summary`, `GET /search?q=` |
| Agents | `GET /agents`, `GET /agents/{key}/history`, `POST /agents/{key}/run`, `POST /agents/{key}/pause` and `/enable`, `POST /agents/manager/orchestrate`, `POST /agents/ai/test` |
| Emails | `GET /emails`, `POST /emails/sync`, `POST /emails/process`, `POST /emails/{id}/analyze`, `/create-tasks`, `/send-reply`, `/schedule-meeting`, `PUT /emails/{id}/reply-draft` |
| Documents | `POST /documents/upload`, `POST /documents/import-drive`, `GET /documents`, `POST /documents/{id}/process`, `/create-tasks`, `GET /documents/{id}/download` |
| Tasks | `GET/POST /tasks`, `GET /tasks/board`, `GET/PATCH/DELETE /tasks/{id}`, `POST /tasks/{id}/assign`, `/comments`, `GET /tasks/duplicates` |
| Workflows | `GET/POST /workflows`, `POST /workflows/{id}/run`, `GET /workflows/runs`, `POST /workflows/runs/{id}/pause`, `/resume`, `/cancel`, `/retry` |
| Approvals | `GET /approvals`, `POST /approvals/{id}/approve` and `/reject`, `GET /approvals/{id}/verify` |
| Reports and monitoring | `GET /reports/overview?period=`, `GET /reports/export?period=&format=pdf` (or `format=csv`), `POST /reports/generate`, `GET /reports/saved/{id}/export`, `GET /monitoring/status`, `POST /monitoring/run` |
| Logs and notifications | `GET /logs`, `GET /logs/export`, `GET /notifications`, `POST /notifications/read-all` |
| Settings, users, integrations | `GET/PUT /settings`, `GET/POST /users`, `GET /integrations`, `POST /integrations/{provider}/connect`, `/sync`, `/disconnect`, `PATCH /integrations/{provider}` (access mode) |

## Testing

```bash
python -m pytest
```

The suite uses a temporary database, Mock AI and synchronous workflows, so it never touches `data/`. It covers:
- Auth and roles.
- Every agent, email, document, task, workflow and approval flow.
- Reports and exports, the integration adapters and security hardening.
- A frontend contract check: every API call and in-app link in the JavaScript must match a real backend route.

For a quick manual check after `python run.py`:
1. Sign in as each demo account.
2. Open each page and run a workflow.
3. Approve a request.
4. Export a report as PDF.

## AI providers (optional)

Mock AI needs no credentials. To use Claude:

```bash
ant auth login   # or set ANTHROPIC_API_KEY
```

If Claude Code warns that its own `/login` is expiring or has ended, run `/login` before going on.

Then choose **Anthropic Claude** under **Settings → AI & automation**, or set `AI_PROVIDER=anthropic`.
- **Model:** defaults to `claude-opus-5-5`.
- **Other providers:** OpenAI-compatible endpoints use `OPENAI_API_KEY` and `OPENAI_BASE_URL`; Ollama uses `OLLAMA_BASE_URL`.
- **Fallback:** with `AI_FALLBACK_TO_MOCK=true`, any failed AI call falls back to Mock AI.

## Integrations (optional)

To connect a live Gmail, Outlook, Drive or Calendar account:
1. Set the provider's credentials in `.env`: `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`, or `MS_CLIENT_ID`, `MS_CLIENT_SECRET` and `MS_TENANT_ID`.
2. Register the redirect URI `http://localhost:8070/api/integrations/<provider>/callback`, where `<provider>` is `gmail`, `outlook`, `google_drive` or `google_calendar`.
3. Click **Connect** under **Settings → Integrations**.

Safety model:
- **Read-only first.** Live connections start read-only. Write scopes are requested only after an admin turns on **Allow write actions** for that integration and reconnects.
- **Approval for every write.** Every send or create still needs approval. Mock providers simulate approved sends and never contact an external service.
- **Protected tokens.** OAuth tokens are encrypted at rest, and the OAuth `state` parameter is signed and expires quickly.

## Security summary

- **Passwords and sign-in:** bcrypt password hashing, JWT expiry and signature checks, and throttling of repeated failed logins.
- **Roles:** enforced on every endpoint. Employees see only their own and their department's data.
- **Approvals:** a requester cannot approve their own request unless they are an admin. Each decision is HMAC-signed and can be verified.
- **Uploads:** checked for extension, size and file signature, with paths protected against traversal.
- **No duplicate jobs:** a scheduler pass never overlaps another. A workflow cannot be started manually while a run of it is in progress, and the same event never starts the same workflow twice.
- **Credentials:** none are hardcoded. Secrets come from the environment or `.env`, which is ignored by git.

## License

Released under the [MIT License](LICENSE).
