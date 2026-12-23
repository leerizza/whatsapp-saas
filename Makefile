# Works with the make that ships with macOS. Run `make` to list the commands.
-include .env
export

UV_RUN = cd backend && uv run --frozen
COMPOSE = docker compose
GITLEAKS_IMAGE = ghcr.io/gitleaks/gitleaks:v8.30.1

.DEFAULT_GOAL := help
.PHONY: help setup up down reset check format types test test-integration e2e scan send-test

help:  ## List commands
	@grep -hE '^[a-z0-9-]+:.*##' $(MAKEFILE_LIST) | sed -E 's/:.*## /|/' | awk -F'|' '{printf "  %-18s %s\n", $$1, $$2}'

setup:  ## Install dependencies and create local secrets
	./scripts/setup.sh

up:  ## Start Supabase, migrate, start API and web
	./scripts/up.sh

down:  ## Stop everything and keep the data
	$(COMPOSE) down
	supabase stop

reset:  ## Delete the LOCAL database and start again
	$(COMPOSE) down
	supabase stop --no-backup
	./scripts/up.sh

check:  ## Lint, types and contract; needs no database
	$(UV_RUN) ruff format --check .
	$(UV_RUN) ruff check .
	$(UV_RUN) mypy
	$(UV_RUN) openapi-spec-validator ../docs/API_CONTRACT.yaml
	cd frontend && npm run check

format:  ## Format all code
	$(UV_RUN) ruff check --fix .
	$(UV_RUN) ruff format .
	cd frontend && npm run format

types:  ## Regenerate frontend types from the contract
	cd frontend && npm run types

test:  ## Unit tests; needs no database
	$(UV_RUN) pytest
	cd frontend && npm test && npm run build

test-integration:  ## Database, RLS and login tests; needs `make up`
	$(UV_RUN) pytest tests/integration

e2e:  ## Browser tests; needs `make up`
	cd frontend && npx playwright install chromium && npm run e2e

send-test:  ## ONE real META_TEST send; owner approval typed each run (D12). WORKSPACE=<id> TO=<+E.164> [TEXT=... Kapso sandbox only, D25]
	@test -n "$(WORKSPACE)" -a -n "$(TO)" || { echo "Usage: make send-test WORKSPACE=<id> TO=<+E.164> [TEXT=...]"; exit 1; }
	$(UV_RUN) python -m app.workers.send_test --workspace "$(WORKSPACE)" --to "$(TO)" $(if $(TEXT),--text "$(TEXT)")

scan:  ## Secret scan and dependency audit
	docker run --rm -v "$(CURDIR):/repo:ro" $(GITLEAKS_IMAGE) git /repo --redact
	cd backend && uv export --quiet --frozen --output-file .audit.txt && uv run --frozen pip-audit --requirement .audit.txt --disable-pip --require-hashes; status=$$?; rm -f .audit.txt; exit $$status
	cd frontend && npm audit --audit-level=high
