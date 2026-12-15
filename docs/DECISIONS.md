# Decisions and open items
v1.2. Status values: APPROVED (owner approved), PROPOSED (needs review). D1–D10 were approved on 15 December 2026 after the pre-development audit.

## Baseline (accepted from conversation)
React Vite + TypeScript instead of Next.js; FastAPI; Supabase; modular monolith; multi-tenant; official provider only; default MOCK, optional authorized test; phased launch; no debt collection or bypass.

## Decision records
| ID | Status | Decision | Reason | Consequence | Built in |
|---|---|---|---|---|---|
| D1 | APPROVED | macOS with Docker is the development environment. Supabase CLI runs the Supabase stack; Docker Compose runs the API and web app | The CLI already maintains Supabase's containers; copying them into Compose would create a second version to maintain | `make up` starts both. Other environments only run checks that need no database | Sprint 0 |
| D2 | APPROVED | Roles `app_owner` (no login, owns schema), `app_migrator` (login, migrations), `app_api` (login, runtime), `app_bootstrap` (no login, owns three narrow functions). FORCE RLS; none has BYPASSRLS | Unset context must mean deny, yet workspace listing, creation and invitation acceptance happen before a tenant is selected | `app_bootstrap` owns `member_role`, `create_workspace` and `accept_invitation`. The runtime role cannot insert tenants or memberships directly | Sprint 0 |
| D3 | APPROVED | `workspace_invitations` table; accepted in-app by the confirmed, invited email; no email sent; last owner protected | The seed could not represent an invitee without an account | Email confirmation must stay enabled in every environment | Sprint 0 |
| D4 | APPROVED | `X-Workspace-ID` must equal the path ID on `/workspaces/{id}` (400); non-member 404; wrong role 403 | Two tenant identifiers in one request were ambiguous; 404 avoids confirming that a workspace exists | Applied by one shared guard | Sprint 0 |
| D5 | APPROVED | ES256 access tokens verified through JWKS only; shared-secret tokens rejected | One verification path; no signing secret in the API | Hosted projects must use an asymmetric signing key | Sprint 0 |
| D6 | APPROVED | Contact phone nullable; `contact_identities` holds provider identifiers | Meta omits the phone number for some users with usernames and sends a business-scoped user ID | An opt-out can be stored without a phone number. The ID changes when a user changes number, so it is not a primary key | Sprint 1–2 |
| D7 | APPROVED | Rates `numeric(18,6)`; budget balances in minor units, rounded up, on a locked row; settlement on delivery; inbox replies checked against budget | Meta charges per delivered message and, since 1 October 2026, for service messages above a monthly free tier | UNKNOWN keeps its reservation until resolved or reviewed | Sprint 3 |
| D8 | APPROVED | A `message_attempts` row is committed before every provider call; one outbound campaign message per campaign and contact | A crash must be distinguishable from "not sent yet"; a reopened campaign must not send twice | Expired lease with an attempt becomes UNKNOWN; without one it may be retried | Sprint 3 |
| D9 | APPROVED | PostgreSQL outbox worker first; Redis and Celery deferred until measured need | The outbox is already the durable queue, and Sprints 1–2 need background work before Sprint 3 | `REDIS_URL` removed from configuration until then | Sprint 1 |
| D10 | APPROVED | Viewer sees aggregates only; Operator may record opt-outs, not grants or imports; one template-sync endpoint; provider test credentials are server-only | The documents contradicted each other | See the SECURITY matrix and contract v1.2 | Per sprint |
| D11 | APPROVED | Two narrow functions owned by `app_bootstrap` are added for Sprint 1: `claim_outbox_jobs` (the worker finds due jobs across tenants) and `ingest_webhook` (route by `phone_number_id`, deduplicate, store the event and its outbox job, or quarantine an unknown route). `webhook_quarantine` is written only through `ingest_webhook`; no runtime role can read it | A webhook names a phone number ID, not a tenant, and unset context means deny. The documents named an "operations role" that does not exist | Five bootstrap functions in total. The signature is checked before the function is called | Sprint 1 |
| D12 | APPROVED | The single authorized test send is a server command (`make send-test`), not an API endpoint. It runs only in META_TEST, only to a number in `META_TEST_RECIPIENT_ALLOWLIST`, and each run needs the owner's explicit approval. It writes the message and its attempt before the call like any other send | The roadmap required a test send but the contract has no endpoint for one | No contract change. Tenants cannot trigger provider calls to arbitrary numbers | Sprint 1 |
| D13 | APPROVED (provisional list) | Inbound opt-out words: `STOP` and `BERHENTI`, matched when they are the whole message, ignoring case and surrounding spaces. The opt-out is recorded before any other processing | UAT-034 is in Sprint 1, while the PRD left the list for confirmation before Sprint 2 | Revisit the list with the owner before Sprint 2; changing it needs no schema change | Sprint 1 |
| D14 | APPROVED | Business-scoped user IDs (BSUID) are stored in `contact_identities` as `PROVIDER_USER_ID`. The `user_changed_number` and `user_changed_user_id` system events link the new BSUID to the contact that held `previous_user_id`. Sends use the phone number when known, else the BSUID in `recipient` | Meta's 5 November 2026 documentation: a BSUID is scoped to a business portfolio and is regenerated when the user changes number; the phone number may be absent for users with usernames | An identity can go stale; a contact may need manual merging when no linking event arrives | Sprint 1 |
| D15 | APPROVED | `account_credentials` is not created in Sprint 1. META_TEST credentials are server configuration (D10). Sprint 1 also adds a minimal Integrations page (list, connect, validate, disconnect, status) | `AccountInput` carries no token, so the table would stay empty | Create the table with encryption when tenant credentials are approved | Sprint 1 |
| D16 | APPROVED (merged with #10) | Webhook intake details: (a) the endpoint answers 400 to a correctly signed body that is not a WhatsApp Business Account object, and stores nothing; the contract gains that response. (b) Bodies above 1 MiB get 413. (c) Suppressed identifiers are stored as HMAC-SHA256 under the server secret `SUPPRESSION_HASH_KEY`, generated by `make setup`; the worker refuses to start without it. (d) Only `messages` change fields (messages and statuses) are stored. `account_update` names a WABA, not a phone number ID, so routing it needs a change to `ingest_webhook` (a migration) and is deferred | The contract listed no response for a signed but invalid body; the ERD names a keyed hash without naming the key; `ingest_webhook` routes by phone number ID only | Restriction notices from Meta are not received until (d) is resolved; validation still detects them. Rotating the hash key orphans existing suppressions | Sprint 1 |
| D17 | PROPOSED (validation PR; merging approves it) | META_TEST validation follows `health_status.can_send_message`: AVAILABLE and LIMITED give CONNECTED, BLOCKED gives RESTRICTED, anything else gives ERROR. Entity types and error codes are kept in the validation job's `last_error`, without IDs or provider text | The first real send was accepted but not received while Meta reported the WABA blocked; reading the number alone showed CONNECTED | A block on business-initiated messages also stops replies from us. The state is as fresh as the last validation. Showing the codes in the UI needs a contract change | Sprint 1 |

## Implementation notes
- `profiles.user_id` holds the Supabase Auth user ID without a physical foreign key: the `auth` schema belongs to Supabase, and account deletion must not be blocked by or cascade into business history.
- Profiles are created on the user's first API request, not by a trigger on Supabase tables.
- Roles are server-wide and need passwords, so a bootstrap script creates them, not Alembic.
- RLS protects against application mistakes. It does not stop SQL injection, because the application itself sets the context.
- A caller can own at most five workspaces (429 above that). General request rate limiting is still open and is a production gate.

## Design proposals kept from v1.1 (PROPOSED)
- Polling inbox rather than WebSocket; cursor pagination; standard errors; idempotency on writes that enqueue or commit.
- Owner/Admin approves budget; Operator runs only preapproved campaigns. Immutable preview; explicit purpose and consent.
- Retention targets and the 10 MiB file cap are not owner-approved operational policies yet.

## Contract additions needed before later sprints
Not designed yet. Each needs a reviewed contract change in its sprint plan.

| Sprint | Addition |
|---|---|
| 2 | Read one contact; edit and delete groups, list their members; consent history and per-purpose consent; contact filters (tag, group, consent, status); list imports; import "processing" state; revision check on contact edits |
| 3 | Contact reference in campaign results; campaign filters; read frequency caps and quiet hours; define the wizard steps |
| 4 | Read one conversation; list notes; budget-exceeded error on replies |
| 5 | Automation run history; tasks; export and deletion status |

## Open questions / release blockers
- Product name, branding, real target segment, commercial price, payment gateway, provider billing responsibility, account onboarding and app review eligibility.
- Supported Graph API version, exact provider error/status mapping and effective rate card, verified at integration time. Whether utility templates inside an open service window are still free is unverified: sources conflict.
- Meta's 5 November 2026 identity update was reviewed on 15 December 2026 (D14). BSUID-targeted sends are supported from July 2026; authentication templates still require a phone number.
- Retention of raw webhook payloads and quarantined events (proposed 30 days) is not owner-approved yet.
- Hosted Supabase PostgreSQL version, signing-key mode and pool setup. Local development uses PostgreSQL 17, the CLI default.
- Retention and data residency with counsel/owner; frequency limits and business hours by use case; deployment host, email provider, budget and observability service.
