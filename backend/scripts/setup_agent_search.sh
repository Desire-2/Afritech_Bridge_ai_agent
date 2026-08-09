#!/usr/bin/env bash
# =============================================================================
# Setup the self-hosted AgentSearch stack (https://github.com/brcrusoe72/agent-search)
# =============================================================================
# This project uses AgentSearch as its PRIMARY web-search provider: it bundles
# SearXNG behind a small FastAPI service and is a FREE, zero-API-key
# alternative to Tavily/Exa/Serper. Run this script once on any Docker host,
# then point the agent at it with:
#
#   SEARCH_PROVIDER=agent_search
#   AGENT_SEARCH_URL=http://localhost:3939      # or the host's address
#   AGENT_SEARCH_TOKEN=                         # optional bearer token
#
# The agent auto-falls back to Tavily/Brave/offline if :3939 is unreachable,
# so this is safe to run alongside a hosted search provider.
#
# Requirements: git, docker, docker compose plugin.
#   Debian/Ubuntu: apt-get install -y docker.io docker-compose-plugin git
#   Then: sudo usermod -aG docker $USER   (re-login to apply)
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
AGENT_SEARCH_DIR="${AGENT_SEARCH_DIR:-$SCRIPT_DIR/agent-search}"
AGENT_SEARCH_REPO="${AGENT_SEARCH_REPO:-https://github.com/brcrusoe72/agent-search.git}"
AGENT_SEARCH_TOKEN="${AGENT_SEARCH_TOKEN:-}"

echo "==> AgentSearch setup: $AGENT_SEARCH_DIR"

if [ ! -d "$AGENT_SEARCH_DIR/.git" ]; then
  echo "==> Cloning $AGENT_SEARCH_REPO"
  git clone --depth 1 "$AGENT_SEARCH_REPO" "$AGENT_SEARCH_DIR"
fi

cd "$AGENT_SEARCH_DIR"

echo "==> Preparing SearXNG local config (generates instance secrets; do not commit)"
./scripts/prepare-searxng.sh

echo "==> Starting the stack (API on :3939, SearXNG internal)"
if [ -n "$AGENT_SEARCH_TOKEN" ]; then
  AGENT_SEARCH_TOKEN="$AGENT_SEARCH_TOKEN" docker compose up -d --build
else
  docker compose up -d --build
fi

echo "==> Waiting for the API to come up..."
for i in $(seq 1 60); do
  if curl -sf -m 2 "http://localhost:3939/health" >/dev/null 2>&1; then
    echo "==> AgentSearch is UP at http://localhost:3939 (took ~$((i * 5))s)"
    curl -s "http://localhost:3939/health" | head -c 300
    echo
    echo "==> Smoke test:"
    curl -s "http://localhost:3939/search?q=Rwanda%20digital%20skills&count=3" | head -c 400
    echo
    echo "==> Done. Configure SEARCH_PROVIDER=agent_search + AGENT_SEARCH_URL in the AI agent's .env"
    exit 0
  fi
  sleep 5
done

echo "==> ERROR: AgentSearch did not become healthy on :3939 within 5 minutes."
echo "    Check: docker compose ps   /   docker compose logs api"
exit 1
