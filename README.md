# AfriTech Bridge Autonomous AI Agent

An autonomous business-development and opportunity-intelligence system for
AfriTech Bridge. It continuously researches public opportunities, qualifies
leads, generates personalized outreach, follows up automatically, understands
replies, continues conversations, tracks outcomes, and improves its own
strategy — with **no routine human intervention** once configured.

Built as an agentic workflow (per the project brief): a **Master Orchestrator**
coordinates specialized workers — research, opportunity discovery, qualification,
decision-maker research, software/training/job/rural/grant-tender agents,
outreach, conversation, follow-up, proposal, and analytics — backed by a
database, configurable scheduling, and a compliance layer. It is **not** a
chatbot or mass-spam tool: every message is personalized, validated against the
approved knowledge base, rate-limited, and one reply away from a full stop.

## Architecture

```
                AFRITECH BRIDGE AI AGENT
                         │
                 MASTER ORCHESTRATOR  (orchestrator.py)
                         │
    ┌────────────────────┼─────────────────────┐
    ▼                    ▼                     ▼
 WEB RESEARCH      OPPORTUNITY            CRM / LEADS
  (services/)       (grants_tenders,       (models, api)
  discovery         jobs, discovery)       scoring, pipeline
  research                                  timeline
    │                    │                     │
    └────────────────────┼─────────────────────┘
                         ▼
                 OUTREACH INTELLIGENCE (outreach, personalization)
                         │
              ┌──────────┼──────────┐
              ▼          ▼          ▼
           Email     Brevo/SMTP   Approved APIs
              └──────────┼──────────┘
                         ▼
              CONVERSATION AGENT (conversation, followups)
                         ▼
             MEETING / PROPOSAL  (models)
                         ▼
                 ANALYTICS & LEARNING (analytics, strategy_signals)
                         │
                         └────────► improves future research/outreach
```

- **API**: FastAPI (`api.py`) — admin dashboard endpoints + inbound email webhook + email-event webhook (delivered/bounced/opened/clicked/unsubscribed)
- **Database**: SQLAlchemy 2.0 — SQLite (dev, zero-config) or PostgreSQL (`DATABASE_URL`)
- **Async jobs**: DB-backed job queue (`services/job_queue.py`) — run-trigger endpoints **enqueue a Job and return the job_id immediately** (spec §38); the HTTP request never waits for a research cycle. Includes worker heartbeats, a watchdog that reaps STALE jobs, and per-job retries.
- **Scheduling**: APScheduler — hourly inbox check, 3h urgent search, 6h research, daily full cycle, weekly analytics, monthly strategy (all configurable). In production it runs as a separate process (survives API restarts, no duplicate runs).
- **Dashboard**: single-file UI at `/dashboard` (requires `ADMIN_TOKEN`) **plus** the React app in `frontend/`

## Frontend (Vite + React) — the command center

The admin dashboard is a real React app in `frontend/` (Vite + React 19 + TypeScript),
a proper replacement for the single-file `dashboard/index.html` UI.

```bash
cd Afritech_Bridge_ai_agent/frontend
npm install
npm run dev      # dev server on :5173 — proxies /api, /health, /webhooks to :8000
npm run build    # production build -> frontend/dist (served by FastAPI at /app)
```

- **API connection**: the frontend reads `VITE_API_BASE_URL` from `frontend/.env`
  (copy `frontend/.env.example`). Leave it **empty** (default) for same-origin
  requests — in dev the Vite proxy forwards `/api`, `/health`, `/webhooks` to
  the backend (target defaults to `http://127.0.0.1:8000` and follows the same
  env var), and in production FastAPI serves the built app at `/app`. Set it to
  an absolute origin (e.g. `VITE_API_BASE_URL=https://agent.example.com`) to
  call the API cross-origin directly — the backend must allow that origin in
  `CORS_ORIGINS`. `VITE_*` vars are inlined at build time, so set them before
  `npm run build` on the deploy host.
