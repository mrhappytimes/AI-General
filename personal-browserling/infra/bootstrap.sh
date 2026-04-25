#!/usr/bin/env bash
set -euo pipefail

# Idempotent bootstrap for the Hetzner host.
# - Installs Docker engine + compose plugin if missing.
# - Brings up the chromium + cloudflared stack from this directory.
#
# Usage: from the infra/ directory on the host:
#   cp .env.example .env && edit .env, then ./bootstrap.sh

cd "$(dirname "$0")"

if [[ ! -f .env ]]; then
  echo "ERROR: .env not found. Copy .env.example to .env and fill in values." >&2
  exit 1
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "==> Installing Docker"
  curl -fsSL https://get.docker.com | sh
fi

if ! docker compose version >/dev/null 2>&1; then
  echo "ERROR: docker compose plugin missing. Install docker-compose-plugin and retry." >&2
  exit 1
fi

echo "==> Pulling images"
docker compose pull

echo "==> Starting stack"
docker compose up -d

echo
echo "==> Status"
docker compose ps
echo
echo "Done. Tail logs with: docker compose logs -f"
