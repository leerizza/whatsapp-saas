# Repository instructions
Read `docs/PRD.md`, `docs/TDD.md`, `docs/ERD.md`, `docs/API_CONTRACT.yaml`, `docs/SECURITY.md`, `docs/ROADMAP.md`, `docs/UAT_TEST_PLAN.md`, `docs/UI_UX_GUIDELINES.md`, `docs/DECISIONS.md` and `docs/PROGRESS.md` before planning. Consult `docs/REFERENCES.md` for provider documentation.

## Hard constraints
- React + Vite + TypeScript, FastAPI, Supabase PostgreSQL/Auth/Storage. No Next.js, microservices or replacement stack without approval.
- Build only the approved sprint. Present plan, changed paths, dependencies, migration strategy, acceptance tests and risks before implementation. Ask for approval for material scope/schema/contract changes, infrastructure spend, external sends and destructive commands.
- Development runs on macOS with Docker (see `docs/ENVIRONMENT_SETUP.md`). Elsewhere run only checks that need no database and record the rest as NOT_RUN; never adapt the architecture to a temporary machine.
- MOCK is the default; tests must not reach Meta or real recipients. META_TEST is server-controlled and limited to explicitly authorized test numbers. Production is disabled in this package. No prohibited debt collection, spam, unofficial API, restriction bypass, number rotation to evade enforcement or deliberate live restriction tests.
- Never request real customer lists for development. Never print secrets or commit `.env`. Use synthetic data. Never expose service keys or provider tokens to browser.
- Authorize every resource using verified JWT and live membership; tenant context is never trusted from client alone. Apply least privilege, RLS as defense in depth and composite tenant FKs. No privileged fallback when authorization fails.
- Persist outbound intent before network calls; unknown delivery outcomes must not be automatically resent. Respect consent, opt-out, account restrictions, budget and provider limits at dispatch time. Never classify acceptance as delivery.
- OpenAPI is the REST contract. ERD is the logical schema. PRD defines behavior. TDD and SECURITY set implementation constraints. Conflicts: stop and propose a documented correction; do not silently choose.

## Engineering workflow
- Inspect repo state; never overwrite user changes. Work on a feature branch when available. Keep changes narrow and reviewable.
- Pin resolved dependencies and commit lockfiles. No fabricated version numbers: verify compatibility at implementation time. Use one migration history (Alembic for application schema); do not edit applied migrations.
- Python: typed functions, Pydantic validation, SQLAlchemy transactions, domain services separate from adapters. Frontend: strict TypeScript, feature modules, generated contract types, TanStack Query for server state. Zustand only for UI state.
- Tests: unit, integration against disposable database, contract validation, and relevant Playwright flows. Use deterministic fake clock/provider. Fail CI on regression; do not skip failing tests silently.
- Update PROGRESS with actual commands/results, UAT IDs, unresolved risks, and changed files. A feature is complete only with evidence. Never claim live provider tests or deployment if not performed.
- No autonomous commits/pushes, production migrations, paid services or sending messages without explicit approval. No unrelated refactors.