- **Vercel deployment**: the frontend is a static app on Vercel; the FastAPI
  backend runs separately (on Render). Pick **one** of these two ways to
  connect them:
  1. **Vercel proxy (recommended — no CORS, no env vars)**: `frontend/vercel.json`
     rewrites `/api`, `/health`, `/webhooks` to the backend
     (`https://afritech-bridge-ai-agent.onrender.com`). Keep `VITE_API_BASE_URL`
     **empty** in Vercel's env settings so the bundle uses relative paths, and
     redeploy — Vercel proxies server-side, so the browser never hits CORS.
  2. **Direct cross-origin calls**: set
     `VITE_API_BASE_URL=https://<backend>.onrender.com` in Vercel Project
     Settings → Environment Variables (Production) and redeploy. The **backend**
     must then allow the Vercel origin (`https://<project>.vercel.app`) in
     `CORS_ORIGINS` — the `config.py` default includes it, but a Render env var
     named `CORS_ORIGINS` would override the default and must list the origin
     too; then redeploy the backend. Verify the effective allowlist via
     `GET /health` → `cors_origins`.
- **Auth**: the app signs in with **username + password** (`ADMIN_USERNAME` /
  `ADMIN_PASSWORD` env vars) via `POST /api/auth/login`, which returns a
  short-lived signed session token (`AUTH_SESSION_HOURS`, default 12h). The token
  is stored in localStorage and sent as a Bearer header. Authentication is
  handled without full-page reloads: a wrong password shows the server's
  "Invalid username or password" on the form (no reload, session untouched),
  and an expired session clears the token and shows a session-expired gate
  (again, no reload). The legacy `ADMIN_TOKEN` option is no longer exposed in
  the UI — sessions are the supported mechanism.
- **Dev**: `npm run dev` (Vite on :5173) proxies to the backend at :8000, so CORS
  is only needed for non-proxied setups (`CORS_ORIGINS` env, defaults include
  `http://localhost:5173`).
- **Prod**: `npm run build`, then start `python run.py` — FastAPI serves the built
  app at `/app` (plus the original single-file UI at `/dashboard`). Note: the
  **Render Docker image does not bundle the React app** — it serves the API +
  `/dashboard` only; the React dashboard deploys to Vercel (see below).

### Frontend architecture (command center)

- **Routing**: React Router with deep links (`/leads/123`, `/organizations/4`,
  `/runs/9`, …) — browser back/forward works, refresh keeps the route, and
  `vercel.json` rewrites non-API paths to `index.html` for SPA deep links.
- **Server state**: TanStack Query — caching, stale-while-revalidate, request
  deduplication, retries, abort-on-unmount (no requests after unmount), and
  server-side pagination (`X-Total-Count` + `page/page_size`).
- **Realtime**: no backend SSE channel exists yet, so the app polls lightweight
  endpoints (`/health` 30s, `/api/activity` 15s, `/api/opportunities` 120s) and
  publishes real events onto a client-side bus (`src/realtime`): run
  started/completed/failed, replies received, urgent deadlines. The notification
  bell and agent-activity indicator are driven by that real data — nothing is
  simulated.
- **Command palette**: `Ctrl+K` / `⌘K` searches organizations, leads, people,
  opportunities and jobs server-side and runs real commands (enqueue daily cycle,
  discovery, retries).
- **Global shell**: system-status panel (API/Database/AgentSearch/AI/Email/
  Worker/Scheduler from `/health` + activity), Kigali timezone clock, agent
  activity indicator, notification center, error boundary, lazy-loaded views.

Views: Overview (decision-oriented command center with a "needs attention" list),
Intelligence (signal cards from real lead signals), Leads (filterable/paginated
work queue + full intelligence detail pages), Opportunities/Grants, Jobs,
Organizations (+ 360° detail), Contacts (verification states), Outreach (message
status center), Conversations, Agent control center (queue/health/triggers),
Runs (+ run detail with produced entities), Reports (daily intelligence),
Analytics (conversion funnel), Market, Needs-attention, Suppression, Settings,
About. Every figure comes from the backend — no mock numbers.

