# Development Progress
| Work | Status | Evidence |
|---|---|---|
| Documentation baseline v1.2 | Complete | Decisions D1–D10; OpenAPI validator PASS |
| Sprint 0 Foundation | **COMPLETE** | All required checks pass on macOS and CI; PRs #1–#3 merged on the owner's instruction. Log below |
| Sprint 1 Messaging core | **COMPLETE** | PRs #4, #6, #7, #9, #10, #11, #12 (close-out, `b5c59a0`) and #14 (validation fix, `808f8a4`) are merged into `main`. UAT-021 BLOCKED (Meta account blocked, webhook not connected), recorded as the roadmap allows. Log below |
| Sprint 2 Contacts/templates | **COMPLETE** | Contract (#16), schema (#17), contacts, groups and consent (#18), templates (#19), the pages (#20) and import (#24) are all green. UAT-003, 004, 005, 007 (in MOCK) and 035 pass. Mutation checks NOT_RUN. Log below |
| Sprint 3–5 | NOT_STARTED | none |
| Production / billing | NOT_AUTHORIZED | none |

## Sprint 0 log: 15 December 2026
Environment: Linux arm64 without Docker, database or usable browser; Python 3.14.4, Node 22.23.5. Branch `feat/sprint-0-foundation`. The same checks also passed in a fresh clone.

### Executed
| Check | Command | Result |
|---|---|---|
| Backend format, lint, types; contract; frontend format, lint, types, generated types | `make check` | PASS |
| Backend unit tests | `make test` | PASS, 38 tests |
| Frontend component tests | `make test` | PASS, 8 tests |
| Frontend production build | `make test` | PASS, with a bundle-size notice |
| Migration syntax | PostgreSQL parser (pglast 8.9) on `alembic upgrade head --sql` | PASS, 78 statements and 3 PL/pgSQL functions. Syntax only |
| Colour contrast | Calculated from the theme values | PASS, text at least 4.5:1 in both themes |
| Secret scan | gitleaks 8.30.1 on the Git history | PASS, no leaks |
| Dependency audit | `pip-audit`, `npm audit --audit-level=high` | PASS, none known |
| Shell scripts and workflow | shellcheck 0.11.0, actionlint 1.7.12 | PASS. Static only |

### Not executed
| Check | Status | Reason |
|---|---|---|
| Supabase start, role script, migration up/down/up | NOT_RUN | Needs Docker |
| RLS and isolation, simultaneous requests (`make test-integration`) | NOT_RUN | Needs the database. The suite fails, not skips, without one |
| Docker image builds and Compose start | NOT_RUN | Needs Docker |
| Playwright (`make e2e`) | NOT_RUN | Needs the stack; the browser crashes on this device |
| `make setup`, `make up`, `make scan` as written | NOT_RUN | Need Docker |
| GitHub Actions | NOT_RUN | Nothing has been pushed |

### UAT
| ID | Status | Detail |
|---|---|---|
| UAT-001 | NOT_RUN | Token rules pass in unit tests; real login and live membership need macOS |
| UAT-002 | NOT_RUN | API rules pass with an in-memory repository, which does not prove isolation |
| UAT-020 (Sprint 0 part) | PARTIAL | Repository history scanned; running logs and the configured bundle not yet |
| UAT-029, 030 | NOT_RUN | API rules pass in unit tests; database behaviour needs macOS |
| UAT-031 | PARTIAL | Four roles tested on the workspace endpoints with an in-memory repository |
| UAT-032 | NOT_RUN | Needs Supabase and a browser |
| UAT-033 | PASS | `tests/unit/test_settings.py` |

### Unresolved risks
- First real run of the RLS policies and SQL functions.
- Supabase CLI handling of local ES256 keys (D5).

### Next approved task
Finish Sprint 0 on macOS: see `HANDOVER.md`. Sprint 1 is not approved.

## Sprint 0 log: 15 December 2026, macOS run
Environment: macOS 26.5.1 arm64, OrbStack 2.0.5 as the Docker runtime, Supabase CLI 3.6.0, Python 3.14.7, Node 24.12.0. Branch `feat/sprint-0-foundation`, local stack only. No messages sent; no provider reached.

### Executed
| Check | Command | Result |
|---|---|---|
| Install, local secrets, stack start (Supabase, roles, `alembic upgrade head`, images, Compose) | `make setup`, `make up` | PASS |
| Lint, types, contract | `make check` | PASS |
| Unit and component tests, build | `make test` | PASS, 38 backend and 8 frontend tests |
| Database, RLS, isolation, Supabase login, migration down/up | `make test-integration` | PASS, 31 tests after the fix below |
| Browser flows, layout, contrast, keyboard | `npx playwright test --repeat-each=3` | PASS, 9 of 9 (3 tests × 3) after the fix below |

### Defects found and fixed
- `test_migration_round_trip` failed, locally and in GitHub Actions: `alembic downgrade` could not drop `workspace_invitations` and `tenant_members`, because the policies `read_member_or_invited` (on `tenants`) and `read_self_or_colleague` (on `profiles`) read them. `0001_foundation.py` `downgrade()` now drops those two policies first. No `CASCADE`; `upgrade()` and the resulting schema are unchanged. This migration has been applied only to local and CI databases.
- The e2e test `register, sign out and reset the password` failed every time: it filled the Email field before the router had swapped the login page for the reset page, so the value landed in the old form. The test now waits for the "Lupa kata sandi" heading. Application code unchanged.

### UAT evidence from this run
UAT-001 (`test_supabase_auth.py`, e2e), UAT-002 (`test_isolation.py`), UAT-029 and 030 (`test_workspaces.py`), UAT-032 (e2e) pass on the local stack. The tables above keep their earlier status until GitHub Actions is green on this branch.

### After the fixes (commit `f7362fb`)
| Check | Command | Result |
|---|---|---|
| Secret scan and dependency audit | `make scan` | PASS: gitleaks 8.30.1 no leaks in 7 commits; pip-audit none known; npm audit 0 |
| UAT-020, Sprint 0 part | Script searching for the values of both database passwords, Supabase service-role, secret and JWT keys, and the private signing key | PASS: none in the production bundle, dev-server modules, API responses (health, OpenAPI, docs, errors) or API and web container logs |
| GitHub Actions, PR #1 | run 49561801289 | PASS: `checks` and `integration` (integration tests and e2e) |
| GitGuardian on PR #1 | | FAIL, false positive: `PASSWORD` in `frontend/e2e/foundation.spec.ts` is `Uji-` plus a random UUID for a synthetic user on the local stack. Owner to mark it as a test credential |

PR #1 merged into `main` by the owner as `f6b4c89`.

## Sprint 0 close-out: 15 December 2026
Same macOS environment. Branch `chore/sprint-0-closeout`.

| Check | Command | Result |
|---|---|---|
| UAT-031 against PostgreSQL | `make test-integration` (new `tests/integration/test_role_matrix.py`) | PASS, 3 tests: all 4 roles see their workspace; the 7 workspace endpoints allow exactly the contract's `x-roles` and return 403 otherwise, with the database unchanged after each denial; a non-member gets 404 on all of them |
| The new test detects a weakened check | Owner-only rule temporarily widened to Admin, then restored | Test FAILED as expected (`update_workspace`, Admin, 200) |
| Full integration suite | `make test-integration` | PASS, 34 tests |
| Unit, lint, types, contract | `make test`, `make check` | PASS |

### UAT status for Sprint 0
| ID | Status | Evidence |
|---|---|---|
| UAT-001 | PASS | `test_supabase_auth.py`, e2e |
| UAT-002 | PASS | `test_isolation.py`, `test_role_matrix.py` (non-member) |
| UAT-020 (Sprint 0 part) | PASS | `make scan`; secret-value search of bundle, logs and responses above |
| UAT-029, 030 | PASS | `test_workspaces.py` |
| UAT-031 | PASS | `test_role_matrix.py` against PostgreSQL; `test_api.py` for the API layer |
| UAT-032 | PASS | e2e `register, sign out and reset the password` |
| UAT-033 | PASS | `test_settings.py` |

### Unresolved risks
- ~~Defense in depth: writes did not check the number of rows changed.~~ Fixed in PR #3: zero rows now answer 404 and roll back, with no audit entry.
- Supabase CLI handling of local ES256 keys (D5): works on CLI 3.6.0; recheck on upgrade.
- GitGuardian flags the synthetic e2e password; it needs marking as a test credential on each PR until it is.

### Next approved task
Sprint 0 closed. Sprint 1 plan approved by the owner on 15 December 2026; log below.

## Sprint 1 log: 15 December 2026
Same macOS environment. Owner approved the plan and every proposal in it (D11–D15).

### Merged
| PR | Content | Evidence |
|---|---|---|
| #4 | Decisions D11–D15; TDD, ERD and PRD aligned | Documentation only |
| #7 (replaces #5) | Migration 0002: 12 messaging tables, forced RLS, `claim_outbox_jobs`, `ingest_webhook` | 8 schema tests; mutation check (worker marker removed) failed 4 tests |
| #6 | Adapter contract, MOCK and META_TEST adapters, META settings | UAT-008a: 700 MOCK sends, zero connection attempts. UAT-010a: unsendable accounts refused by both adapters |

### Results on `main` after all merges
| Check | Command | Result |
|---|---|---|
| Lint, types, contract | `make check` | PASS |
| Unit and component tests | `make test` | PASS, 69 backend and 8 frontend |
| Integration, including migration 0001→0002 round trip | `make test-integration` | PASS, 43 |
| Development database | `alembic upgrade head` | PASS, at 0002 |
| Browser tests | `make e2e` | First run on stale containers: 1 of 3 FAILED, output not kept. Then 3/3, 15/15 (`--repeat-each=5`) and 3/3 after `make up` rebuilt the stack. Cause unknown |

### UAT status for Sprint 1
| ID | Status | Detail |
|---|---|---|
| UAT-008a | PASS | `test_whatsapp_adapters.py` |
| UAT-010a | PASS (validation path) | Validation persists RESTRICTED; the worker then skips sends with `ACCOUNT_RESTRICTED` before the adapter (`test_outbox_worker.py`). Restriction notices by webhook (`account_update`) are deferred (D16) |
| UAT-011 | PASS | Same signed delivery posted three times: one event, one inbound message (`test_webhooks.py`) |
| UAT-012 | PASS | Wrong, missing or malformed signature and an unconfigured secret: 401 and no rows; wrong verify token: 403 |
| UAT-034 | PASS | Person without a phone number identified by BSUID, stored once; `stop` records REVOKED and a suppression; a later grant does not lift the suppression |
| UAT-021 | BLOCKED | One owner-approved real send on 15 December 2026 (UTC): ACCEPTED by Meta with a provider ID, 1 attempt, **not received**. Meta reports the WABA and business BLOCKED (payment method 141006, business verification 141010, business profile 131000), the likely cause; not confirmed, because no status webhook is connected. Needs those resolved, an HTTPS webhook address and a new approved send |
| UAT-020 (Sprint 1 part) | PASS | See close-out below |

### Unresolved risks
- One unexplained e2e failure on stale containers (above). Watch CI; rebuild containers after merges.
- Worker identity: `app_api` with the `app.actor = 'worker'` marker. A separate `app_worker` login remains an option.
- Graph API version, error codes and `biz_opaque_callback_data` are unverified until META_TEST is authorized.
- Meta restriction notices (`account_update`) are not received (D16); validation is the only detection.
- Worker status changes are not in the audit log (the audit policy requires a user).
- Opt-out words are provisional (D13); confirm with the owner before Sprint 2.

### Accounts and worker: merged as #9
Account endpoints and the outbox worker.

| Check | Command | Result |
|---|---|---|
| Lint, types, contract | `make check` | PASS |
| Unit and component tests | `make test` | PASS, 69 backend and 8 frontend |
| Integration | `make test-integration` | PASS, 63 (20 new: 7 account API, 13 worker) |
| Browser tests | `make e2e` | PASS, 3/3 with the `worker` container running |
| Worker container | `make up`, `docker compose logs worker` | Started in MOCK, polling, 0 errors |
| Mutation check | Open-attempt guard disabled in the worker | `test_crash_after_the_call_ends_unknown_without_a_second_send` FAILED; guard restored |

What the tests show:
- Accounts: contract x-roles for all five endpoints (403 with no database change), 404 for non-members, 422 without `X-Workspace-ID`, idempotent replay and key reuse conflict, `ACCOUNT_IN_USE` across workspaces without leaking the other account, disconnect then reconnect keeps the account, validation queues one job per key, META_TEST accepts only the configured test account. All responses validated against the contract.
- Worker (MOCK only, no network): validation sets CONNECTED or RESTRICTED and skips disconnected accounts; an attempt row is committed before each send; acceptance stored as ACCEPTED (never delivered); no standing grant or a revoke (also on a tie) gives SKIPPED; a crash after the call leaves the attempt open and the next run marks the message UNKNOWN without a second send; rejection is FAILED, timeout UNKNOWN; rate limit backs off and gives up after 5 attempts; an expired lease cannot finish the job (fencing by `attempts`); three parallel workers send 30 messages exactly once each; PROCESS_WEBHOOK jobs fail visibly until the webhook PR.

Known limits: worker status changes are not audited yet (the audit policy requires a user); suppressions are not checked at dispatch yet (they arrive with opt-out in the webhook PR); budget checks belong to campaigns (Sprint 2).

### Webhooks: merged as #10
Webhook endpoint, inbound processing, opt-out and suppressions, status events. Proposed decision D16 records the choices the documents left open.

| Check | Command | Result |
|---|---|---|
| Lint, types, contract, generated types | `make check` | PASS (frontend types regenerated for the new 400 response) |
| Unit and component tests | `make test` | PASS, 89 backend (20 new payload tests) and 8 frontend |
| Integration | `make test-integration` | PASS, 74 (12 new webhook tests; worker tests updated) |
| Browser tests | `make e2e` | PASS, 3/3 after `make up` |
| Worker container | `make up` | Started with `SUPPRESSION_HASH_KEY` set (length checked, value not printed), 0 errors |
| Mutation checks | One guard disabled at a time, then restored | No signature check: 2 tests FAILED. No opt-out: UAT-034 FAILED. No suppression check at dispatch: UAT-034 FAILED. No forward-only status guard: status test FAILED |

What the tests show:
- GET handshake returns the challenge as plain text only with the configured token; otherwise 403, also when no token is configured.
- POST checks the signature on the raw body before parsing; 413 above 1 MiB; 400 for a signed non-WhatsApp body; 503 when the database fails, so Meta redelivers; unknown phone number IDs are quarantined and answered 200.
- The worker matches senders by BSUID or phone, creates a contact without a phone number when needed, links a new BSUID after `user_changed_number` (D14), records opt-out words before storing the message (D13), and checks suppressions before every send.
- Status events only move a message forward; a late `sent` or `failed` after `delivered` changes nothing. Our message ID in `biz_opaque_callback_data` resolves UNKNOWN. A status for a message not yet recorded is retried.

Local `.env` gained `SUPPRESSION_HASH_KEY`; `make setup` now adds it to an older `.env`.

### Integrations page: merged as #11
Integrations page at `/integrations` (D15): account list with status in text, restriction notice, connect form without any credential field, validate with polling that slows down and stops after 60 seconds, disconnect after confirmation. Owners manage; admins and operators read; viewers see a role notice and no account request is made.

| Check | Command | Result |
|---|---|---|
| Lint, types, contract | `make check` | PASS |
| Unit and component tests | `make test` | PASS, 89 backend and 12 frontend (4 new) |
| Integration | `make test-integration` | PASS, 74 |
| Browser tests | `make e2e` | PASS, 4/4. New test connects, validates through the MOCK worker container, checks layout and contrast at 360/768/1440 in both themes, then disconnects. Repeated 5 times: 5/5 |
| Scans | `make scan` | PASS |
| Mutation check | Operators given owner actions | Role test FAILED; restored |

### Close-out: merged as #12 (`b5c59a0`)
`make send-test` (D12) and Sprint 1 close-out.

`make send-test WORKSPACE=<id> TO=<+E.164>` refuses unless MESSAGING_MODE is META_TEST with complete settings, the recipient is allowlisted, the workspace has the configured test account CONNECTED, the recipient never opted out, and the person running it types `KIRIM <number>` at a terminal (no flag skips this). It records the contact, the approval as consent evidence (`OWNER_TEST_APPROVAL`), the message and a job; the outbox worker sends with the usual checks and the attempt committed first. **Not run against Meta.**

| Check | Command | Result |
|---|---|---|
| Lint, types, contract | `make check` | PASS |
| Unit and component tests | `make test` | PASS, 89 backend and 12 frontend |
| Integration | `make test-integration` | PASS, 79 (5 new send-test tests, Meta replaced by an httpx MockTransport) |
| Browser tests | `make e2e` | PASS, 4/4 |
| Scans | `make scan` | PASS: gitleaks no leaks, pip-audit and npm audit nothing |
| Mutation checks | Allowlist, opt-out and typed-approval checks disabled one at a time | Each made its test FAIL; restored |
| UAT-020 rescan | Scratch script over the production bundle, dev-server modules (including the Integrations page), API responses (including the webhook and account endpoints) and container logs, after `make e2e` | PASS: 7 secret values checked (database passwords, `SUPPRESSION_HASH_KEY`, Supabase service key, secret key and JWT secret, signing key private part), all clean. META_* secrets are empty in MOCK, so they were not checked; repeat when META_TEST is configured |

Also fixed: `make help` printed "Makefile" instead of command names, because `.env` is included as a makefile.

### Validation fix: merged as #14 (`808f8a4`)
Defect found by the first real send: validation showed CONNECTED because the number was readable, while Meta blocked sending. Validation now follows Meta's `health_status` (D17): BLOCKED gives RESTRICTED, anything unclear gives ERROR. `make send-test` shows the reason codes before asking for approval.

| Check | Command | Result |
|---|---|---|
| Lint, types, contract | `make check` | PASS |
| Backend unit, integration | `pytest`, `pytest tests/integration`, run with MOCK and no META_* values | PASS, 96 and 80 (8 new) |
| Frontend | `npm test`, `npm run build` | PASS, 12 |
| Browser tests | `make e2e` | NOT_RUN locally, the stack was in META_TEST; CI runs them in MOCK |
| Mutation check | BLOCKED treated as CONNECTED | 2 tests FAILED; restored |
| Live read-only validation | META_TEST adapter, one GET | RESTRICTED, `WABA 141006; BUSINESS 141010 131000` |

### Merge status and open verification: 16 December 2026
Audit of `main` from a Windows workstation that reaches the repository over a WSL share. No stack, no database and no browser here, so no suite was re-run; the Sprint 1 results above stand as recorded on macOS.

| Item | State | Evidence |
|---|---|---|
| Close-out PR #12 | Merged | `b5c59a0`, merge of `feat/sprint-1-close-out` |
| Validation fix PR #14 | Merged | `808f8a4`, merge of `fix/validate-provider-health` |
| Working tree and branch | Clean, on `main` | `git status`, `git log` |
| Contract document | PASS, parses as OpenAPI 3.1.0 v1.2.0 with 59 paths, 73 operations, 60 schemas; matches `STATIC_VALIDATION.txt` | PyYAML parse (structure only, not `openapi-spec-validator`) |
| `make check`, `make test`, `make test-integration`, `make e2e`, `make scan` | NOT_RUN | Need the macOS Docker stack; this machine is not the development environment |
| GitHub Actions on `main` after #14 | PASS | Confirmed later the same day once `gh` was available: run 49613521962 on `main`, success. Runs 49742882144 (#15) and 49754637444 (#16) are also green |
| Browser tests for the #14 change | PASS in CI | They never ran locally, because the stack was in META_TEST; the green `integration` job on `main` runs them in MOCK |

### Account mode guard and live check before a test send: 17 December 2026 (macOS)
Defect: validating a META_TEST account while the server ran in MOCK stored the simulated answer, CONNECTED, although Meta reported the account BLOCKED. `make send-test` trusted that status. In MOCK the worker would also have recorded simulated sends, submissions and syncs for a real account.

Now the worker handles only accounts of its own mode (message SKIPPED, job FAILED, draft released, code `ACCOUNT_MODE`), the API answers 409 `ACCOUNT_MODE_MISMATCH` to validate, submit and sync, and `make send-test` asks Meta for its health right before asking for approval. A block is stored as RESTRICTED and shown with its reason. No schema or contract change.

| Check | Command | Result |
|---|---|---|
| Lint, types, contract | `make check` | PASS |
| Backend unit, integration, frontend | `pytest`, `pytest tests/integration` (MOCK, no META_* values), `npm test` | PASS, 118, 154 (3 new) and 24 |
| Mutation checks | 4 guards disabled one at a time | Each made a test FAIL; restored |
| Browser tests | `make e2e` | CI only |
| Live Meta health, read-only | one GET per check, 17 December 2026 | WABA now AVAILABLE, payment resolved; BUSINESS still BLOCKED by 141010 (verification) and 131000 (profile). No message sent; UAT-021 stays BLOCKED |

### Sprint 1 exit against the roadmap
| Deliverable | State |
|---|---|
| PostgreSQL outbox worker | Done (#9) |
| Provider interface, MOCK, META_TEST behind server gate | Done (#6) |
| Contact identities (BSUID) | Done (#10) |
| Webhook verify and dedup | Done (#10) |
| Account status | Done (#9, #11) |
| Single authorized test | One approved send accepted by Meta, not received; UAT-021 BLOCKED |

### Next approved task
None. Sprint 2 (contacts and templates) needs the owner's approval of its plan. Three items must be settled before any Sprint 2 implementation starts:
1. Confirm the opt-out words (D13), which the PRD and `HANDOVER.md` both leave provisional.
2. Approve the Sprint 2 contract additions listed in `DECISIONS.md` ("Contract additions needed before later sprints"). OpenAPI is the REST contract, so these are a reviewed contract change, not an implementation detail.
3. Approve the import file policy: private Supabase Storage is disabled in `supabase/config.toml`, and the 10 MiB cap and retention window are still recorded as not owner-approved.

### Changed files
Merge-status branch `docs/sprint-1-merge-status`: `docs/PROGRESS.md`, `docs/DECISIONS.md`, `docs/HANDOVER.md`. Documentation only; no application code, schema or contract change.

`backend/alembic/versions/0001_foundation.py`, `frontend/e2e/foundation.spec.ts`, `docs/PROGRESS.md`.

Accounts and worker branch: `backend/app/api/deps.py`, `backend/app/api/routes/accounts.py`, `backend/app/db/session.py`, `backend/app/main.py`, `backend/app/repositories/accounts.py`, `backend/app/schemas/accounts.py`, `backend/app/services/accounts.py`, `backend/app/workers/`, `backend/tests/integration/conftest.py`, `backend/tests/integration/test_accounts_api.py`, `backend/tests/integration/test_outbox_worker.py`, `backend/tests/integration/test_role_matrix.py`, `backend/tests/unit/test_api.py`, `compose.yaml`, `docs/PROGRESS.md`.

Webhook branch: `.env.example`, `backend/app/api/routes/webhooks.py`, `backend/app/core/config.py`, `backend/app/core/suppression.py`, `backend/app/integrations/whatsapp/webhooks.py`, `backend/app/main.py`, `backend/app/services/webhooks.py`, `backend/app/workers/inbound.py`, `backend/app/workers/outbox.py`, `backend/tests/integration/conftest.py`, `backend/tests/integration/test_outbox_worker.py`, `backend/tests/integration/test_webhooks.py`, `backend/tests/unit/test_api.py`, `backend/tests/unit/test_webhook_payloads.py`, `compose.yaml`, `docs/API_CONTRACT.yaml`, `docs/DECISIONS.md`, `docs/PROGRESS.md`, `frontend/src/types/api.ts`, `scripts/setup.sh`.

Close-out branch: `Makefile`, `backend/app/workers/send_test.py`, `backend/tests/integration/test_send_test.py`, `docs/DECISIONS.md`, `docs/HANDOVER.md`, `docs/PROGRESS.md`.

Provider health branch: `backend/app/integrations/whatsapp/meta_test.py`, `backend/app/workers/outbox.py`, `backend/app/workers/send_test.py`, `backend/tests/integration/test_send_test.py`, `backend/tests/unit/test_whatsapp_adapters.py`, `frontend/src/features/integrations/IntegrationsPage.tsx`, `docs/DECISIONS.md`, `docs/HANDOVER.md`, `docs/PROGRESS.md`.

Integrations page branch: `frontend/src/features/integrations/IntegrationsPage.tsx`, `frontend/src/features/integrations/queries.ts`, `frontend/src/app/App.tsx`, `frontend/src/app/App.test.tsx`, `frontend/src/layouts/AppLayout.tsx`, `frontend/src/lib/api.ts`, `frontend/e2e/foundation.spec.ts`, `docs/PROGRESS.md`.

## Sprint 2 log: 16 December 2026
Environment: Windows 11 workstation reaching the repository over a WSL share. No Docker stack, no database and no browser, so only checks that need none of those were run. Branch `feat/sprint-2-contract`, on top of `docs/sprint-1-merge-status`.

Owner approved the Sprint 2 plan on 16 December 2026, and approved shadcn/ui for the Sprint 2 pages (dialogs and data tables; it is installed in the frontend PR, not this one).

### Contract v1.3.0 (this PR)
Adds exactly the Sprint 2 additions that `DECISIONS.md` listed as missing, recorded as D18. Six new operations and three new schemas; no operation was removed or renamed, and no existing response was changed.

| Addition | Operation or schema |
|---|---|
| Read one contact | `GET /api/v1/contacts/{id}` (`get_contact`), OWNER/ADMIN/OPERATOR; returns an `ETag` |
| Revision check on contact edits | `PATCH /api/v1/contacts/{id}` now requires `If-Match`; stale revision answers 409 |
| Edit and delete a group | `PATCH` and `DELETE /api/v1/contact-groups/{id}` (`update_group`, `delete_group`), OWNER/ADMIN |
| Read group members | `GET /api/v1/contact-groups/{id}/members` (`list_group_members`), OWNER/ADMIN/OPERATOR |
| Consent history, per purpose | `GET /api/v1/contacts/{id}/consent` (`list_consent`), OWNER/ADMIN, `scope` filter, new `ConsentEvent` and `ConsentPage` |
| Contact filters | `list_contacts` gains `tag`, `group_id`, `consent`, `status` |
| List imports | `GET /api/v1/contacts/import` (`list_imports`), OWNER/ADMIN, new `ImportPage` |
| Import "processing" state | `ImportJob.state` gains `PROCESSING`, plus `created_at` and nullable `committed_at` for the list |

### Executed
| Check | Command | Result |
|---|---|---|
| OpenAPI 3.1 validation | `openapi-spec-validator 0.9.0`, the version CI pins, in a scratch virtual environment outside the repository | PASS |
| Structure | Script over the parsed document | 60 paths, 79 operations, 63 schemas; no duplicate `operationId`; every `$ref` resolves; every operation except the two public webhook routes carries `x-roles` |
| Generated frontend types | `openapi-typescript 7.13.0` | Regenerated `frontend/src/types/api.ts`. The same command on the previous contract reproduces the committed file byte for byte (271,903 bytes), so `npm run types:check` will match in CI |

### Not executed
| Check | Status | Reason |
|---|---|---|
| `make check`, `make test`, `make test-integration`, `make e2e`, `make scan` | NOT_RUN | Need the macOS Docker stack. `frontend/node_modules` is not installed on this machine either |
| Contract conformance of the new operations | NOT_RUN | No implementation yet; this PR is the contract only |

### Open before the next PRs
- **D13** (opt-out words) is still unconfirmed. It blocks the import and consent work, not migration 0003.
- **Import file policy** is still unapproved: `[storage]` is `enabled = false` in `supabase/config.toml`, and the 10 MiB cap and retention window are not owner-approved. SECURITY states 30 days for raw import files while `DECISIONS.md` records the retention targets as not approved; that conflict needs the owner's decision before the import PR.

### Changed files
Contract branch: `docs/API_CONTRACT.yaml`, `docs/STATIC_VALIDATION.txt`, `docs/DECISIONS.md`, `docs/PROGRESS.md`, `frontend/src/types/api.ts`.

Contacts branch (PR #18): `backend/app/api/deps.py`, `backend/app/api/routes/contacts.py`, `backend/app/api/routes/groups.py`, `backend/app/core/consent.py`, `backend/app/main.py`, `backend/app/repositories/contacts.py`, `backend/app/schemas/contacts.py`, `backend/app/services/accounts.py`, `backend/app/services/contacts.py`, `backend/app/services/idempotency.py`, `backend/tests/integration/conftest.py`, `backend/tests/integration/test_contacts_api.py`, `backend/tests/unit/test_api.py`, `docs/API_CONTRACT.yaml`, `docs/STATIC_VALIDATION.txt`, `docs/PROGRESS.md`, `frontend/src/types/api.ts`.

Import branch (PR #24): `backend/app/api/deps.py`, `backend/app/api/routes/imports.py`, `backend/app/core/config.py`, `backend/app/core/phone.py`, `backend/app/core/spreadsheet.py`, `backend/app/integrations/storage.py`, `backend/app/main.py`, `backend/app/repositories/imports.py`, `backend/app/schemas/imports.py`, `backend/app/services/imports.py`, `backend/app/workers/imports.py`, `backend/app/workers/outbox.py`, `backend/pyproject.toml`, `backend/uv.lock`, `backend/tests/integration/conftest.py`, `backend/tests/integration/test_imports_api.py`, `backend/tests/unit/test_import_reading.py`, `backend/tests/unit/test_api.py`, `compose.yaml`, `scripts/up.sh`, `supabase/config.toml`, `.env.example`, `docs/DECISIONS.md`, `docs/PROGRESS.md`.

Templates branch (PR #19): `backend/alembic/versions/0004_template_writes.py`, `backend/alembic/versions/0005_template_submissions.py`, `backend/app/workers/templates.py`, `docs/ERD.md`, `backend/app/api/deps.py`, `backend/app/api/routes/templates.py`, `backend/app/integrations/whatsapp/{base,mock,meta_test}.py`, `backend/app/main.py`, `backend/app/repositories/templates.py`, `backend/app/schemas/templates.py`, `backend/app/services/templates.py`, `backend/app/workers/outbox.py`, `backend/tests/integration/test_contacts_schema.py`, `backend/tests/integration/test_templates_api.py`, `backend/tests/unit/test_api.py`, `backend/tests/unit/test_migration_sql.py`, `backend/tests/unit/test_whatsapp_adapters.py`, `docs/DECISIONS.md`, `docs/PROGRESS.md`.

Schema branch: `backend/alembic/versions/0003_contacts_templates.py`, `backend/tests/integration/test_contacts_schema.py`, `backend/tests/unit/test_migration_sql.py`, `docs/ERD.md`, `docs/DECISIONS.md`, `docs/PROGRESS.md`.

### Migration 0003 (PR 2 of the plan)
Branch `feat/sprint-2-schema`, on top of the contract branch. Six tables, the member policies 0002 deferred, and the outbox changes recorded as D19. No function is added, so the privileged functions stay at five.

| Object | What it holds |
|---|---|
| `contact_groups`, `contact_group_members` | Groups, unique per name in a workspace; deleting a group cascades to membership rows only |
| `templates`, `template_versions` | One template per account, name and language; one row per submitted shape, so a campaign can hold an immutable reference |
| `import_jobs`, `import_job_errors` | The stored file, the mapping it was read with, the preview version binding both, and one row per rejected cell with a reason but never the cell value |
| `app.contacts` | Column grants widened for the import worker, a GIN index for the tag filter, and the member policies: read for owner, admin and operator, writes for owner and admin |
| `app.contact_consents`, `app.suppressions` | Operators may record an opt-out and nothing else, which is what the contract allows them |
| `app.outbox_jobs` | Four new kinds, `import_job_id` and `template_version_id`, named checks replacing the two unnamed ones, and endpoints that may enqueue and read only their own kinds |

### Executed for migration 0003
| Check | Command | Result |
|---|---|---|
| Both new files compile | `python -m py_compile` | PASS |
| The properties `tests/unit/test_migration_sql.py` asserts, plus reversibility | Script that imports the migration with a stubbed `alembic.op` and records its statements (66 on the way up, 28 down) | PASS: no percent sign, no password, no `BYPASSRLS`, no Supabase role, no reach into `auth`; every new table has forced RLS and an `app_api` policy and is dropped again; every index, policy and column privilege added to an older table is removed again; the outbox keeps one kind list and one reference check and the downgrade restores the unnamed shape 0002 created; parentheses balance in every statement; every contract status and state is accepted; no line over 100 characters |

### Not executed for migration 0003
| Check | Status | Reason |
|---|---|---|
| `alembic upgrade head`, `alembic downgrade`, round trip 0002 to 0003 | NOT_RUN | Needs PostgreSQL |
| `tests/integration/test_contacts_schema.py` (11 tests written in this PR) | NOT_RUN | Needs the database; the suite fails rather than skips without one |
| `ruff format --check`, `ruff check`, `mypy`, `make test`, `make e2e`, `make scan` | NOT_RUN | The toolchain is not installed on this machine and the package index became unreachable mid-session. Formatting was kept to the house style by hand and the 100-character limit checked by script, but ruff and mypy have not seen these files |
| Mutation checks | NOT_RUN | They need the integration suite |

### First CI run of the schema branch, PR #17: FAILED, then fixed
Run 49752973332. Both jobs failed, which is what the missing local toolchain predicted, and the integration job found a real defect.

| Job | Result | Cause |
|---|---|---|
| `checks` | FAIL | `ruff format --check`: two files needed reformatting, and `ruff check` flagged S608 on the constraint-probe string |
| `integration` | FAIL, 4 of 91 | `app.templates.name` used `CHECK (name ~ '^[a-z0-9_]{1,512}$')`. PostgreSQL caps a bounded repetition at 255 and rejects the expression when it compiles it, which happens on first use rather than when the constraint is created, so the migration applied and every insert of a template then failed with `invalid_regular_expression` (2201B) |

Fixed on the same branch: the length is now `char_length(name) BETWEEN 1 AND 512` with the pattern `^[a-z0-9_]+$`; the two files are formatted with ruff 0.17.7, the version the project pins, installed in a scratch environment once the package index became reachable again; the probe string carries a narrow `# noqa: S608` with its reason. `ruff format --check` and `ruff check` now pass on all three files here.

`tests/unit/test_migration_sql.py` gains `test_regular_expressions_stay_within_postgresql_limits`, so the next migration cannot reintroduce a bound above 255. The other 87 integration tests passed on the first run, which means migration 0003 applied, downgraded and upgraded cleanly against PostgreSQL and the new policies behaved; the four failures were all this one constraint.

### Second CI run of PR #17: `checks` PASS, round trip FAILED, then fixed
Run 49756045445. `checks` passed, so ruff, mypy, the contract and the unit tests, including the new bound test, are green. The integration job was down to one failure, `test_migration_round_trip`: the downgrade restored 0002's narrow `kind` check while rows of the four new kinds were still in `outbox_jobs`, and PostgreSQL refused the constraint.

The downgrade now deletes queued work of those four kinds first. The features that produce it are removed by the same migration together with the tables it points at, so nothing that outlives 0003 is lost. FORCE row level security applies to the table owner as well, so that one delete lifts FORCE and restores it immediately; no policy is touched.

### Third CI run of PR #17: PASS
Run 49756903482, every job green on commit `eed393e`.

| Check | Command | Result |
|---|---|---|
| Lint, types, contract, generated types | `make check` | PASS |
| Unit and component tests | `make test` | PASS, 97 backend (8 new, including the repetition-bound test) and 12 frontend |
| Database, RLS, round trip 0002 to 0003 and back | `make test-integration` | PASS, 91 (11 new schema tests) |
| Browser tests | `make e2e` | PASS, 4 of 4 |
| Secret scan and dependency audit | `make scan` | PASS |

Migration 0003 therefore applies, downgrades and upgrades again on a disposable PostgreSQL, and the new policies behave as the tests describe. Mutation checks are still NOT_RUN: they need someone to disable one guard at a time locally, which needs the macOS stack.

### Contacts, groups and consent: PR #18 (PR 3 of the plan)
Branch `feat/sprint-2-contacts`, opened by the owner on 16 December 2026 and green on 17 December 2026. The fourteen contact, group and consent operations of the contract, on top of migration 0003.

What the endpoints enforce:
- Reads for owner, admin and operator; writes for owner and admin; an operator records an opt-out and nothing else, which is what the contract grants them; viewers reach none of it. The service checks the role and the 0003 policies check it again.
- Consent is append-only. A grant names one purpose and carries evidence; a revocation covers every purpose and is stored as `ALL`. A future `occurred_at` is refused with 422 before the database trigger sees it, and a grant dated before an opt-out does not bring consent back.
- An opt-out writes keyed-hash suppressions for every identifier the provider may reach the person by. Without the server key the request answers 503 and records nothing, rather than a revocation that dispatch cannot see.
- An edit must carry the `ETag` it read: a stale revision answers 409 and changes nothing, a wildcard answers 422.
- Creating a contact is not consent; no consent row is written.

`app/core/consent.py` now holds the ordering that decides consent, used by the API and the outbox worker, and `app/services/idempotency.py` holds the replay rules, which the account service shares instead of keeping a copy.

| Contract version | Change |
|---|---|
| 1.3.1 | `ConsentEvent.scope` gains `ALL`, which every revocation uses. Without it the history could not be returned at all. Found while writing the models, before any test ran |
| 1.3.2 | `Group.description` becomes nullable, matching the nullable column and the optional input. The schema dates from v1.2.0 and nothing implemented it until now. Found by the contract check in CI |

### Defects CI found in PR #18, and what they say about the local gates
Three CI runs. `ruff`, `mypy` strict and the unit tests passed locally before each one, so none of these was visible without a database.

| Run | Result | Cause |
|---|---|---|
| 49770537705 | 24 of 115 failed | psycopg has no adapter for a Python dict, so every contact write answered 500 once `custom_attributes` travelled with it. JSONB now travels as JSON text and is cast, as the webhook worker already did. Four more were the contract check refusing a group with no description |
| 49966430609 | 3 of 115 failed | An opt-out answered 500: `new row violates row-level security policy for table "suppressions"`. The policy was right; `ON CONFLICT` needs a read policy on its target, and members have none by design. The duplicate is now caught in a savepoint instead, so a repeat keeps the first suppression and still answers 201 |
| 49970417723 | PASS | A wrong expectation in the new test itself: the repeated opt-out makes the history four events, not three |

### Results on PR #18, run 49970417723
| Check | Command | Result |
|---|---|---|
| Lint, types, contract, generated types | `make check` | PASS |
| Unit and component tests | `make test` | PASS, 97 backend and 12 frontend |
| Database, RLS, API against PostgreSQL | `make test-integration` | PASS, 115 (24 new contact, group and consent tests) |
| Browser tests | `make e2e` | PASS, 4 of 4 |
| Secret scan and dependency audit | `make scan` | PASS |

### UAT status after PR #18
| ID | Status | Evidence |
|---|---|---|
| UAT-004 | PASS (contact half) | `test_duplicates_and_a_repeated_key`: a repeated key with the same payload returns the same contact, a different payload gives 409, and a second contact with the same number gives `CONTACT_EXISTS`. The import half waits for PR 4 |
| UAT-035 | PASS | `test_consent_grant_opt_out_and_history`: a future grant is refused and nothing is stored; a grant dated before the opt-out leaves the contact REVOKED |
| UAT-002, UAT-031 | PASS (Sprint 2 part) | `test_role_matrix_for_contact_endpoints` over all fourteen operations and four roles, with no database change on a denial, and `test_another_workspace_cannot_reach_these_contacts` |
| UAT-003, UAT-005 | NOT_STARTED | They belong to the import PR |
| UAT-006, UAT-007 | PARTIAL | Consent state and template status are readable and enforced at the API; refusal at dispatch is Sprint 3 |

Mutation checks for this PR are NOT_RUN: they need someone to disable one guard at a time on a local stack.

### Templates: PR #19 (PR 5 of the plan)
Branch `feat/sprint-2-templates`, green on 17 December 2026. The seven template operations of the contract on migration 0003, with no contract change: v1.3.2 already described them.

What the endpoints enforce, recorded as D20:
- A provider status is mapped explicitly and fails closed. APPROVED, PENDING, REJECTED, PAUSED and DISABLED keep their meaning, IN_APPEAL counts as PENDING, and anything else becomes DISABLED, never APPROVED, with the raw value kept beside it.
- The account, name and language identify a template at the provider and cannot be edited; the category can.
- A version the provider has seen is never rewritten. Changing the wording of a submitted version creates the next version as a draft; a draft is rewritten in place. A campaign can therefore hold an immutable reference.
- Submit and sync are queued for the outbox worker, so no provider call happens inside a request, and only the worker's answer moves a version out of DRAFT. A submit job is deduplicated by version, so one version is never submitted twice even under a different idempotency key.
- Submitting needs a CONNECTED account and a draft; the worker checks both again before it calls anything.
- Archiving hides a template and deletes nothing.
- A sync matches by name and language, and its version by the provider's own ID, so repeating it updates rather than piles up versions. It never deletes: a template the provider stops listing keeps its last known state.

The adapter contract gained `submit_template` and `list_templates`. MOCK implements both offline and deterministically. **META_TEST is unverified against the live API**: it is written against the documented Graph endpoints, but the test WABA is blocked, so only MOCK proves these paths while UAT-021 is BLOCKED.

### Defects CI found in PR #19
One run, three failures, all of them mistakes in migration 0003 and none visible without a database: `ruff`, `mypy` and the 106 unit tests passed before it.

| Defect | Effect |
|---|---|
| The UPDATE grant on `template_versions` left out `components` | Every edit of a draft answered 500, permission denied |
| The INSERT grant left out `status`, `provider_status_raw` and `synced_at` | The sync job failed and recorded nothing |
| The stored check demanded a provider ID for every status except DRAFT and ARCHIVED | A refusal is REJECTED with no ID, so it violated the constraint and the job was rescheduled instead of recording the verdict |

Migration **0004** fixes all three: it widens the two grants and replaces that check so a refusal needs no ID, while PENDING, APPROVED, PAUSED and DISABLED still require one. 0003 is applied and was not edited (D19); the unnamed check is located by its stored definition, not by a generated name. The downgrade turns a refusal without an ID back into a draft, because 0003's shape cannot hold one, and keeps the reason in `provider_status_raw`.

### Results on PR #19, run 50034923521
| Check | Command | Result |
|---|---|---|
| Lint, types, contract, generated types | `make check` | PASS |
| Unit and component tests | `make test` | PASS, 106 backend (9 new for the adapters and the status mapping) and 12 frontend |
| Database, RLS, API and worker against PostgreSQL | `make test-integration` | PASS, 134 (13 template API and worker tests, 2 new schema tests for 0004) |
| Browser tests | `make e2e` | PASS, 4 of 4 |
| Secret scan and dependency audit | `make scan` | PASS |

### Review of PR #19 and fixes: 17 December 2026 (macOS)
The review reproduced defects 1 to 7 with temporary tests in MOCK; 8 and 9 came from reading the code and Meta's documentation. All nine are fixed on the same branch, recorded as D21 with migration 0005.

| # | Defect | Now |
|---|---|---|
| 1 | A draft edited during its submission was stored as the submitted wording | Locked while QUEUED or SENDING, 409 `SUBMISSION_IN_PROGRESS` |
| 2 | A submission stopped by a restricted account could never be repeated | The version is a plain draft again and can be submitted |
| 3 | A timeout was recorded as REJECTED, and a later sync hid the open draft | UNKNOWN, settled only by a complete sync; an open draft is always shown |
| 4 | A second version was created again instead of edited, and a status landed on the wrong version | Edited by template ID; the replaced version is ARCHIVED |
| 5 | The category of an approved template could be changed locally | The category belongs to the version; a change creates a draft |
| 6 | A failed sync ended as DONE, "0 templates read" | FAILED, or retried when transient |
| 7 | One template that could not be stored stopped the whole sync | Skipped and counted |
| 8 | Only the first 100 templates were read | All pages, by cursor only |
| 9 | A category changed by Meta was ignored | Recorded |

| Check | Command | Result |
|---|---|---|
| Lint, types, contract | `make check` | PASS |
| Backend unit | `pytest`, MOCK, no META_* values | PASS, 118 |
| Integration, RLS, round trip 0005 to 0004 with data | `pytest tests/integration`, MOCK | PASS, 150 |
| Mutation checks | 11 guards disabled one at a time | Each made at least one test FAIL; restored |
| Browser tests | `make e2e` | NOT_RUN locally; CI runs them |
| Live Meta API | none | NOT_RUN, unverified |

Known: before the fixes `test_real_session_and_revoked_member` failed three times locally with `KeyError: 'email'`, on `main` as well; it passed in the later runs. Cause not investigated.

### UAT status after PR #19
| ID | Status | Evidence |
|---|---|---|
| UAT-007 | PASS in MOCK | `test_templates_api.py`: only a draft on a CONNECTED account can be submitted, a refusal is recorded as REJECTED on the version, an archived template refuses both edit and submit, and an unknown provider status becomes DISABLED rather than sendable. The live provider half stays BLOCKED with UAT-021 |
| UAT-002, UAT-031 | PASS (template part) | `test_role_matrix_for_template_endpoints` over all seven operations and four roles, with no database change on a denial |

### Contacts and Templates pages (PR 6 of the plan): 17 December 2026, macOS
Branch `feat/sprint-2-pages`, merged with `main` after #19. The shadcn/ui decision is renumbered to D22, because D21 was taken by the template fixes. Contract v1.3.3 marks fields of `Contact` and `Template` as required that the API already always sends.

Adapted to D21 and corrected while doing so:

| Defect | Now |
|---|---|
| Editing a template sent only its body, so a header, footer and buttons were lost, at the provider too | Only the body text is replaced |
| Every API refusal in these forms read "cannot reach the server" | The form shows the reason; the Sprint 2 error codes have their own text |
| A submitted template stayed "draft" until a reload | The list is read again until the answer arrives, for about one minute, and then advises a sync |
| A contact form was filled from the list but saved under a fresh revision, which could overwrite a newer edit | Filled from the same read as the revision |
| An external reference could not be removed, and a contact without a number could not be edited | Both are allowed |
| A restricted account could not be synced | Any account that is not disconnected can |
| The menu overflowed at 360 px | It wraps |
| API: a device clock milliseconds ahead refused a consent grant or an opt-out | Up to one minute ahead counts as now, the allowance the database trigger already had |

| Check | Command | Result |
|---|---|---|
| Lint, types, contract, generated types | `make check` | PASS |
| Backend unit, integration | `pytest`, `pytest tests/integration`, MOCK, no META_* values | PASS, 118 and 151 |
| Component tests, axe, build | `npm test`, `npm run build` | PASS, 24 |
| Browser tests | `playwright test` against the local stack in MOCK | PASS, 5 of 5; the first run failed 3 and found the menu and clock defects |
| Mutation checks | 4 page fixes reverted one at a time | Each made a test FAIL; restored |

Open: the template list cannot show an unknown submission after a reload, nor that a sync failed, because the contract has no field for either. The contact part was adapted and tested, not fully reviewed.

### Contact import: PR #24 (PR 4 of the plan)
Branch `feat/sprint-2-import`, green on 18 December 2026. The five import operations of the contract, with no migration: 0003 already created `import_jobs` and `import_job_errors` with their policies, and its column grants proved wide enough.

The three items `HANDOVER.md` section 8 left open are settled as **D23** on the owner's instruction of 18 December 2026, using the figures the documents already carry: private storage on with one private bucket, a 10 MiB file cap (TDD section 4) and 30 days for raw files (SECURITY). The sweeper that enforces retention belongs to Sprint 5; this sprint records the policy and keeps the object key and digest a sweeper needs.

What the path enforces:
- The browser uploads to the API, never to storage, so no signed URL and no service key reaches a page. One byte past the limit is enough to refuse a file, so an oversized upload is never held in memory in full.
- Nothing is parsed inside a request. A preview and a commit are queued for the outbox worker and answered 202 with the job in PROCESSING.
- A preview is bound to the file digest, the mapping and the worksheet. A commit carries that version, and the worker re-reads the stored file and refuses to write when the digest no longer matches.
- A number is never guessed: one without a country code is read with the region the mapping declared, and anything invalid for it becomes a row error naming its row.
- A workbook is opened read-only with cached values, so no formula is evaluated and no macro runs. One that claims to unpack beyond 200 MiB is refused before it is read, and rows and columns are capped.
- Importing is not consent: no consent row is written here, and an external reference that belongs to another contact becomes a row error rather than an overwrite.
- Cell values are stored as read. A leading formula character is not stripped, because a phone number legitimately starts with a plus; neutralising those prefixes belongs to the export path in Sprint 4.

New dependencies, each a pure-Python wheel checked on Python 3.14 before use because their classifiers stop earlier: `openpyxl` 3.1.5, `phonenumbers` 9.0.45, `python-multipart` 0.0.36 and the `types-openpyxl` stubs. The lockfile change is purely additive and was written with uv 0.13.15, the version CI pins; uv 0.11 on the workstation had downgraded the lock revision from 5 to 3, which was reverted.

### What the CI runs found on PR #24
| Run | Result | Cause |
|---|---|---|
| 50220611406, first attempt | FAIL before any test | `make up` could not start Supabase: the image registry answered `Rate exceeded` four times, and the half-started stack then left port 54322 bound. Infrastructure, not the branch; `checks` passed in the same run |
| 50220611406, re-run | 1 of 169 failed | The test that proves a commit refuses a changed file replaced a stored object through `PrivateStorage.put`, which only creates: Supabase Storage answered 400. The product is right to create only, since every upload gets its own key, so the test now writes the replacement from outside the application with an upsert of its own |
| 50244895600 | PASS | |

### Results on PR #24, run 50244895600
| Check | Command | Result |
|---|---|---|
| Lint, types, contract, generated types | `make check` | PASS |
| Unit and component tests | `make test` | PASS, 134 backend (16 new for reading files and mapping rows) and 24 frontend |
| Database, RLS, API, worker and private storage | `make test-integration` | PASS, 169 (13 new import tests) |
| Browser tests | `make e2e` | PASS, 5 of 5 |
| Secret scan and dependency audit | `make scan` | PASS |

### UAT status after PR #24
| ID | Status | Evidence |
|---|---|---|
| UAT-003 | PASS | `test_uat_003_seven_hundred_rows_are_previewed_then_written`: the preview counts 700 rows as new with nothing written yet, and the commit inserts exactly 700. Not one of them arrives with a standing consent |
| UAT-004 | PASS | Repeated rows are counted and written once; the same commit key answers identically without a second write; a later commit of the same import answers 409 |
| UAT-005 | PASS | A missing name and an unreadable number become row errors naming their rows while the valid rows are still written; an empty file answers 422, one above 10 MiB answers 413, and a file with no header fails the job with a code rather than a quote of its content |
| UAT-002, UAT-031 | PASS (import part) | `test_role_matrix_for_import_endpoints` over all five operations and four roles, with no database change on a denial, plus the cross-workspace 404 test |

Sprint 2 is now complete: contacts, groups and consent (#18), templates (#19), the pages (#20) and import (#24), on the schema of #17 and the contract of #16.

Mutation checks for this PR are NOT_RUN: they need someone to disable one guard at a time on a local stack.

### Next approved task
The owner approves the phases in section 8 of `docs/roadmaps/WHATSAPP_SAAS_UI_UX_ROADMAP.md`, whose audit was written on 18 December 2026 against `main` = `e7f3e65`. It also names decisions to settle first (D22 has since been recorded as approved, since PR #20 was merged): recording the token table of its section 3 as its own decision, and confirming that Penagihan stays out of the navigation until Phase 2. Then Sprint 2b runs in five pull requests: design tokens (D22), the app shell, the shared components and a restyle of the pages that exist, with no API, schema or behaviour change. Its brief is `docs/roadmaps/WHATSAPP_SAAS_UI_UX_ROADMAP.md`, still marked not started, and it needs a plan the owner approves before implementation. Sprint 3 (the campaign engine) follows it.

Still open and not blocked by either: the Meta test WABA is blocked, so UAT-021 stays BLOCKED and template submission and sync are proven only in MOCK; D13 (the opt-out words) is unconfirmed, which changes a constant rather than the schema; and retention has a recorded policy but no sweeper until Sprint 5.

### UI/UX audit additions: 22 December 2026 (macOS)
A second audit on the same commit, with screenshots, was merged into the 18 December one: section 2.1 (screenshot findings), the missing import page as phase 2b.6, approval rules, the D12 note on in-app test messages, an alternative for the approval state, and D22 recorded as APPROVED.

| Check | Command | Result |
|---|---|---|
| Stack | `make up` (MOCK) | PASS after adding three variables to the local `.env` |
| Screenshots | temporary Playwright script, 10 screens at 1440 and 390 px, synthetic data | Taken and reviewed; script deleted, images not committed |
| Docs | `make check` | PASS |

Found on the way: `scripts/up.sh` only rewrites keys that already exist in `.env`, so a `.env` made before PR #24 lacks `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` and `IMPORT_BUCKET`, and `make up` stops with `SUPABASE_URL: unbound variable`. Fixed locally by appending the missing names from `.env.example`; the script is unchanged and the defect is open.

### Sprint 2b, phase 2b.1 (tokens): 22 December 2026 (macOS)
Branch `feat/2b1-tokens`. Applies section 3 of the UI/UX roadmap as D24: the brief's palette with derived values, `--line-soft` for decorative borders, Inter self-hosted, and fixed type, radius and shadow scales with Tailwind's defaults removed. Eleven class names moved to the new scale (`text-2xl` to `text-title`, `text-base` to `text-heading`, `rounded-md` to `rounded-sm`, `rounded-lg` to `rounded-md`, `shadow-lg` to `shadow-overlay`). No layout, behaviour, API or schema change. New dependency: `@fontsource-variable/inter` 5.3.2 (OFL-1.1), pinned.

Contrast of the shipped tokens, computed by `src/styles/tokens.test.ts` from `index.css` (replaces the Sprint 0 evidence):

| Pair | Light | Dark | Minimum |
|---|---|---|---|
| ink on page / surface | 13.55 / 14.42 | 15.63 / 12.94 | 4.5 |
| muted on page / surface | 6.22 / 6.62 | 9.82 / 8.13 | 4.5 |
| accent as text on page / surface | 4.70 / 5.01 | 9.76 / 8.08 | 4.5 |
| on-accent on accent | 5.01 | 8.74 | 4.5 |
| on-primary on primary | 15.07 | 16.36 | 4.5 |
| danger on surface | 6.47 | 7.94 | 4.5 |
| on-notice on notice | 8.15 | 10.29 | 4.5 |
| line on page / surface | 3.35 / 3.57 | 5.53 / 4.58 | 3 |

| Check | Command | Result |
|---|---|---|
| Lint, types, contract | `make check` | PASS |
| Component tests | `npm test` | PASS, 50 (26 new token checks) |
| Token mutation checks | muted weakened to `#9aa59f`; one dark token removed | 2 and 1 tests FAIL; restored |
| Build | `npm run build` | PASS; Inter latin subset 48 kB woff2, loaded only for the characters a page uses |
| Browser tests | `make e2e` after `make up` | PASS, 5 of 5 |
| Font in the browser | `document.fonts.check('14px "Inter Variable"')` | true |
| Backend | not run: no backend file changed | — |

### Sprint 2b, phase 2b.2 (shared components): 22 December 2026 (macOS)
Branch `feat/2b2-components`. No API, schema or behaviour change; every existing test passes without edits.
- `components/ui.tsx`:
  - Button gains a ghost variant, two sizes and an icon slot.
  - Field and Select get their own error slot, tied to the control by `aria-describedby` and `aria-invalid`.
  - New Textarea, which replaces the inline textarea of the template form.
- `components/status.tsx`: one `StatusBadge` with a label, icon and tone for every consent, account, webhook and template status. `satisfies Record<...>` over the contract types makes a missing status a type error. It replaces `CONSENT_STATUS`, `ACCOUNT_STATUS`, `TEMPLATE_STATUS` and `WEBHOOK_STATUS`, which are gone.
- `components/states.tsx`: `Loading`, `Empty` and `ErrorState`. Every page now renders its loading and error states from these, and lists offer a "Coba lagi" retry.
- `components/menu.tsx`: a Radix dropdown menu and a "…" trigger for row actions. It is not used by a page yet; 2b.4 moves row actions into it.
- `lib/utils.ts`: tailwind-merge now knows the D24 text sizes. Before this, `cn('text-caption text-accent')` dropped the size, because it read `text-caption` as a colour.
- New dependency: `@radix-ui/react-dropdown-menu` 2.3.1, pinned. Its peer range includes React 19.

| Check | Command | Result |
|---|---|---|
| Lint, types, contract | `make check` | PASS |
| Component tests | `npm test` | PASS, 63 (13 new, with axe) |
| Mutation checks | error not described; tailwind-merge scale removed; retry always shown; menu trigger unnamed; one status entry removed | Each FAIL (the last one in `tsc`); restored |
| Same, badge icon `aria-hidden` removed | `npx vitest run src/components` | Still PASS: Lucide marks its icons `aria-hidden` by default, so the outcome is unchanged |
| Browser tests | `make e2e` after `make up` | PASS, 5 of 5 |

Known and left for 2b.4:
- Long template labels such as "Draf, belum dikirim ke penyedia" wrap inside the badge in a narrow column. The tests use these texts, so shortening them belongs to the copy pass.
- The last row action on the template list is still cut off at the table edge.

### Sprint 2b, phase 2b.3 (app shell): 22 December 2026 (macOS)
Branch `feat/2b3-shell`. Navigation follows the owner's answer of 22 December 2026: two groups, and only pages that exist. Workspace: Kontak, Template Pesan. Administrasi: Integrasi, Pengaturan. Penagihan stays out until Phase 2; the other entries join with their sprint. No API, schema or behaviour change on the server.

What changed:
- `layouts/AppLayout.tsx`:
  - Sidebar with the product mark and the two groups, with icons.
  - Header with a workspace switcher (a radio menu that marks the current workspace and shows the role) and an account menu (email, theme, sign-out).
  - On phones, a drawer (`components/sheet.tsx`) that closes after a link is chosen.
  - The main region takes focus from the skip link.
- `features/workspaces/queries.ts`: `useSelectedWorkspace`, a small store over `localStorage`. Switching workspace remounts the page, so nothing of the previous workspace stays on screen; it also follows a switch made in another tab. Selection is context only: the API checks membership on every request.
- `components/page.tsx`: `PageHeader`, used for the title on every page.
- `components/menu.tsx`: label, separator and radio items.
- The "Workspace" menu entry is gone: its page stays at `/workspaces` and is reached from the switcher ("Semua workspace dan undangan").
- The product mark reads "Kampanye WhatsApp", the current app title. The product name is still an open decision.

Tests changed, because the interaction did: theme and sign-out are now reached through the account menu. The browser tests use a helper for that; nothing else in them changed.

| Check | Command | Result |
|---|---|---|
| Lint, types, contract | `make check` | PASS |
| Component tests | `npm test` | PASS, 66 (3 new: switcher, account menu, navigation groups) |
| Browser tests | `make e2e` after `make up` | PASS, 5 of 5, with a new keyboard path (skip link, then the first action inside the content) and the phone drawer at 360 px |
| Before the locator update | `make e2e` with the old tests | 4 of 5 FAIL on the moved theme and sign-out buttons, as expected |

### Sprint 2b, phase 2b.4 (restyle, first part): 22 December 2026 (macOS)
Branch `feat/2b4-pages`. Approved by the owner ("lanjut 2b.4"), including shorter status labels and the test updates they need. No API, schema or server behaviour change.

What changed:
- **Row actions.** Contacts, groups and templates show one action per row, with the rest behind a "…" menu.
  - Contacts: Persetujuan, then Ubah and Arsipkan in the menu.
  - Groups: Anggota, then Ubah and Hapus in the menu.
  - Templates: "Kirim ke penyedia" while the template is a draft that can be sent, otherwise Lihat, with the rest in the menu.
  - A dialog opened from the menu returns focus to its "…" button. Fixes the cut-off "Arsipkan" from the 2b.2 notes.
- **Tables.** Lighter borders and a muted header. The actions column stays in view while a narrow table scrolls sideways. Dates and numbers no longer wrap. Content width is now 72rem instead of 56rem.
- **Sections without frames** for lists that bring their own frame, with the main button beside the title. Cards use the decorative border (`line-soft`). Page forms are capped at 30rem (480 px).
- **Shorter status labels**, with the longer meaning kept in `statusDetail` and shown in the template preview:
  - Consent: "Setuju", previously "Setuju menerima pesan".
  - Templates: "Draf", "Ditinjau penyedia", "Ditolak", "Dijeda" and "Nonaktif".
  - Badges no longer wrap.
- **Copy.**
  - The consent reminder moves into the page description.
  - The templates page no longer repeats the MOCK banner.
  - "Belum ada jawaban" gets its advice as a line under the badge instead of inside it.

Not in this part, and still open for 2b.4: the auth, workspace list, integrations and settings pages only received the shared changes (card border, form width). The "Mode pengiriman" card on Integrations still repeats part of the MOCK banner. On a 360 px phone, long names wrap in the contacts table and the number scrolls under the actions column.

| Check | Command | Result |
|---|---|---|
| Lint, types, contract | `make check` | PASS |
| Component tests | `npm test` | PASS, 66. Updated for the row menu and the new labels. A new check confirms that focus returns to "…" after a dialog closes. |
| Mutation | Focus return disabled in `dialog.tsx` | The focus check FAILS, as expected. Restored. |
| Browser tests | `make e2e` after `make up` | PASS, 5 of 5, axe clean in both themes at 360 and 1440 px |
| Screenshots | Temporary Playwright script, MOCK, synthetic data, deleted after the run | Reviewed: contacts, row menu, templates, integrations, settings, contacts at 360 px. Not committed. |

### Sprint 2b, phase 2b.4 (restyle, second part): 23 December 2026 (macOS)
Branch `feat/2b4-rest`. Approved by the owner ("lanjut sisa 2b.4"). No API, schema or server behaviour change. This closes the open items listed under the first part.

What changed:
- **Sign-in, registration and reset pages:** the product mark above a framed panel. The mark is shared with the sidebar through `components/brand.tsx`.
- **Integrations:**
  - The "Mode pengiriman" card is gone. The MOCK banner already says what it said. The note that credentials and mode are set on the server, and that tokens never appear on the page, is now the page description.
  - In META_TEST, the test-mode sentence stays as a note, because the banner shows only in MOCK.
  - Each account is its own panel, two per row on wide screens, with smaller buttons.
- **Workspace list:** a framed list with the role under the name, and smaller "Buka" buttons.
- **Members and invitations:** smaller row buttons.
- **Borders:** every remaining `line/40` border now uses `line-soft`.
- **Contacts table on phones:** names keep a minimum width, so a long name no longer wraps into many short lines. The table scrolls sideways instead.

| Check | Command | Result |
|---|---|---|
| Lint, types, contract | `make check` | PASS |
| Component tests | `npm test` | PASS, 66, no test changes |
| Browser tests | `make e2e` | PASS, 5 of 5, axe clean in both themes at 360 and 1440 px |
| Screenshots | Temporary Playwright script, MOCK, synthetic data, deleted after the run | Reviewed: sign-in, workspace list, integrations, settings, integrations at 360 px. Not committed. |

### Kapso sandbox test path (D25), built and tested in MOCK: 23 December 2026 (macOS)
Branch `docs/kapso-sandbox-plan`. The owner approved the plan and D25: "ya, setuju, bangun dan tes di mode simulasi". The plan is `docs/plans/KAPSO_SANDBOX_TEST_PLAN.md`. **No request was made to Kapso, no real message was sent, and `.env` stays `MESSAGING_MODE=MOCK`.** UAT-021 stays BLOCKED.

What changed:
- **`core/config.py`:** `META_TEST_PROVIDER`, `META` (default) or `KAPSO`. Startup refuses `KAPSO` outside META_TEST.
- **`integrations/whatsapp/meta_test.py`:**
  - A fixed `PROVIDERS` table, with Meta's host and `Authorization: Bearer`, and Kapso's proxy and `X-API-Key`. No setting can name another host.
  - `send_text` exists only for Kapso. It shares one guarded send path with templates: sendable account, configured test account, allowlist, no redirects, timeout, and `Unknown` after the request may have left.
- **`base.py` and `mock.py`:** `TextMessage` (1 to 4,096 characters) and `send_text` in the adapter contract and the MOCK adapter.
- **`workers/outbox.py`:** a `type: "text"` payload is sent as text. No migration.
- **`workers/send_test.py` and `Makefile`:**
  - `make send-test ... TEXT=...` is accepted only with `KAPSO`, and `KAPSO` refuses a template.
  - The confirmation names the provider and the exact text.
  - Every D12 check stays.

| Check | Command | Result |
|---|---|---|
| Lint, types, contract | `make check` | PASS |
| Unit tests | `uv run pytest tests/unit` | PASS, 147. 9 new: Kapso host and header, guards, doubt is Unknown, only two hosts, MOCK text offline, body limits, settings. |
| Integration tests | `make test-integration` | 159 passed, 13 failed. The same 13 fail on `main` without these changes (156 passed): every one is in `test_imports_api.py`, with `STORAGE_UNAVAILABLE` (503), because the local Supabase storage container is not running. 3 new tests pass: text and provider must match; a Kapso text goes through the worker once, with the attempt committed before the call; a timeout is UNKNOWN and is never resent. |
| Mutation | Free-text guard for Meta disabled | Its test FAILS, as expected. Restored. |
| Mutation | `KAPSO` outside META_TEST allowed | Its test FAILS, as expected. Restored. |

An earlier integration run showed extra errors in the accounts and contacts tests. Three test processes had been started against the same database at once. Run alone, they pass.

Not done (plan section 5, steps 3 to 5): the Kapso account and API key, the read-only health check through Kapso (needs its own approval), and the one typed-approval send.

### Fix: compose did not pass META_TEST_PROVIDER (D25): 23 December 2026 (macOS)
Found when the owner switched to the Kapso sandbox. `compose.yaml` lists each variable by name, and PR #31 did not add `META_TEST_PROVIDER`. The API and worker containers therefore ran META_TEST with the default provider `META`, holding the Kapso key. A validation would have sent that key to `graph.facebook.com`.

**No request was made.** `app.outbox_jobs` had no job created in the 30 minutes before the fix. Containers were recreated at once with the line added: `printenv` showed `META_TEST / KAPSO` in both, and the worker's configured host was `https://api.kapso.ai/meta/whatsapp`.

| Check | Command | Result |
|---|---|---|
| New guard | `pytest tests/unit/test_settings.py -k compose`: every `META_*`, `MESSAGING_*` and the suppression key must appear in `compose.yaml` | PASS with the fix; FAILS with the old `compose.yaml` (`['META_TEST_PROVIDER']`) |
| Lint, types, contract | `make check` | PASS |

### First real send through our own outbox: Kapso sandbox (D25), 23 December 2026 (macOS)
The owner configured `.env` (`MESSAGING_MODE=META_TEST`, `META_TEST_PROVIDER=KAPSO`, the Kapso key, the sandbox phone number and WABA IDs, and an allowlisted phone activated in the sandbox). Claude never saw the key or the IDs: settings were checked by presence and length only.

What happened, from `app.outbox_jobs`, `app.messages` and `app.message_attempts`:

| Time (UTC) | Event | Result |
|---|---|---|
| 00:23 | Two validations of a different account ("mietechtech", the old Meta IDs) | Refused by our adapter before any network call: "not the configured test account" |
| 00:28 | Validation of the sandbox account ("mtt"), one read-only `GET {phone_number_id}?fields=health_status` through Kapso | CONNECTED. **Kapso answers the D17 health check for the sandbox number**, the main open risk of the plan |
| 00:28 | A template submission from the Templates page | Kapso answered 403, as documented ("Send templates ❌"). Nothing was sent |
| 00:31 | `make send-test WORKSPACE=… TO=… TEXT="Pesan uji sistem, abaikan."`, run by the owner in a terminal, with `KIRIM <number>` typed | One message, one attempt, ACCEPTED with a provider `wamid`. Payload `type: text`, the synthetic body |

**The owner reports the message arrived on the phone.** That is the owner's observation; no delivery webhook was received (D25), so the stored status stays ACCEPTED and is not claimed as DELIVERED.

What this proves: the path, on a real provider, from persisted intent, to the attempt committed before the call, to the provider call, to the acceptance recorded, plus the health check and the allowlist. What it does not prove: the Meta account, templates, campaigns or delivery webhooks. **UAT-021 stays BLOCKED.**

Afterwards `.env` was set back to MOCK: the two Kapso lines were commented out, and the containers were recreated and show `MOCK / META`. The Kapso key remains in the owner's `.env`.

### 2b.6 Import page, with header inspection (D26): 23 December 2026 (macOS)
Branch `feat/2b6-import`. The owner chose option A: the API exposes the worksheets and their header names so the page can offer a mapping.

What changed:
- Migration `0006_import_inspection`: `import_jobs.sheets` JSONB (must be an array), `UPDATE (sheets)` granted to `app_api`, and the outbox kind `INSPECT_IMPORT` added to the kind checks and the Owner/Admin enqueue and read policies. The downgrade deletes queued inspections, lifting FORCE row security for that one statement, as 0003 does.
- Upload enqueues `INSPECT_IMPORT` (dedup `inspect:{job}`). The worker reads the header row of each worksheet (`spreadsheet.inspect`, at most 50 worksheets) and stores names only. A file it cannot read fails the import while it is still UPLOADED.
- Preview refuses, with 422, a mapping that names a missing column (`UNKNOWN_COLUMN`) or worksheet (`WORKSHEET_NOT_FOUND`) once the columns are known. Before that, the worker fails the preview with `UNKNOWN_COLUMN`, where it used to report every row as `NAME_MISSING`.
- Contract v1.4.0: optional, nullable `ImportJob.worksheets`; frontend types regenerated.
- Page `/contacts/import` (Owner and Admin), linked from the contact list:
  - steps: upload (10 MB checked in the browser too), worksheet, column mapping guessed from common header names, default region (ID), preview with six counts and a row-problems table, commit, result;
  - states on the page and in the preview that importing records no consent;
  - the job ID is kept in the address, so a reload continues the same import.

| Check | Command | Result |
|---|---|---|
| Storage for imports | `make up` (local storage had stopped; `supabase stop` then `make up`, data kept: 95 tenants and 25 contacts before and after) | PASS, migration at 0006 |
| Lint, types, contract | `make check` | PASS |
| Unit | `pytest tests/unit` (new: inspection of CSV and workbook, never a cell value, no-header failure, `check_columns`) | PASS |
| Integration, alone | `make test-integration` | 176 passed (4 new: inspection, 422 `UNKNOWN_COLUMN` then a good preview, worker refusal before inspection, unreadable upload). The first run failed `test_migration_round_trip`, because the downgrade's delete was blocked by FORCE row security; fixed |
| Frontend | `npm test` | 75 passed (9 new: guessing, upload with key and multipart, 10 MB refusal, worksheet and region sent, required fields, 422 message, preview and commit, failed read, role) |
| Browser, MOCK | `make e2e` | 6 passed; new flow with a synthetic CSV (`;` delimited, 4 rows: 2 imported, 1 without a name, 1 not a number), axe and overflow in both themes at 360, 768 and 1440 px |

Screenshots at 1440 and 360 px were reviewed locally and not committed.

The owner's local `.env` had a space after a comma in `META_TEST_RECIPIENT_ALLOWLIST`, which made `make up` fail when the shell read the file. The spaces were removed; the value is otherwise unchanged. The `scripts/up.sh` defect (missing `.env` keys are not added) is still open.

UAT: UAT-003 and UAT-005 are now also covered through the page. Unresolved: header names come from the file and could be personal in a careless file; they are shown only to Owner and Admin (D26).

### 2b.5 Pengguna dan Hak Akses split: 23 December 2026 (macOS)
Branch `feat/2b5-users-access`, frontend only: no API, contract or schema change.

What changed:
- New page `/settings/members`, "Pengguna dan Hak Akses", in the Administrasi menu before Pengaturan. It holds the member list and invitations, moved from `/settings`, plus a table of what each role may do today. The owner-only rule is unchanged: other roles see a notice and the role table, and the page makes no `/members` request for them.
- `/settings` keeps only the workspace profile. A non-owner's notice there links to the new page.
- Navigation: a link whose path has a child link in the menu matches exactly, so Pengaturan is not marked current on `/settings/members`.
- Member and invitation rows wrap only long words (`overflow-wrap:anywhere`) instead of `break-all`, which split "Pengamat" at 360 px.

| Check | Command | Result |
|---|---|---|
| Lint, types, contract | `make check` | PASS |
| Frontend | `npm test` | 77 passed. The invite and revoke tests now open `/settings/members`; their assertions are unchanged. New: the page and role table, a non-owner sees no members, the navigation order and current page |
| Browser, MOCK | `make e2e` | 6 passed. The invite, accept and revoke flow goes through the new page, and axe and overflow run there in both themes at 360, 768 and 1440 px. The first run found `scrollable-region-focusable` at 360 px (the role table scrolled); fixed by letting the text wrap |

Screenshots at 1440 and 360 px were reviewed locally and not committed.

### Sprint 3 slice 3.1: campaign drafts, preview and confirmation: 23 December 2026 (macOS)
Branch `feat/sprint-3-campaigns`. The plan `docs/plans/SPRINT_3_PLAN.md` and D27 to D31 were approved by the owner ("setuju semua rekomendasi, lanjut bangun 3.1"). This slice is API only and sends nothing: no message, attempt, outbox job or reservation is created by any of it.

What changed:
- **Contract v1.5.0 (D30).**
  - New `GET /campaigns/{id}/render` and `GET /usage/limits`.
  - Preview gains counts by exclusion reason.
  - The campaign list gains `status` and `q` filters.
  - `Usage` gains the frequency cap, quiet hours and `configured`.
  - `QuietHours` replaces the free object in `LimitInput`.
- **Migration `0007_campaigns`.**
  - Tables: `pricing_rates` (global; a trigger refuses overlapping intervals; a labelled synthetic MOCK tariff is seeded), `workspace_limits`, `campaigns`, `campaign_groups`, `campaign_quotes`, `campaign_recipients` and `usage_records`.
  - `messages` gains `campaign_id` and `campaign_recipient_id` with their partial unique indexes.
  - Owner, admin and operator may read `messages`, for the frequency cap now and for results in 3.2.
  - Every new table has forced RLS. Operators build drafts; only owner and admin write frozen recipients; only the owner writes the limit.
- **`app/core/campaigns.py`, the one renderer.** It also holds variable sources (`full_name`, `email`, `external_reference`, `attr:<key>`, `text:<words>`), the reason order, the preview hash, round-up estimates, the monthly period in the workspace timezone, and quiet hours across midnight.
- **Endpoints.** create, list, get, update (draft only, raises the revision and clears the preview), validate, render, confirm (owner and admin), reopen (READY or SCHEDULED, only without messages), and get or set the limit (set is owner only).
- **Validate** resolves the audience, de-duplicates it, and excludes contacts in this order: `ARCHIVED`, `INVALID_NUMBER`, `OPTED_OUT`, `NO_CONSENT_FOR_PURPOSE` (consent for the campaign's purpose or ALL, D29), `MISSING_VARIABLE`, `FREQUENCY_CAP` (D27). It also takes a quote and stores the preview hash.
- **Confirm** recomputes the audience and refuses with `PREVIEW_STALE` if anything moved (UAT-023). It also refuses an expired quote, a missing rate (D28) and a budget below the estimate. On success it freezes the recipients and moves the campaign to READY with `approved_by`.

| Check | Command | Result |
|---|---|---|
| Migration | `alembic upgrade head`, `downgrade 0006`, `upgrade head` on the local database | PASS. An overlapping rate and a `*` rate for META were refused by hand |
| Lint, types, contract | `make check` | PASS |
| Unit | `pytest tests/unit` (new `test_campaign_rules.py`: placeholders, renderer, sources, mapping, D29, round-up, country, period, quiet hours, hash) | PASS |
| Integration, alone | `make test-integration` | 196 passed, 20 new in `test_campaigns_api.py`. Covered: the preview with every reason, render, confirm roles and frozen scope, UAT-023 (edit and a later opt-out), reopen, validation refusals, workspace references, frequency cap and limit, a limit below reservations, list filters, role matrix, another workspace |
| Mutation | Consent read for any purpose; confirm without recomputing | Each made tests fail (3 and 1), then reverted |
| Frontend | `npm test` (types regenerated, no page change) | 77 passed |

Not done in this slice (by plan): start, schedule, pause, resume, cancel, results, dispatch, reservation and the worker's purpose-aware consent (3.2); the pages (3.3). UAT-023 is covered at the API; the other Sprint 3 UAT IDs need 3.2.

Note: `MISSING_VARIABLE` was added to the approved reason list (D30) because a send must not carry an empty parameter.

### Sprint 3 slice 3.2: launch and dispatch: 23 December 2026 (macOS)
Branch `feat/sprint-3-dispatch`, from `main` after PR #36. This builds plan section 3.2. How it keeps the plan, and the two places it differs, are in **D32 (PROPOSED, for the owner to confirm)**. All of it ran in MOCK: the adapter is the in-process fake, and nothing left the machine.

What changed:
- **Contract v1.6.0, additive.**
  - `Campaign` gains `status_reason`, `launched_at`, `completed_at` and `message_counts`.
  - `Message` gains `contact_id` and `contact_name`, so campaign results name the contact and never show the number (D30).
- **Migration `0008_campaign_dispatch`.**
  - New outbox kind `RUN_CAMPAIGN`, with `outbox_jobs.campaign_id`. Owner, admin and operator may enqueue it.
  - `campaigns` gains `status_reason`, `launched_at` and `completed_at`. A check requires `completed_at` exactly in a final status.
  - `usage_records` gains `limit_id`.
  - New grants: the worker's reserved and settled columns; job attempts; `available_at` on insert.
  - A read policy on `message_attempts` for owner, admin and operator.
  - A results index.
- **API.**
  - start, schedule (from 1 minute to 30 days ahead), pause, resume, cancel, and paged results.
  - Every control answers 202 and only moves the campaign and queues a job. Start, schedule and resume need the owner's limit for this month (`BUDGET_LIMIT_MISSING`, D28), a connected account and an approved template.
- **Worker (`app/workers/campaigns.py`).**
  - **Launch** writes the frozen snapshot's messages, rendered by the one renderer, and one send job each.
  - **Before each attempt:** campaign RUNNING; account connected (otherwise the campaign pauses, UAT-010b); template approved; contact not archived; consent for the purpose (D29); not suppressed; frequency cap (D27).
  - **Quiet hours** defer the job without spending an attempt (D27).
  - **Budget:** an atomic reservation under the limit row's lock, against both the campaign's budget and the workspace limit (UAT-015).
  - **Money:** given back when a message ends unsent, kept by accepted and UNKNOWN messages.
  - **Rate limits:** 429 backs off within the cap and honours the provider's `Retry-After`, which the Meta adapter now reads (UAT-009).
  - **Completion:** COMPLETED, or COMPLETED_WITH_ERRORS when any message is FAILED or UNKNOWN.
  - Messages without a campaign keep their old checks.
- **MOCK adapter:** outcome sequences per recipient, and a retry hint.
- **The 3.1 preview** now counts the frequency cap from first attempts, as dispatch does.

| Check | Command | Result |
|---|---|---|
| Migration | `alembic downgrade 0007`, `upgrade head`, more than once on the local database | PASS |
| Lint, types, contract | `make check` | PASS |
| Unit | `pytest tests/unit` (adds quiet hours deferral and due time) | PASS |
| Integration, run alone | `make test-integration` | 209 passed. New `test_campaign_dispatch.py`: UAT-008b (700 recipients: 698 accepted, 1 refused, 1 timeout, 700 fake calls, results without numbers), 009, 010b, 013, 014, 015 (two campaigns racing for one limit across 6 workers; a held limit row), 016 and 024 (crash after the attempt, duplicate job, pause and resume), 017, 036, and the state machine |
| Mutation | Reservation never released; limit row read without its lock | Each made tests fail (008b and 009; the lock test), then reverted |
| Frontend | `npx tsc -b`, `npm test` (types regenerated) | PASS, 77 passed |

UAT status (MOCK, synthetic data): 008b, 009, 010b, 013, 014, 015, 016, 023 (3.1), 024 and 036 PASS at the API and worker level.

UAT-017 is PARTIAL. A late status changes `message_counts` and never the final status. The ordering of status events themselves (READ before SENT, duplicates) is covered by the existing `test_webhooks.py::test_status_events_move_forward_only`, not run here through a campaign.

Not run: any META_TEST or live send. The rate-missing pause is built but untested, because MOCK always has its synthetic rate and the rates table is written only by migrations. The pages are slice 3.3.

Open risks:
- Dispatch for one campaign takes turns on the campaign row; throughput is bounded by that, not measured.
- A campaign whose month rolls over pauses with `BUDGET_LIMIT_MISSING` until the owner sets the new month's limit.

### Sprint 3 slice 3.3: campaign pages: 23 December 2026 (macOS)
Branch `feat/sprint-3-pages`, from `main` after PR #37. This builds plan section 3.3 against contract v1.6.0, with no contract, schema or backend change. D32 is recorded as APPROVED: the owner merged PR #37 and asked for this slice. Everything ran in MOCK with synthetic data; nothing left the machine.

What changed (`frontend/src`):
- **Navigation:** Kampanye joins the Workspace group (`layouts/AppLayout.tsx`). Routes in `app/App.tsx`: `/campaigns`, `/campaigns/new`, `/campaigns/:id` and `/campaigns/:id/edit/:step`.
- **`features/campaigns/queries.ts`:** queries, server actions and helpers.
  - Each action sends the campaign's revision and its own `Idempotency-Key`.
  - Helpers: purposes and their template category (D29), exclusion and pause reasons in Indonesian, money from minor units, placeholders, and a workspace-local time converted to UTC.
  - Polling backs off from 2 to 30 seconds.
- **`CampaignsPage.tsx`:** the list, filtered by status on the server.
  - Drafts open the wizard; other campaigns open monitoring.
  - Viewers get a role notice and no campaign request.
- **`CampaignWizard.tsx`:** one URL per step, saving the server draft on each step.
  1. **Informasi:** name, purpose and connected account. Only templates that are APPROVED, of that account, and in the purpose's category are offered.
  2. **Penerima:** groups.
  3. **Template dan variabel:** a source for each placeholder (contact field, custom attribute, or fixed text).
  4. **Pratinjau dan validasi:**
     - shows the counts, the exclusion reasons, the estimate with the fixed budget sentence and a simulation-rate badge, and the server's rendered sample (D30);
     - confirming is for owner and admin only. It is enabled only while the preview's revision and hash are the ones the server still holds, there are eligible recipients and the estimate is known. Its label names the count and the estimate.
  5. **Jadwal dan kirim:** start now (after a dialog with the fixed sentence), schedule in the workspace time zone, or reopen as a draft.
  - No launch is shown as succeeding before the server answers.
- **`CampaignPage.tsx`:** monitoring.
  - Status with the pause reason, facts, and counts by message status.
  - "Diterima penyedia" is explained as not yet delivered.
  - Pause, resume, and cancel (with the fixed cancel sentence).
  - The results table names the contact, never the number. UNKNOWN rows carry the fixed sentence.
  - Polls while running or scheduled.
- **`UsageLimits.tsx` in Pengaturan:**
  - The owner sets the monthly limit in Rupiah, the frequency cap and quiet hours (D27, D28).
  - Admin and operator read them.
  - An unset limit says campaigns cannot be sent.
- **`components/status.tsx`:** campaign and message labels (roadmap section 9).
- **`lib/api.ts`:** Indonesian messages for the campaign error codes.

| Check | Command | Result |
|---|---|---|
| Types | `npx tsc -b` | PASS |
| Lint, format, contract | `make check` | PASS |
| Component | `npm test` | 91 passed. New `features/campaigns/campaigns.test.tsx`: 12 tests, with axe on the list, the first step, the preview and monitoring |
| Mutation | Confirm enabled regardless of the stored preview hash | The new hash-only stale test failed, then reverted |
| Browser | `npx playwright test` on the local MOCK stack | 7 passed. New: the campaign list, the wizard without an account, and the limits card, at 360, 768 and 1440 px in light and dark, with axe |

UAT status (MOCK, synthetic data):
- UAT-023 PASS in the page as well: a preview the server no longer holds cannot be confirmed.
- The wording UAT checks for cancel, unknown status and the budget estimate pass in component tests.

Not run:
- A full browser launch through the wizard. The MOCK template review answers PENDING, so no template becomes APPROVED in the local stack. The steps after Informasi are covered by component tests against the contract's shapes.
- No META_TEST or live send.

Open risks:
- The wizard reads templates and groups from their first pages and offers "load more" only for groups.
- A workspace with very many templates may not list the one a draft uses until more are loaded.

### Sprint 3 closing: 23 December 2026 (macOS)
Branch `feat/sprint-3-close`, from `main` after PR #38. This closes the Sprint 3 exit evidence. The review for the owner is `docs/plans/SPRINT_3_REVIEW.md`. Everything ran in MOCK with synthetic data; nothing left the machine.

What changed:
- **D33 (PROPOSED): simulated review verdicts in MOCK.**
  - A template whose name starts with `mock_approved_` is APPROVED at submission; one starting with `mock_rejected_` is REJECTED; any other name stays PENDING. An explicit scenario entry still wins.
  - Only `MockAdapter` reads this (`app/integrations/whatsapp/mock.py`). No setting, contract or schema change.
- **UAT-017 now goes through the real webhook processor** (`test_campaign_dispatch.py`).
  - After a campaign completes, signed status webhooks arrive: READ before SENT, an old duplicate, then a late failure.
  - Each event is stored once, at the provider's timestamp. The message stays READ, the counts follow, and the campaign stays COMPLETED.
- **Campaign page polling (fix to 3.3).**
  - The backoff counted every update of the campaign, including the wizard's saves, so the page arrived at its slowest interval (30 s).
  - It now slows down with the time the page has been watching: 2 s for 30 s, 5 s to 2 minutes, 15 s to 10 minutes, then 30 s.
  - The summary label "Selesai" became "Waktu selesai", so it no longer reads like the status.
- **Results table at 360 px.** It has no controls, so its scroll area is now a focusable, named region (axe `scrollable-region-focusable`). This is an opt-in `scrollLabel` on the shared `Table`; other tables are unchanged.
- **Browser test of the whole flow** (`e2e/foundation.spec.ts`, "run a campaign end to end in MOCK"):
  - connect and validate an account; a contact with consent in a group;
  - an approved template; the owner's limit;
  - the wizard, preview with the rendered sample, confirm, send;
  - monitoring shows "Selesai" and "Diterima penyedia", never the number. Layout and axe at 360, 768 and 1440 px.

| Check | Command | Result |
|---|---|---|
| Integration, run alone | `make test-integration` | 209 passed (before the final docstring wrap) |
| UAT-017 | `pytest tests/integration/test_campaign_dispatch.py -k 017` | PASS |
| Mutation | Forward-only status rule disabled in `app/workers/inbound.py` | UAT-017 failed (DELIVERED instead of READ), then reverted |
| Unit | `pytest tests/unit` (adds the review prefixes) | PASS |
| Lint, types, contract | `make check` | PASS |
| Component | `npm test` | 92 passed |
| Browser | `npx playwright test` on the local MOCK stack | 8 passed |

Local database repair, with the owner's approval ("ya, jalankan tiga perintah dari 0008"):
- **Symptom:** the first browser run got a 500 on start: `permission denied for table outbox_jobs`.
- **Cause:** the local database had applied an early draft of migration 0008 during slice 3.2. It lacked three objects the committed 0008 creates:
  - the INSERT grant on `outbox_jobs.available_at`;
  - `UPDATE (attempts)` on `outbox_jobs`;
  - the `read_members` policy on `message_attempts`.
- **Repair:** those three statements, taken verbatim from the migration file, were run once as `app_owner` in one transaction. The Alembic version stayed 0008, and no data was touched.
- **Scope:** CI and fresh databases were never affected. Another machine (for example the Windows/WSL one) that ran 3.2 before PR #37 may need the same repair; a database created after PR #37 does not.

UAT status: 008b, 009, 010b, 013, 014, 015, 016, 017, 023, 024 and 036 PASS in MOCK.

Not run: any META_TEST or live send. The rate-missing pause and throughput are unchanged from slice 3.2.

### Sprint 4 slice 4.2: inbox API and the service window: 23 December 2026 (macOS)
Branch `feat/sprint-4-inbox`, from `main` after PR #40. This slice builds plan section 4.2 under the approved D34 to D36 and D39. How a reply is recorded, checked and paid for is **D41 (PROPOSED, for the owner to confirm in the PR)**. Everything ran in MOCK with synthetic data; nothing left the machine.

What changed:
- **Contract v1.8.0, additive (D34 a to f):**
  - `GET /conversations/{id}` and `GET /conversations/{id}/notes`.
  - `Conversation` gains `contact_name`, `tags`, `last_message_at` and `window_open`; never the number.
  - Filters `status`, `assigned` (me, none, anyone) and `unread`.
  - `read: true` on update.
  - The reply refusal codes.
  - `RECEIVED` in `Message.status` for inbound messages.
- **Migration `0010_inbox`:**
  - `conversation_notes`, written only by its author.
  - Read and update policies on `conversations` for owner, admin and operator.
  - A reply-only insert policy on `messages` (OUTBOUND, PENDING, of a conversation, no campaign) and on `outbox_jobs` (one SEND_MESSAGE job per reply, keyed by the message).
  - The SERVICE price category with a labelled synthetic MOCK tariff.
  - An index for the inbox list.
- **API:**
  - List, read and update conversations (assign, tags, resolve, the shared read mark).
  - History of the account and contact, campaign messages included.
  - Notes.
  - Replies, answering 202 when recorded and queued.
  - A reply is refused with the reason before anything is written (D35, D36):
    - opt-out;
    - account not connected;
    - window closed for free text;
    - for a template: not approved, wrong purpose, no consent for the purpose, or a missing variable;
    - no limit, no rate, or no room in the limit.
- **Worker:**
  - Repeats those checks at dispatch, then reserves the cost (`workers/replies.py`). A reply that can no longer go ends SKIPPED and keeps nothing reserved.
  - Reservations of non-campaign messages are now given back on refusal too.
- **Page change:** "Pesan masuk" as the label of `RECEIVED`. The Kotak Masuk page itself is slice 4.3.

| Check | Command | Result |
|---|---|---|
| Integration, run alone | `make test-integration` | 227 passed. New `test_inbox.py`, 12 tests. UAT-022: free text 23 h 59 m after the inbound message is accepted and sent, 24 h 01 m after it is refused with `WINDOW_CLOSED`; a template outside the window needs consent for its purpose; an opted-out contact gets nothing; a reply that waited past the window (worker clock +2 h) is SKIPPED before any attempt with nothing reserved; a consent withdrawn while queued stops a template; outbound messages never open the window. Also: no limit, and a limit that fits one reply (the second is skipped at dispatch, a third refused); a repeated key records once, a changed body is 409; list order, unread counts, the shared read mark, assignment, tags, search and status filters, no number in any answer; history and notes; viewer 403, stranger 404, another workspace 404 for every operation; one flow through the real signed webhook; the database policies refuse a sent-looking message, a second job and a viewer's write. The test file ran three times in a row green |
| Mutation | The worker's window check removed; the worker's opt-out check removed; the API window doubled; the API purpose consent skipped; the PENDING condition removed from the reply policy | Each made a named test fail, then reverted (`cmp` against the saved files) |
| Unit | `pytest tests/unit` | PASS. New `test_inbox_window.py` (the window's edges). The route test counts 73 operations; the migration test lists `conversation_notes` |
| Lint, types, contract | `make check` | PASS |
| Component | `npm test` | 98 passed |
| Browser | `npx playwright test` on the local MOCK stack | 8 passed (no inbox page yet) |

Found and fixed while testing:
- **Downgrade:** the first downgrade of 0010 deleted the SERVICE rates and failed, because usage records pointed at them. It now keeps the rates and restores the old check as NOT VALID, and the seed does not insert them twice.
- **Flaky budget test:** one test assumed which of two queued replies the worker takes first. It now accepts either.

UAT status: UAT-022 PASS at API level in MOCK. The Playwright part is slice 4.3.

Not done:
- **Local database:** not upgraded to 0010; `make up` applies it once the PR is final.
- **Live sends:** no META_TEST or live send.

Open risks:
- **Search speed:** contact-name search is a plain `ILIKE` without a trigram index (`pg_trgm` is not installed), not measured on 10 000 conversations.
- **SERVICE price:** no verified rate is recorded, so a META_TEST free-text reply is refused with `RATE_MISSING` by design.

### Sprint 4 slice 4.1: analytics: 23 December 2026 (macOS)
Branch `feat/sprint-4-analytics`, from `main` after PR #39. The Sprint 4 plan (`docs/plans/SPRINT_4_PLAN.md`) is APPROVED with D34 to D39. This slice builds plan section 4.1. How viewers read aggregates is **D40 (PROPOSED, for the owner to confirm in the PR)**. Everything ran in MOCK with synthetic data; nothing left the machine.

What changed:
- **Contract v1.7.0, additive:** `Metrics.attempted` and `Metrics.delivered_recipients`, the failure and reply rates' denominators (D37).
- **Migration `0009_metrics`:** two SECURITY DEFINER functions owned by `app_bootstrap` (D40).
  - `app.workspace_metrics(period_start, period_end, campaign_id)` counts unique campaign messages by status, attempts, delivered recipients, replies within 24 hours of delivery, net reservation and actual charges, plus contacts, eligible contacts and active campaigns.
  - `app.workspace_usage(at)` returns the month's limit.
  - Both answer only for the current workspace and only to its members; a non-member gets no row.
  - `app_bootstrap` gets SELECT on nine tables through policies bound to the current workspace.
  - The consent order is frozen in the migration, and a unit test keeps it equal to `latest_first`.
- **API:**
  - `GET /analytics/overview`, `/analytics/campaigns` (one campaign, or all) and `/analytics/usage`, for every role including viewers.
  - Rates come from pure functions in `app/core/metrics.py`: a zero denominator gives null, and failures are counted among attempted messages only.
  - The period defaults to the workspace's month. A backward, naive or over-a-year period is refused with `PERIOD_INVALID`.
- **Pages:**
  - **Ringkasan (`/overview`):** contacts, eligible contacts and active campaigns; messages by status; four rates, each with its denominator in words ("2 dari 3 diterima penyedia"); estimate versus actual cost with the fixed budget sentence; this month's limit.
  - **Analitik (`/analytics`):** the same view per campaign. Owner, admin and operator pick a campaign; a viewer sees all campaigns together and never requests the campaign list.
  - **Both pages:** a period selector covering the workspace's last 12 months. An empty period says so and never shows 0%.
  - **Navigation:** Ringkasan and Analitik are in the Workspace group (UI roadmap section 5).
  - **Campaign monitoring:** links to its analytics.

| Check | Command | Result |
|---|---|---|
| Integration, run alone | `make test-integration` | 215 passed. New `test_analytics.py`: UAT-026 with nothing sent (null rates) and mixed outcomes (accepted, refused, timeout, read, a duplicate delivery event, a reply in time and one 25 hours late); period default and `PERIOD_INVALID`; every role reads aggregates while a viewer gets 403 on campaign results (UAT-018 aggregate part); a stranger gets 404; a foreign campaign ID counts nothing; the functions return no row to a non-member called directly. The downgrade-to-base round trip in `test_isolation.py` covers 0009 |
| Mutation | The functions' member check removed; the reply window widened to 48 hours | Each made a test fail (the direct non-member test; the mixed outcomes test), then reverted |
| Unit | `pytest tests/unit` | PASS. New `test_metrics.py` (denominators, null rates, periods). The migration tests count 14 functions, 7 definer functions and the bound policies |
| Lint, types, contract | `make check` | PASS |
| Component | `npm test` | 98 passed. New `features/analytics/analytics.test.tsx`: 6 tests, axe on Ringkasan and Analitik |
| Browser | `npx playwright test` on the local MOCK stack | 8 passed. The campaign flow now ends on Analitik ("0% · 0 dari 1 diterima penyedia", because MOCK reports acceptance only) and Ringkasan, at 360, 768 and 1440 px in light and dark, with axe |

The local database was upgraded to 0009 with `alembic upgrade head`, the command `make up` runs.

UAT status:
- UAT-026 PASS in MOCK.
- UAT-018 PARTIAL: the aggregate part passes; exports are slice 4.4.

Not run: any META_TEST or live send. Actual charges stay null because no provider reports them yet.

Open risks:
- **Speed:** the metrics function scans a period's campaign messages. It is not measured on 10 000 messages; an index or a summary table follows if it is slow.
- **Month boundaries:** months follow the workspace time zone. A message created at the boundary counts in the month of its creation, not of its delivery.

## Sprint log template
Date / sprint / task IDs / changed files / test commands and exact outcomes / UAT IDs / known defects / blockers / decisions / next approved task. Mark PASS only with reproducible evidence; distinguish SKIPPED and BLOCKED. Update after each implementation session.
