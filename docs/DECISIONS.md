# Decisions and open items
## Accepted from conversation
React Vite + TypeScript instead of Next.js; FastAPI; Supabase; modular monolith; multi-tenant; official provider only; default MOCK, optional authorized test; phased launch; no debt collection or bypass.

## Design proposals in v1.1 (review before coding)
- Single FastAPI data access path; private application schema and DB RLS with scoped roles, Alembic sole application migration history.
- Redis/Celery deferred to Sprint 3, DB outbox durable; polling inbox first rather than WebSocket.
- Owner/admin approves budget, operator runs only preapproved campaign. Use `X-Workspace-ID`, cursor pagination, standard errors, idempotency on writes that enqueue or commit.
- Immutable preview, unknown state without blind resend, integer monetary minor units, explicit purpose and consent, retention targets, 10 MiB file cap. These are design choices not user-approved operational policies yet.
- Original v1.0 PRD consolidated into traceable FR IDs; all functional areas retained, but detail reorganized. Contract covers PoC/MVP routes; Phase 2 billing/embedded signup not yet specified. ERD is logical design, not executable DDL. Automation requires approved templates, no arbitrary scripts.

## Open questions / release blockers
- Product name, branding, real target segment, commercial price, payment gateway, provider billing responsibility, account onboarding and app review eligibility.
- Supported Graph API version, exact provider error/status mapping and effective rate card verified at integration time. No static rate supplied.
- Supabase project signing-key mode and connection pool setup; check latest changelog and installed CLI docs before implementation. Changelog markdown endpoint inaccessible during drafting; HTML fallback available but cached. Do not treat this as exhaustive version audit.
- Confirm DB role/RLS bootstrap design with disposable DB tests before enabling access; retention and data residency with counsel/owner; frequency limits/business hours by eligible use case; deployment host, budget and observability service.
- No actual code, DB, live integration, UI or UAT has been implemented or executed. Static checks do not prove API behavior.
