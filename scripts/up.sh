#!/usr/bin/env bash
# Starts Supabase, prepares the database, then starts the API and web containers.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] || { echo "Run make setup first."; exit 1; }

# The output is hidden because it lists local keys.
supabase start >/dev/null

status="$(supabase status -o env)"
key="$(printf '%s\n' "$status" | sed -n 's/^PUBLISHABLE_KEY="\{0,1\}\([^"]*\)"\{0,1\}$/\1/p')"
[ -n "$key" ] || { echo "Supabase did not report PUBLISHABLE_KEY."; exit 1; }
umask 077
sed "s|^VITE_SUPABASE_PUBLISHABLE_KEY=.*|VITE_SUPABASE_PUBLISHABLE_KEY=$key|" .env > .env.tmp
mv .env.tmp .env

set -a
# shellcheck disable=SC1091
. ./.env
set +a
(cd backend && uv run --frozen python -m scripts.bootstrap_roles && uv run --frozen alembic upgrade head)
docker compose up --build --detach --wait
echo "App: http://localhost:5173   API: http://localhost:8000/docs   Mailbox: http://127.0.0.1:54324"
