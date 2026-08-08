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
- **Scheduling**: APScheduler — hourly inbox check, 3h urgent search, 6h research, daily full cycle, weekly analytics, monthly strategy (all configurable)
- **Dashboard**: single-file UI at `/dashboard` (requires `ADMIN_TOKEN`)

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
  is stored in localStorage and sent as a Bearer header; on 401/403 the app
  returns to the login gate automatically. A “Use ADMIN_TOKEN instead” link keeps
  the legacy bearer token working for scripts/tests.
- **Dev**: `npm run dev` (Vite on :5173) proxies to the backend at :8000, so CORS
  is only needed for non-proxied setups (`CORS_ORIGINS` env, defaults include
  `http://localhost:5173`).
- **Prod**: `npm run build`, then start `python run.py` — FastAPI serves the built
  app at `/app` (plus the original single-file UI at `/dashboard`).

Views: Overview (what the agent found today), Pipeline, Leads (with full activity
timelines per lead), Opportunities (grants/tenders/RFPs + jobs), Organizations,
Conversations, Agent health (runs), Suppression list, and About (config + manual
run controls).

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
and safe.

## Configuration

Copy `.env.example` to `.env` and fill in what you have. All provider choices
are env-driven:

| Area | Env vars |
|---|---|
| Search | `SEARCH_PROVIDER=tavily\|brave\|offline`, `TAVILY_API_KEY`, `BRAVE_API_KEY` |
| AI | `AI_PROVIDER=openrouter\|deepseek\|openai\|gemini\|offline`, `OPENROUTER_API_KEY`, `DEEPSEEK_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_MODEL`, `OPENROUTER_CHEAP_MODEL` |
| Email | `EMAIL_MODE=log\|brevo\|smtp`, `BREVO_API_KEY`, `SMTP_HOST`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `OUTREACH_DRY_RUN` |
| Compliance | `MAX_CONTACTS_PER_DAY`, `MAX_PER_DOMAIN_PER_DAY`, `MAX_FOLLOWUPS`, `FOLLOWUP_1_DAYS/2/3` |
| Scheduling | `CHECK_INBOX_INTERVAL_MINUTES`, `URGENT_SEARCH_INTERVAL_HOURS`, `RESEARCH_INTERVAL_HOURS`, `DAILY_RUN_HOUR`, `WEEKLY_RUN_DAY/HOUR`, `MONTHLY_RUN_DAY` |
| Geography | `TIER1_COUNTRIES`, `TIER2_COUNTRIES` |
| Security | `ADMIN_TOKEN`, `INBOUND_WEBHOOK_TOKEN`, `DATABASE_URL` |

### Recommended production configuration

1. **Search**: `SEARCH_PROVIDER=tavily`, set `TAVILY_API_KEY` (or Brave).
2. **AI**: `AI_PROVIDER=openrouter` with `OPENROUTER_API_KEY` — matches the
   existing AfriTech Bridge LMS setup. Cheap model is used for classification,
   dedup, extraction, scoring; strong model for research, outreach, proposals.
   Model IDs must be **OpenRouter slugs** (e.g. `anthropic/claude-sonnet-4`,
   `anthropic/claude-haiku-4.5`) — Anthropic API IDs such as
   `anthropic/claude-sonnet-4-20250514` are rejected with HTTP 400. If a slug
   is rejected or deprecated, the AI client automatically falls back through a
   chain of verified models and retries transient errors (429/5xx) with
   backoff, so a model outage never stops an agent run.
3. **Email**: `EMAIL_MODE=brevo`, set `BREVO_API_KEY` + verified sender, and
   `OUTREACH_DRY_RUN=false` **only when ready**. Brevo webhooks → point
   `https://<host>/webhooks/email-events` and `/webhooks/inbound-email` at Brevo.
4. **Database**: set `DATABASE_URL` to PostgreSQL (`postgresql+psycopg2://...`).
   Requires `psycopg2-binary`.
5. **Deploy** like the other services (Render): `pip install -r requirements.txt`
   then `python run.py` (or `uvicorn api:app --host 0.0.0.0 --port 8000` — add
   `AGENT_SCHEDULER=1` env, which is the default).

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
| Autonomous research engine (§4) | `services/search.py`, `services/research.py` |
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
| Learning & optimization (§30/§44) | `services/analytics.py`, `StrategySignal` |
| Cost control (§40) | cheap/strong model routing in `services/ai_client.py` |
| Dedupe (§41) | org/domain dedupe + campaign/lead stage guards |
| Failure recovery (§38) | `_run_tracked` isolation per step, retries in AI client |
| Security (§35) | Bearer auth, audit logs, secrets via env only |

## Project layout

```
Afritech_Bridge_ai_agent/
├── run.py                 # entrypoint (API + scheduler)
├── config.py              # all settings from .env
├── database.py            # SQLAlchemy engine/session
├── models.py              # all ORM entities (§22 CRM)
├── knowledge_base.py      # approved-claims loader + DB sync
├── orchestrator.py        # Master Orchestrator (§43 daily workflow)
├── scheduler.py           # APScheduler cadence (§25)
├── api.py                 # FastAPI: dashboard + webhooks
├── dashboard/index.html   # admin command center (§45)
├── data/                  # knowledge base, scoring config, discovery queries, seed sources
├── services/              # research, discovery, qualification, outreach, conversation,
│                          #   followups, grants/tenders, jobs, analytics, compliance, email
├── scripts/seed_demo.py   # offline end-to-end demo
└── tests/                 # pytest suite (scoring, compliance, workflow, API)
```

## Notes for production

- Keep `OUTREACH_DRY_RUN=true` until the team has reviewed generated samples.
- The estimated pipeline value is an **estimate** (labelled "Estimated
  Opportunity Value"), never a confirmed budget.
- Logs: enable `LOG_LEVEL=DEBUG` to inspect per-step decisions.
- Never commit `.env`; all secrets come from environment variables.
