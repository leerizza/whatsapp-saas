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
- Meta's identity documentation has a 5 November 2026 update that was not reviewed; read it before Sprint 1.
- Hosted Supabase PostgreSQL version, signing-key mode and pool setup. Local development uses PostgreSQL 17, the CLI default.
- Retention and data residency with counsel/owner; frequency limits and business hours by use case; deployment host, email provider, budget and observability service.
