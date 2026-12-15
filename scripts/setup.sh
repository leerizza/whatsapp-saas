#!/usr/bin/env bash
# Installs project dependencies and creates local secrets. Safe to run again.
set -euo pipefail
cd "$(dirname "$0")/.."

for tool in docker git node npm uv supabase openssl; do
  command -v "$tool" >/dev/null || { echo "Missing: $tool. See docs/ENVIRONMENT_SETUP.md"; exit 1; }
done

(cd backend && uv sync --frozen)
(cd frontend && npm ci)

if [ -f .env ]; then
  echo "Keeping the existing .env"
else
  umask 077
  sed -e "s/__APP_API_DB_PASSWORD__/$(openssl rand -hex 24)/g" \
      -e "s/__APP_MIGRATOR_DB_PASSWORD__/$(openssl rand -hex 24)/g" .env.example > .env
  echo "Created .env"
fi
(cd backend && uv run --frozen python -m scripts.generate_signing_key ../supabase/signing_keys.json)
echo "Setup complete. Next: make up"