Run `npm test` (Vitest + Testing Library: auth, API client, formatting) and
`npm run build` to verify.

## Quick start (zero API keys — safe offline demo)

```bash
cd Afritech_Bridge_ai_agent
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt

# 1. Seed demo data + run the entire §48 acceptance workflow once (logged, nothing sent)
python scripts/seed_demo.py

# 2. Start the API + scheduler
python run.py
# open http://localhost:8000/dashboard  (sign in with ADMIN_USERNAME / ADMIN_PASSWORD)

# 3. Run tests
pytest -q
```

With no API keys the system runs in **offline mode**: search uses curated seed
sources, AI uses deterministic heuristics, email is **logged only — nothing is
ever sent** (`EMAIL_MODE=log`, `OUTREACH_DRY_RUN=true`). This is intentional
and safe. To switch on **real web search for free**, deploy the self-hosted
AgentSearch stack (see “Search: self-hosted AgentSearch” below) — no API keys
required.

## Configuration

Copy `.env.example` to `.env` and fill in what you have. All provider choices
are env-driven:

| Area | Env vars |
|---|---|
| Search | `SEARCH_PROVIDER=agent_search\|tavily\|brave\|offline`, `SEARCH_RECENCY_MONTHS` (default `3`), `AGENT_SEARCH_URL` (default `http://localhost:3939`), `AGENT_SEARCH_TOKEN`, `TAVILY_API_KEY`, `BRAVE_API_KEY` |
| AI | `AI_PROVIDER=nvidia_nim\|openrouter\|deepseek\|openai\|gemini\|offline`, `NVIDIA_API_KEY`, `NVIDIA_BASE_URL`, `NVIDIA_MODEL`, `OPENROUTER_API_KEY`, `DEEPSEEK_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY` |
| Email | `EMAIL_MODE=log\|brevo\|smtp`, `BREVO_API_KEY`, `SMTP_HOST`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `OUTREACH_DRY_RUN` |
| Compliance | `MAX_CONTACTS_PER_DAY`, `MAX_PER_DOMAIN_PER_DAY`, `MAX_FOLLOWUPS`, `FOLLOWUP_1_DAYS/2/3` |
| Scheduling | `CHECK_INBOX_INTERVAL_MINUTES`, `URGENT_SEARCH_INTERVAL_HOURS`, `RESEARCH_INTERVAL_HOURS`, `DAILY_RUN_HOUR`, `WEEKLY_RUN_DAY/HOUR`, `MONTHLY_RUN_DAY` |
| Geography | `TIER1_COUNTRIES`, `TIER2_COUNTRIES` |
| Security | `ADMIN_TOKEN`, `INBOUND_WEBHOOK_TOKEN`, `DATABASE_URL`, `ALLOW_INSECURE_CREDENTIALS` (prod fails on placeholder creds) |
| Rate limits | `AI_MIN_INTERVAL_SECONDS`, `AI_FREE_MIN_INTERVAL_SECONDS`, `AI_MAX_INLINE_WAIT_SECONDS`, `AI_RATE_LIMIT_BASE_DELAY_SECONDS`, `AI_MAX_RETRY_ATTEMPTS`, `RETRY_DUE_INTERVAL_MINUTES` |
| Topology | `AGENT_WORKER` / `AGENT_SCHEDULER` (0 disables the in-process ones), `AGENT_JOB_STALE_SECONDS` (watchdog, default 600), `AGENT_JOB_POLL_SECONDS`, `AGENT_WORKER_NAME` |
| Intelligence | `LEAD_SCORE_*` thresholds (see `services/lead_scoring.py`); scoring weights editable in `data/scoring_config.yaml`; source-quality weights configurable via optional `data/source_quality.yaml` (falls back to built-in defaults) |

