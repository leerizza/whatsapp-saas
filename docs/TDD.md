# Technical Design Document
v1.1 • architecture baseline

## 1. Components and ownership
```mermaid
flowchart TD
  UI[React Vite SPA] -->|Bearer JWT / REST| API[FastAPI modular monolith]
  UI -->|Auth only| AUTH[Supabase Auth]
  API -->|Scoped SQL transactions| DB[(Supabase PostgreSQL)]
  API --> ST[(Private Storage)]
  API --> DB
  DB --> RELAY[Outbox relay / scheduler]
  RELAY --> Q[Redis broker]
  Q --> W[Celery worker]
  W --> DB
  W --> P{Server-selected provider}
  P --> MOCK[Mock local]
  P --> TEST[Meta official test]
  META[Meta webhook] --> API
```
Frontend: React, Vite, TypeScript strict, React Router, Tailwind, shadcn/ui, TanStack Query, Zustand for UI-only state, ECharts. Backend: FastAPI, Pydantic, SQLAlchemy, Alembic, HTTPX, Polars/openpyxl. Pytest, Vitest, Playwright; Docker and GitHub Actions. Pin compatible versions at implementation time; no assumed Graph API version. Redis/Celery deferred until Sprint 3; PostgreSQL outbox is durable source, Redis is transport only.

## 2. Repository modules
`frontend/src/{app,features,components,layouts,lib,types}`; features auth/workspaces/contacts/templates/campaigns/inbox/reports/integrations/settings. `backend/app/{api,core,db,models,schemas,repositories,services,integrations,workers}` plus `alembic/`, `tests/`. API routes under `/api/v1`; public provider webhook at `/webhooks/whatsapp`; health endpoints `/health/live`, `/health/ready`. Do not generate production infrastructure in Sprint 0.

## 3. Tenant and authentication
Browser uses Supabase Auth only; business data via API. Verify access JWT signature, expiry, issuer, audience and subject; use project JWKS for asymmetric signing, Auth verification endpoint for legacy configurations, fail closed. Resolve active tenant membership from DB each request. User-supplied `X-Workspace-ID` selects context, not authorization. Scoped runtime DB roles, no BYPASSRLS, no table ownership, no postgres superuser. Application schema `app` not exposed through Data API; enforce RLS with transaction-local validated tenant/user context and membership checks; reset context at transaction end. Runtime role cannot change RLS or schema. Worker resolves tenant from trusted persisted job, then applies scope. Global routing and membership bootstrap use narrow restricted access paths; separate admin/migration roles. See SECURITY for test design. Alembic sole application schema migration history; Supabase platform/auth schema managed separately.

## 4. Import and reconciliation
Private file upload (10 MiB proposed initial limit, 10k rows target), validate extension/content, cap decompression, no formulas/macros execution, preserve raw source row reference. Map worksheet columns and validate E.164; do not invent country code if ambiguous (default region explicit). Preview report is immutable version bound to file hash + mapping + matching policy. Commit requires preview version and idempotency key; reject stale preview. Transactional upsert by tenant + normalized phone; external_reference unique when present. Conflicts go to review, never overwrite consent. Import records independent of consent. Reconcile selected matching key; missing rows flagged only. Retention cleanup after policy window.

## 5. Messaging adapter contract
Internal adapter operations: validate_account, list_templates, submit_template, send_template, send_text (eligible conversation only), normalize_webhook. Result types: accepted(provider_message_id), rejected(reason, retryable), unknown(reason). Adapter must not leak raw secrets. MOCK produces deterministic fake IDs, synthetic status events and configured errors; no external network. META_TEST uses approved test resources and explicit recipient allowlist, server-controlled credentials; never imports real customer lists. Production implementation not enabled. Graph API version configured after verification against official docs; provider statuses/error codes mapped explicitly, unknown defaults fail closed. Do not assert fixed limits.

