# =============================================================================
# AfriTech Bridge Autonomous AI Agent — backend image (self-contained)
#
# Build context: the backend/ directory ONLY (Render: Root Directory = backend).
#   cd backend && docker build -t afritech-bridge-backend .
#
# The React dashboard is deployed separately on Vercel (frontend/vercel.json
# rewrites /api/* -> this service), so this image contains just the API +
# scheduler + worker + the single-file /dashboard fallback.
#
# Default command `python run.py` starts API + scheduler + in-process worker
# and honors Render's PORT env var (see run.py). For split processes, override
# the command and set AGENT_WORKER / AGENT_SCHEDULER accordingly.
# =============================================================================
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/backend

WORKDIR /app/backend

# System deps: psycopg2-binary ships its own libpq; only curl is needed for
# healthchecks inside the container.
RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Application code + required runtime config YAMLs (data/*.yaml). SQLite DBs,
# logs, venv, .env and the agent-search clone are excluded via .dockerignore.
COPY api.py config.py database.py knowledge_base.py migrations.py models.py \
     orchestrator.py run.py scheduler.py ./
COPY services/ ./services/
COPY data/discovery_queries.yaml data/knowledge_base.yaml \
     data/scoring_config.yaml data/seed_sources.yaml ./data/
COPY dashboard/ ./dashboard/
COPY scripts/seed_demo.py ./scripts/

# Non-root user for defense in depth; data/ is writable for SQLite dev mode.
RUN useradd --create-home --uid 1000 agent \
    && mkdir -p data logs \
    && chown -R agent:agent /app
USER agent

# Default: API + scheduler + worker in one process (Render-friendly).
# Set AGENT_WORKER=0 / AGENT_SCHEDULER=0 and override `command` for split
# processes (worker: python -m services.job_queue, scheduler: python -m scheduler).
CMD ["python", "run.py"]
