# Handover: after Sprint 1
16 December 2026. Repository `github.com/leerizza/whatsapp-saas`, branch `main`. Sprint 0 PRs #1–#3 and Sprint 1 PRs #4, #6, #7, #9, #10, #11, #12 (close-out, `b5c59a0`) and #14 (validation fix, `808f8a4`) are all merged.

**Status:** Sprint 0 COMPLETE. Sprint 1 COMPLETE, with UAT-021 BLOCKED as the roadmap allows. Sprint 2 is not approved; its plan and the three items in section 8 need the owner first. Details and evidence: `PROGRESS.md`.

## 1. What exists
- **Foundation (Sprint 0):** ES256 sign-in through Supabase, workspaces, members, invitations, settings, roles and forced RLS, audit, idempotency, health, CI.
- **Messaging core (Sprint 1):**
  - Migration 0002 with the messaging tables (D11).
  - MOCK and META_TEST adapters (MOCK is the default).
  - WhatsApp account endpoints.
  - The outbox worker, which runs as the Compose service `worker`.
  - The signed webhook endpoint with quarantine for unknown numbers.
  - Inbound messages, with contacts identified by phone number or BSUID (D14).
  - Opt-out words, which create a revocation and keyed-hash suppressions (D13, D16).
  - Status events that only move forward.
  - The Integrations page.
  - `make send-test` (D12).

## 2. Commands
| Purpose | Command |
|---|---|
| Install and create local secrets (also adds `SUPPRESSION_HASH_KEY` to an older `.env`) | `make setup` |
| Start Supabase, migrate, start API, worker and web | `make up` |
| Lint, types, contract and generated types | `make check` |
| Unit and component tests | `make test` |
| Database, RLS, worker and webhook tests | `make test-integration` |
| Browser tests | `make e2e` |
| Secret scan and dependency audit | `make scan` |
| One real test send: META_TEST only, allowlisted number, typed approval each run | `make send-test WORKSPACE=<id> TO=<+E.164>` |

## 3. Before any real Meta test (UAT-021)
These steps need the owner. Steps 1 and 2 were done locally and one approved send was accepted by Meta but not received (see `PROGRESS.md`). First resolve the blocks Meta reports: payment method, business profile, business verification. Then validate again until CONNECTED, and continue from step 3. Run the test suites only with `MESSAGING_MODE=MOCK`.
1. Get authorized Meta test resources, then set every `META_*` value in `.env` and set `MESSAGING_MODE=META_TEST`. Never commit these values. Set `META_GRAPH_API_VERSION` only after checking it against Meta's changelog.
2. Run `make up`. Then, on the Integrations page, connect the configured test account and validate it until it is CONNECTED.
3. Point the Meta webhook at a reachable HTTPS address of `/webhooks/whatsapp`. Locally this needs a tunnel, which is not set up.
4. Run `make send-test` and type the approval phrase. It asks Meta first and refuses while the account is blocked. The command reports acceptance, and delivery arrives later by webhook.
5. Record the provider message ID and the status events in `PROGRESS.md`. Then repeat the UAT-020 scan with the META_* secrets set.

## 4. Decisions to revisit
- **D13:** confirm the opt-out words with the owner before Sprint 2.
- **D16:** receiving `account_update` needs a migration that changes `ingest_webhook`.
- **Worker identity:** the worker uses `app_api` with a worker marker. A separate login remains an option.

## 5. Known limitations
- Restriction notices from Meta are not received; account validation is the only detection.
- Worker status changes are not in the audit log.
- No general request rate limiting.
- An issued access token stays valid until it expires (one hour) after sign-out; workspace access is still checked on every request.
- The frontend bundle is above Vite's 500 kB notice.
- The web Dockerfile is a development server. Production hosting is undecided, and production is disabled.
- FastAPI's test client warns that `httpx` support is deprecated. This affects tests only.

## 6. Architecture notes
- SQLAlchemy Core with explicit SQL, so queries and RLS policies can be reviewed side by side.
- Small accessible native UI components. shadcn/ui is not installed yet; add it when Sprint 2 needs dialogs and data tables.
- TypeScript stays on 5.9.3 until `openapi-typescript` supports a later major version.
- Accessibility is checked with axe in component and browser tests, because `eslint-plugin-jsx-a11y` does not support ESLint 10.

## 7. Resume
Clone the repository, then run `make setup`, `make up`, and the checks in section 2. To continue, start `claude` in the folder with: "Read CLAUDE.md, docs/HANDOVER.md and docs/PROGRESS.md, then propose the Sprint 2 plan for approval."

## 8. Before Sprint 2
The Sprint 2 plan (contacts, consent, groups, import, templates) needs the owner's approval, and three items need settling before any of it is implemented.
1. **D13:** confirm the inbound opt-out words. The PRD records them as provisional. Changing the list needs no schema change.
2. **Contract additions:** `DECISIONS.md` lists what Sprint 2 needs and the contract does not have yet — read one contact, edit and delete groups, list their members, consent history and per-purpose consent, contact filters, list imports, an import "processing" state, and a revision check on contact edits. OpenAPI is the REST contract, so this is a reviewed contract change before implementation.
3. **Import file policy:** `[storage]` is `enabled = false` in `supabase/config.toml`, so private file upload (FR-05, `import_jobs.object_key`) has no store yet. The 10 MiB cap and the retention window are still recorded as not owner-approved.

Also confirm that GitHub Actions is green on `main` after #14: the browser tests for that change never ran locally, because the stack was in META_TEST.