## 6. Campaign orchestration
1. Draft references account, immutable template version, purpose (APPOINTMENT, ORDER_UPDATE, CUSTOMER_CARE, CONSENTED_MARKETING), group IDs and mapping. Preview resolves deduplicated contacts, consent, validation errors and estimated cost.
2. Confirm creates immutable recipients snapshot and fingerprint; edits invalidate READY version and require fresh preview. Schedule UTC; display workspace timezone. Start requires READY/SCHEDULED due time and matching preview revision. Launch transaction creates recipient intents/outbox records; one logical outbound message per campaign recipient. API returns 202, not a delivery guarantee.
3. Scheduler claims due work transactionally (`FOR UPDATE SKIP LOCKED` or equivalent); relay publishes outbox IDs; at-least-once broker delivery. Worker rechecks campaign state, account, consent, purpose, template, limits, budget and mode using fresh records immediately before dispatch. Reserve budget atomically; dispatch lease stored durably. Never hold DB transaction over provider call. There is an unavoidable race for an already in-flight send; document it and do not promise recall.
4. Provider acceptance stores provider ID, releases/settles reservation as appropriate; provider status arrives later. Definite transient pre-acceptance errors only: capped retries with exponential backoff/jitter and provider retry guidance. Policy/permission/opt-out/permanent errors terminal. Timeout or crash after send intent may be UNKNOWN; do not auto-resend. Reconcile through trustworthy provider evidence or manual review. No exactly-once promise across external network.
5. Pause stops new claims and preflight rejects queued work; resume only eligible pending work after fresh checks. Cancel marks remaining unsent work CANCELLED; in-flight/accepted outcomes tracked. Account restriction pauses affected campaigns and blocks all dispatch, no automatic account substitution. Completion with UNKNOWN or FAILED becomes COMPLETED_WITH_ERRORS; terminal state not overwritten by late events except derived aggregates updated.

## 7. State machines
Campaign DRAFT→VALIDATING→READY→SCHEDULED/RUNNING→COMPLETED or COMPLETED_WITH_ERRORS; validation failure returns DRAFT with errors; infrastructure terminal failure FAILED; RUNNING/SCHEDULED→PAUSED→RUNNING (if due, else SCHEDULED); DRAFT/READY/SCHEDULED/RUNNING/PAUSED→CANCELLED. Invalid transition 409. READY can be edited only by reverting to DRAFT.
Message PENDING→QUEUED→ACCEPTED→SENT→DELIVERED→READ (events may skip intermediate states). FAILED/SKIPPED/CANCELLED only where evidence supports; UNKNOWN if ambiguous. READ implies delivery in aggregate, not fabricated timestamps. Out-of-order events stored append-only and reducer avoids regressions; late success can resolve UNKNOWN. Distinguish business skip from provider failure. Incoming messages use direction INBOUND, receive timestamp and provider ID; do not count as outbound.

## 8. Webhooks and inbox
GET verification compares server token and returns challenge plain text. POST validates raw-body HMAC SHA-256 signature with app secret (constant-time), rejects oversized/invalid request. Map WABA/phone ID to unique configured account; quarantine unknown route without exposing data. Store durable event before 200; on DB failure return retryable server error. Deduplicate normalized events by provider account + canonical event key (provider ID, type, timestamp and stable payload fingerprint as applicable). Process async; preserve raw payload privately for limited retention. Inbound reply updates last inbound timestamp for account+contact; 24-hour window calculated from actual latest inbound event and provider rules, not outbound time. Free text rejected outside window; approved permitted templates only. Inbox polling via TanStack Query initially; WebSocket deferred.

## 9. Cost and reporting
All money integer minor units with currency; pricing effective intervals by destination/category and currency, no overlapping effective rows. Quote captures rate version, expiry, upper estimate, recipient count. Budget reserve atomically against campaign and workspace period; if unknown rate or stale quote block live send; mock uses labeled synthetic tariffs. Actual provider charge imported when available; unknown is null, never zero. Currency conversion not automatic. Counts: eligible snapshot, accepted unique outbound, delivered-or-read unique, read unique, failed unique, skipped, unknown, unique inbound responders linked by defined campaign attribution window. Delivery rate delivered/accepted; read rate read/delivered; reply rate attributed unique responders/unique delivered recipients; failure rate failed/attempted; denominator zero => null. Report as-of date and attribution rule. No inferred revenue without verified order data.

## 10. Operations
Structured logs with correlation IDs, metrics for queue age, outbox backlog, webhook errors, UNKNOWN count, budget and account restriction. Health live checks process, readiness checks DB and broker only when required. Secrets server-side; private storage; env separation local/staging/prod. Local mock offline; CI no live credentials, disposable DB and fake clock. Dead-letter inspection, replay normalized webhooks idempotently, never replay ambiguous send. Backups and restore drill on disposable environment. Production release gated by SECURITY. Rate limits and commercial infrastructure sizing determined after benchmark.
