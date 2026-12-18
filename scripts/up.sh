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
service="$(printf '%s\n' "$status" | sed -n 's/^SERVICE_ROLE_KEY="\{0,1\}\([^"]*\)"\{0,1\}$/\1/p')"
[ -n "$service" ] || { echo "Supabase did not report SERVICE_ROLE_KEY."; exit 1; }
umask 077
sed -e "s|^VITE_SUPABASE_PUBLISHABLE_KEY=.*|VITE_SUPABASE_PUBLISHABLE_KEY=$key|" \
    -e "s|^SUPABASE_SERVICE_ROLE_KEY=.*|SUPABASE_SERVICE_ROLE_KEY=$service|" .env > .env.tmp
mv .env.tmp .env

set -a
# shellcheck disable=SC1091
. ./.env
set +a
(cd backend && uv run --frozen python -m scripts.bootstrap_roles && uv run --frozen alembic upgrade head)

# The private bucket for uploaded contact files. Creating it again is not an error.
bucket="${IMPORT_BUCKET:-contact-imports}"
curl -s -o /dev/null -X POST "${SUPABASE_URL}/storage/v1/bucket" \
  -H "Authorization: Bearer ${SUPABASE_SERVICE_ROLE_KEY}" \
  -H "apikey: ${SUPABASE_SERVICE_ROLE_KEY}" \
  -H "Content-Type: application/json" \
  -d "{\"id\":\"${bucket}\",\"name\":\"${bucket}\",\"public\":false}"
docker compose up --build --detach --wait
echo "App: http://localhost:5173   API: http://localhost:8000/docs   Mailbox: http://127.0.0.1:54324"