### Search: self-hosted AgentSearch (free, zero API keys)

The default search provider is **agent_search** — the open-source
[AgentSearch](https://github.com/brcrusoe72/agent-search) project (MIT
licensed), which bundles SearXNG behind a small FastAPI service and is a
drop-in alternative to Tavily/Exa/Serper with **no per-query fees and no API
keys**. Deploy it once on any Docker host:

```bash
./scripts/setup_agent_search.sh       # clones/uses scripts/agent-search and starts Docker
curl "http://localhost:3939/search?q=Rwanda+digital+skills&count=5"   # smoke test
```

The setup helper can target another checkout with `AGENT_SEARCH_DIR=/path/to/agent-search`.
It runs AgentSearch's `prepare-searxng.sh` before starting the API on `:3939`.

**Deploy the whole AgentSearch stack on Render instead** (no Docker host
needed): the AgentSearch repo ships a `render.yaml` blueprint that provisions
**two services — SearXNG + the API** — in one project, plus `Dockerfile.searxng`
(a SearXNG image with AgentSearch's JSON-enabled settings baked in).

```bash
cd backend/agent-search
docker build -f Dockerfile.searxng -t agent-search-searxng .   # verify both images build
docker build -t agent-search-api .
# then: Render → New Blueprint → select the repo → render.yaml
```

Set the API service's `SEARXNG_URL` to the SearXNG service
(`http://agent-search-searxng.onrender.com`), optionally set `AGENT_SEARCH_TOKEN`
to enable bearer auth. See `backend/agent-search/README.md` → “Deploy on Render”.

Then in this project's `.env`: `SEARCH_PROVIDER=agent_search`,
`AGENT_SEARCH_URL=http://localhost:3939` (add `AGENT_SEARCH_TOKEN` only if you
enabled the optional bearer auth). For a hosted instance use the onrender
URL instead, e.g. `AGENT_SEARCH_URL=https://agent-search-api.onrender.com`.
**No `TAVILY_API_KEY` needed.**

All live searches use a rolling freshness window. By default, the application
adds the current date and a three-calendar-month cutoff to outbound queries,
uses provider freshness filters where available, removes explicitly older
results, and ranks dated recent results before undated evergreen pages. Change
the window with `SEARCH_RECENCY_MONTHS`.

Resilience (spec §38): if the agent-search instance is unreachable or goes
down, the provider automatically falls back to Tavily → Brave → offline seed
sources for `_AGENT_SEARCH_BACKOFF_SECONDS` (120s) before retrying the local
instance, so one failed search backend never stops the agent. `GET /health`
reports `agent_search_reachable` so you can verify the wiring.

The provider also routes `fetch_page()` through agent-search's `/read` endpoint
(layered extraction: direct → readability → UA rotation → Wayback Machine),
which extracts far more usable text from research sources than a raw HTTP
fetch.

### Recommended production configuration

1. **Search**: `SEARCH_PROVIDER=agent_search` (default) with the local
   AgentSearch instance from the section above; or `SEARCH_PROVIDER=tavily`
   with `TAVILY_API_KEY` (or Brave) if you prefer a hosted provider.
2. **AI**: `AI_PROVIDER=nvidia_nim` with `NVIDIA_API_KEY` (the default). It
   uses NVIDIA's OpenAI-compatible endpoint at
   `https://integrate.api.nvidia.com/v1` with
   `meta/llama-3.3-70b-instruct`. The same model handles strong and cheap
   calls; leave `NVIDIA_API_KEY` blank to use deterministic offline heuristics.
   Set `AI_PROVIDER=openrouter` with `OPENROUTER_API_KEY` if you prefer the
   existing OpenRouter routing. Cheap model is used for classification, dedup,
   extraction, and scoring; strong model is used for research, outreach, and
   proposals.
   Model IDs must be **OpenRouter slugs** (e.g. `anthropic/claude-sonnet-4`,
   `anthropic/claude-haiku-4.5`) — Anthropic API IDs such as
   `anthropic/claude-sonnet-4-20250514` are rejected with HTTP 400. If a slug
   is rejected or deprecated, the AI client automatically falls back through a
   chain of verified models and retries transient errors (5xx) with backoff,
   so a model outage never stops an agent run. If the OpenRouter **credit
   balance** is too low for the requested output (HTTP 402 "can only afford N
   tokens"), the client automatically retries the same model with the
   affordable token budget, and if that still fails it falls back through
   cheaper/high-token models (`deepseek/deepseek-chat`, `llama-3.3-70b`,
   then FREE models with up to 262k output tokens) so runs keep working even
   with a nearly-empty balance. The effective models/budget are visible in
   `GET /health` (`ai_strong_model`, `ai_cheap_model`, `ai_max_tokens`).

   **Free-model rate limits (spec §40).** OpenRouter free models share an
   account-wide pool (~20 req/min; 50/day free, 1,000/day after a one-time
   $10 lifetime top-up). The client therefore:
   - throttles calls (`AI_MIN_INTERVAL_SECONDS` / `AI_FREE_MIN_INTERVAL_SECONDS`),
   - honors `Retry-After` on HTTP 429 (short waits inline up to
     `AI_MAX_INLINE_WAIT_SECONDS`),
   - marks a step `RETRY_SCHEDULED` when the cooldown is long, storing a
     `retry_at` timestamp — the scheduler re-runs it every
     `RETRY_DUE_INTERVAL_MINUTES` (see "Re-running failed agent steps"),
   - retries via the stable free chain `openrouter/free` → `gemma-4-26b:free`
     → `nemotron-3-super:free` → `ling-3.0-tiny:free`, and caps attempts at
     `AI_MAX_RETRY_ATTEMPTS` so a persistent limit never burns a step
     permanently.
### Re-running failed agent steps

If a step failed (e.g. a one-off AI provider error), you don't need to run the
whole daily cycle again. `POST /api/run/retry-failed` re-runs **only** the
agent steps whose last run has status `FAILED` (each failed step name is
executed through the same per-step runner the daily cycle uses, with a fresh
`AgentRun` recorded). The About tab in the frontend exposes this as the
**“Retry failed agent steps”** button, alongside the daily-cycle and discovery
triggers.

**Rate-limit retries are automatic.** When an AI call is rate-limited
(HTTP 429) with a cooldown longer than `AI_MAX_INLINE_WAIT_SECONDS`, the step
is recorded with status `RETRY_SCHEDULED` and a `retry_at` timestamp instead
of failing. The scheduler re-runs due steps every `RETRY_DUE_INTERVAL_MINUTES`
(15 min default), and `POST /api/run/retry-due` (About tab → **“Retry
rate-limited steps”**) does the same on demand. Steps that stay rate-limited
past `AI_MAX_RETRY_ATTEMPTS` retries are finally marked `FAILED` so the agent
never loops forever on an exhausted free-tier quota.

3. **Email**: `EMAIL_MODE=brevo`, set `BREVO_API_KEY` + verified sender, and
   `OUTREACH_DRY_RUN=false` **only when ready**. Brevo webhooks → point
   `https://<host>/webhooks/email-events` and `/webhooks/inbound-email` at Brevo.
4. **Database**: set `DATABASE_URL` to PostgreSQL (`postgresql+psycopg2://...`).
   Requires `psycopg2-binary`. SQLite stays available for dev/tests.
5. **Deploy as three processes** (spec §38/§39 — the API never waits on work,
   and the scheduler survives restarts):
   - **API**: `uvicorn api:app` with `AGENT_WORKER=0 AGENT_SCHEDULER=0`
   - **Worker**: `python -m services.job_queue` (executes queued jobs, isolated
     failures, watchdog for stale jobs)
   - **Scheduler**: `python -m scheduler` (periodic jobs enqueue, never execute
     inline; distributed-safe because workers claim jobs atomically)
   For a small single-host deployment `python run.py` starts all three
   in-process (that is the dev default); disable with `AGENT_WORKER=0` /
   `AGENT_SCHEDULER=0`.

### Deployment: backend on Render (Docker), frontend on Vercel

The backend is a **self-contained Docker image** built from the `backend/`
directory only (`backend/Dockerfile`, build context = `backend/`). The React
dashboard is a separate static app on Vercel (`frontend/vercel.json` rewrites
`/api`, `/health`, `/webhooks` to the backend).

**Render (backend)** — `render.yaml` blueprint at the repo root, or create a
Web Service manually:

| Render setting | Value |
|---|---|
| Runtime | Docker |
| Root Directory | `backend` |
| Dockerfile path | `Dockerfile` (auto-detected) |
| Health check path | `/health` |
| Start command | *leave empty* — `backend/Dockerfile` runs `python run.py`
  (API + scheduler + in-process worker; honors Render's `PORT`) |

Required env vars in Render: `ENVIRONMENT=production`, strong
`ADMIN_USERNAME` / `ADMIN_PASSWORD` / `ADMIN_TOKEN` / `INBOUND_WEBHOOK_TOKEN`
(production fails fast on placeholders unless `ALLOW_INSECURE_CREDENTIALS=true`),
`DATABASE_URL=postgresql+psycopg2://...` (Render Postgres), `SEARCH_PROVIDER`,
`AGENT_SEARCH_URL` (point at your self-hosted AgentSearch/SearXNG host, or use
`SEARCH_PROVIDER=offline` until then), `AI_PROVIDER` + matching key.

Build locally to verify:

```bash
cd backend
docker build -t afritech-bridge-backend .
docker run --rm -p 8000:8000 -e PORT=8000 \
  -e SEARCH_PROVIDER=offline -e AI_PROVIDER=offline -e EMAIL_MODE=log \
  -e ALLOW_INSECURE_CREDENTIALS=true afritech-bridge-backend
# open http://localhost:8000/dashboard
```

For split processes (optional, larger workloads): override the command to
`uvicorn api:app` / `python -m services.job_queue` / `python -m scheduler`
with `AGENT_WORKER=0` / `AGENT_SCHEDULER=0` as appropriate.

### AgentSearch native capabilities wired in

Beyond `/search`, the integration uses AgentSearch's full 17-endpoint surface
(see `backend/agent-search/README.md`):

| AgentSearch endpoint | Used for |
|---|---|
| `/search` | core multi-engine search (freshness-windowed) |
| `/search/deep` | high-value / obscure-entity research (spec §60) |
| `/search/strategy` | mapped research strategies — general/code/academic/news/reference/community (spec §61) |
| `/search/extract` | search + inline kill-chain content extraction in ONE call (spec §7) |
| `/search/jobs` | structured job search (spec §62) |
| `/news` | news intelligence (spec §63) |
| `/search/sources` | primary-source discovery (spec §55) |
| `/read` + `/read/batch` | layered page extraction / batch URL reading (spec §59) |
| `/adapt/report` | research fetch-failures are reported back so the evolver tunes extraction strategies (spec §30) |
| `/health` | `GET /health` → `agent_search_reachable` |

## Compliance & safety (built in)

- **Anti-hallucination**: before any send, the validator checks every claim
  against the approved knowledge base — no prices, stats, certifications,
  unapproved links, or unpersonalized messages. Failures go to the EXCEPTION
  queue, never sent.
- **Anti-spam**: global suppression list (email + domain), per-contact
  suppression, unsubscribe handling (auto), bounce handling, daily + per-domain
  rate limits, duplicate detection, max follow-ups with automatic stop.
- **Knowledge base**: `data/knowledge_base.yaml` is the single source of truth
  (versioned, approved). Only claims listed there may be used in outreach.
- **Legal**: public sources only; no auth bypass, no CAPTCHA bypass, no fake
  accounts; social platforms only via permitted APIs.

## What's implemented (mapped to the brief)

| Brief area | Where |
|---|---|
| Autonomous research engine (§4) | `services/search.py` (Tavily/Brave/offline **+ self-hosted AgentSearch**), `services/research.py` |
| Opportunity discovery (§5/§17) | `services/research.py` (discovery queries in `data/discovery_queries.yaml`) |
| Geographic strategy (§6) | `config.py` tier lists, scoring config |
| Lead qualification & categories (§7/§8) | `services/research.py` → `LeadQualificationAgent`, configurable weights |
| Deep research + decision-makers (§9/§10/§31) | `ResearchAgent` |
| Personalization (§11) | `services/personalization.py` |
| Channels + email + tracking (§12/§13) | `services/email.py` (+ webhooks) |
| Follow-ups (§14) | `services/followups.py` |
| Response understanding + conversation (§15/§16) | `services/conversation.py` |
| Grants/tenders/jobs/rural (§17-21) | `services/grants_tenders.py`, `services/jobs.py`, discovery areas |
| CRM + timeline (§22) | `models.py`, `TimelineEvent` |
| Dashboard (§23/§45) | `dashboard/index.html` + `api.py` |
| Multi-agent architecture (§24) | `orchestrator.py` + agent services |
| Scheduling (§25) | `scheduler.py` |
| Knowledge base + versioning (§27) | `data/knowledge_base.yaml` + `KnowledgeEntry` |
| Anti-hallucination / anti-spam (§28/§29) | `services/compliance.py` |
| Learning & optimization (§30/§44) | `services/analytics.py`, `services/strategy_learning.py`, `StrategyMemory` (machine-readable, actually re-weights queries) |
| Cost control (§40) | cheap/strong model routing in `services/ai_client.py` |
| Dedupe (§41) | `services/entity_resolution.py` (normalized name + domain + aliases + fuzzy), not exact-domain-only |
| Failure recovery (§38) | `_run_tracked` isolation per step, retries in AI client, async job queue + watchdog |
| Security (§35/§67) | Bearer auth (constant-time compare), DB-backed login throttle, webhook signature + replay protection, prod fail-fast on placeholder creds |
| Evidence-first research (§7) | `services/evidence.py` (FACT/INFERENCE/HYPOTHESIS claims, source quality, confidence) |
| Research plans & depth (§5/§6/§23) | `services/research_plan.py` (ResearchPlan, L1–L5 progressive depth, stopping criteria, 4 specialized engines) |
| Multilingual research (§14/§15) | `services/countries.py` (ISO countries, multi-signal detection, EN/FR/KN/SW research languages) |
| Contact verification (§13) | `services/contact_verification.py` (FORMAT_VALID→DOMAIN_VALID pipeline, role-fit selection) |
| Lead scoring 2.0 (§21) | `services/lead_scoring.py` — transparent weighted breakdown stored per lead (dashboard shows “why 87”) |
| Grant/tender intelligence (§19/§20) | deadline urgency (CRITICAL/URGENT/ACTIVE/PLANNING/EXPIRED), eligibility + fit scores |
| Run management (§42/§43) | `RunOutput` links every produced entity to its run; `GET /api/agent-runs/{id}` exposes outputs + metrics |

## Project layout

```
Afritech_Bridge_ai_agent/
├── render.yaml            # Render blueprint (backend; Root Directory = backend)
├── backend/               # build context for the backend image (Dockerfile + .dockerignore)
│   ├── Dockerfile         # self-contained single-stage: FastAPI + scheduler + worker
│   ├── .dockerignore      # excludes venv/.env/dbs/logs/agent-search clone
│   ├── run.py             # entrypoint (API + in-process worker + scheduler)
│   ├── config.py          # all settings from .env
│   ├── database.py        # SQLAlchemy engine/session
│   ├── models.py          # all ORM entities (§22 CRM) + RunOutput/Job/StrategyMemory
│   ├── migrations.py      # idempotent ALTERs for pre-existing databases (Postgres-safe)
│   ├── knowledge_base.py  # approved-claims loader + DB sync
│   ├── orchestrator.py    # Master Orchestrator (§43 daily workflow)
│   ├── scheduler.py       # APScheduler cadence (§25) — enqueues, never runs inline; `python -m scheduler` standalone
│   ├── api.py             # FastAPI: dashboard + webhooks + async run endpoints
│   ├── dashboard/index.html   # admin command center (§45)
│   ├── data/              # knowledge base, scoring config, discovery queries, seed sources
│   ├── agent-search/      # cloned AgentSearch repo (runs as its own compose service)
│   ├── scripts/seed_demo.py   # offline end-to-end demo
│   ├── tests/             # pytest suite (workflow, API, scoring, compliance, intelligence,
│   │                      #   job queue, search service, security, migrations, end-to-end)
│   └── services/
│       ├── search.py      # provider abstraction + AgentSearch deep/strategy/news/jobs/
│       │                  #   sources/read_batch/search_extract + ResearchSearchService + TTL cache
│       ├── research_plan.py   # ResearchPlan engine, L1–L5 depth, 4 specialized engines
│       ├── evidence.py        # claims (FACT/INFERENCE/HYPOTHESIS), source quality, confidence
│       ├── countries.py       # ISO countries, multi-signal detection, EN/FR/KN/SW research
│       ├── entity_resolution.py    # org dedup (name+domain+aliases+fuzzy)
│       ├── contact_verification.py # email states FORMAT_VALID→DOMAIN_VALID, role-fit selection
│       ├── lead_scoring.py        # transparent weighted score breakdown (§21)
│       ├── job_queue.py           # DB-backed async jobs + worker + watchdog (§38/§44)
│       ├── strategy_learning.py   # machine-readable StrategyMemory that re-weights research
│       ├── research.py            # OpportunityDiscoveryAgent, LeadQualificationAgent, ResearchAgent
│       ├── outreach.py, personalization.py, conversation.py, followups.py, email.py
│       └── grants_tenders.py, jobs.py, analytics.py, compliance.py, auth.py
└── frontend/              # React + Vite dashboard (deploys to Vercel; vercel.json
                           #   proxies /api to the Render backend)
```

## Async run flow (spec §38)

```
POST /api/run/daily
      │  enqueue("daily_cycle") → creates Job(RUNNING) in DB
      ▼
{status: queued, job_id: 42}        ← HTTP returns immediately (milliseconds)
      │
      ▼
Worker process (or in-process thread) claims the job atomically:
  RUNNING → executes each orchestrator step via _run_tracked (isolated failures)
         → records AgentRun + RunOutput links for every produced entity
         → SUCCESS | PARTIAL_SUCCESS | NO_OPPORTUNITIES | FAILED
      │
      ▼
GET /api/jobs/42            ← poll status (also via the Agent health tab)
GET /api/agent-runs/123     ← everything that run produced (leads, orgs, messages…)
```

Jobs are claimed atomically (workers can run concurrently without duplicates),
heartbeats update `last_heartbeat`, and a watchdog reaps any job left RUNNING
past `AGENT_JOB_STALE_SECONDS` (default 600) — no zombie runs (spec §44).

## Notes for production

- Keep `OUTREACH_DRY_RUN=true` until the team has reviewed generated samples.
- The estimated pipeline value is an **estimate** (labelled "Estimated
  Opportunity Value"), never a confirmed budget.
- Logs: enable `LOG_LEVEL=DEBUG` to inspect per-step decisions.
- Never commit `.env`; all secrets come from environment variables.
