# Product Requirements Document
v1.2 • 15 December 2026 • Draft approved for planning, not production

## 1. Summary and evidence
A responsive Indonesian-first web application for permitted WhatsApp business communication: manage contacts, consent, templates, campaigns, inbox, reporting and operational workflows. Original customer discovery (one respondent) identified manual Excel, unclear delivery failures, manual reports and dissatisfaction with support. Respondent's debt-collection use case is explicitly excluded; interest is not proof of willingness to buy this revised product. Target legitimate uses include cleaning, repair services, retail, travel, education, appointment reminders and repeat orders with consent. No claim of validated market demand beyond initial interview.

## 2. Objectives and scope
Reduce administrative effort; show delivery states and costs accurately; isolate workspaces; support simulation and official test integration. API-first modular monolith; responsive web. MVP does not include unofficial APIs, QR session automation, spam, debt collection, account restriction bypass, cross-channel inbox, AI chatbot or autonomous onboarding. Commercial features are Phase 2. Priorities: P0 core, P1 extension, P2 commercial.

## 3. Personas and roles
Owner manages workspace/members/billing/integration; Admin manages contacts/templates/campaigns; Operator executes approved campaigns and handles inbox; Viewer reads aggregate reports only. Platform Super Admin manages service health, subscriptions and suspension, not customer conversations by default. Detailed permissions in SECURITY.

## 4. Requirements and acceptance criteria
| ID | Priority | Requirement | Acceptance / evidence |
|---|---|---|---|
| FR-01 | P0 | Supabase Auth registration, verification, login/logout, password reset and session; workspace invitation | Unauthorized denied; revoked membership blocks requests; invitation accepted only by the confirmed, invited email; UAT-001/002/029/032 |
| FR-02 | P0 | Workspace name/category/timezone/status/members/limits | Cross-tenant IDs denied; only owner manages members; last owner protected; UAT-002/030/031 |
| FR-03 | P0 | Manual official WABA and phone ID connection; encrypted credentials, validation, disconnect, template sync, account/webhook status | Secrets never returned; restricted account stops; UAT-010/020 |
| FR-04 | P0 | Contacts CRUD/archive, E.164 normalization, custom fields, groups/tags, search/filter/export, consent ledger and opt-out, including inbound opt-out words (STOP, BERHENTI; provisional per D13, confirm before Sprint 2); contacts without a visible phone number | Duplicate handling scoped to tenant; no implied consent; UAT-004/005/006/034/035 |
| FR-05 | P0 | XLSX/CSV upload, worksheet/column mapping, preview, row errors, confirm import and report | 700 dummy rows; invalid rows isolated; idempotent commit; UAT-003/004/005 |
| FR-06 | P1 | Compare dataset snapshots by phone or external reference; preview new/updated/unchanged/missing/conflict; confirmed changes only | Missing record not auto-deleted; UAT-019 |
| FR-07 | P0 | Template draft/create/submit/sync, category/language, variables, preview/archive/versioning | Only active approved versions for live sends; UAT-007 |
| FR-08 | P0 | Campaign wizard: name, account, audience, template, variables, preview, validation, estimate, schedule, start/pause/resume/cancel, history/export | Invalid or disallowed inputs prevented; snapshot version retained; UAT-006/007/013/014/015 |
| FR-09 | P0 | Async execution, durable outbox, budget guard, idempotency, error classification, provider throttling, status tracking | No external send in MOCK; no blind resend on unknown; UAT-008/036/009/010/011/016/017 |
| FR-10 | P1 | Inbox conversation list, unread, search, profile, history, assignment, notes/tags, resolve, template reply, window indicator | Free-form only within eligible window; no personal WA history import; UAT-022 |
| FR-11 | P1 | Triggers: new/updated contact, reply. Booking, appointment and order triggers are deferred until a data source for them is specified. Conditions: tags/status/consent/custom fields/time/prior campaign. Actions: permitted message, tag/status, task/notification/report | Validate before dispatch; no recursion, opt-out respected, frequency and budget limits; UAT-027 |
| FR-12 | P0 | Dashboard contacts/eligible/active campaigns, status counts, replies, estimates/recorded costs; delivery/read/reply/failure rate; failure, import, usage, operator and growth reports; CSV/XLSX | Explicit denominator and period; delivery distinct from accepted; UAT-018 |
| FR-13 | P0 | Versioned provider rates, estimate, actual billing when available, spending limits and alerts | No fixed rates in code; missing tariff blocks live launch; estimated ≠ billed; UAT-015 |
| FR-14 | P2 | Trial, monthly plans, upgrade/downgrade/expiry, invoices and payment history | Entitlements backend-enforced; verified payment webhook; no live billing in MVP |
| FR-15 | P2 | Platform monitoring: tenants/users, subscriptions/MRR, usage, account status, failed jobs, support, suspension, audit | No unrestricted reading of content |
| FR-16 | P0 | MOCK and authorized META_TEST modes; simulate rejection, timeout, HTTP 429, restriction, delivery events and costs | MOCK never calls network; unsafe modes refuse to start; actual test resources only; UAT-008/021/033 |
| FR-17 | P0 | Data retention, deletion workflow, audit logs and tenant-scoped exports | Access and deletion tested; UAT-018/020/025 |

## 5. Main user journey
Login → workspace → connect account (or mock) → import preview → confirm contacts → record consent → select approved template → select audience → map variables → preview/validate → estimate → confirm budget → schedule/start → track outcomes → inbox/report. A campaign may be paused or cancel pending work; accepted provider messages cannot be recalled.

## 6. Statuses
See TDD for transitions. Campaign: DRAFT, VALIDATING, READY, SCHEDULED, RUNNING, PAUSED, CANCELLED, FAILED, COMPLETED, COMPLETED_WITH_ERRORS. Message: PENDING, QUEUED, ACCEPTED, SENT, DELIVERED, READ, FAILED, SKIPPED, CANCELLED, UNKNOWN. Account: PENDING, CONNECTED, DISCONNECTED, RESTRICTED, ERROR. Template: DRAFT, PENDING, APPROVED, REJECTED, PAUSED, DISABLED, ARCHIVED. All status labels are internal normalized values, not a promise of identical provider enums.

## 7. Product UI
Sidebar: Overview, Contacts, Campaigns, Templates, Inbox, Automation, Reports, Usage & Billing, Integrations, Settings. Light/dark; clear states and keyboard accessibility; no decorative AI-style UI. Phase gates determine visible routes.

## 8. Nonfunctional targets (unmeasured)
CRUD P95 <500ms; dashboard <3s; 10,000-row import <60s; 10,000 synthetic campaign capacity; zero cross-tenant access; durable webhook ingestion before ack; target 99.5% availability after release; RPO 24h/RTO 4h after backup validation; WCAG 2.2 AA target. Record hardware, dataset and network when benchmarking; provider throughput not guaranteed.

## 9. Commercial hypotheses (not approved prices)
Sandbox free; Starter Rp99k, Professional Rp199k, Business Rp299k per month, provider messaging costs separate. Billing postponed. At least 3 eligible beta users, 1 paid pilot, measured admin-time improvement before expansion. No promised anti-ban capability.

## 10. Release criteria
FR-01–05, 07–09, 12–13, 16–17 core complete; critical UAT pass; mock 700 contacts and authorized test send evidence; no duplicates or tenant leak in tests; consent and restrictions enforced; no critical security issue. P1/P2 planned separately. See ROADMAP, SECURITY and UAT_TEST_PLAN. All production activation requires explicit authorization and provider eligibility.
