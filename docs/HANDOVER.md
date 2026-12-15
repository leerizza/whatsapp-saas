# Handover: Sprint 0 on macOS
15 December 2026. Branch `feat/sprint-0-foundation`, local commits only, nothing pushed.

**Status: IN_PROGRESS.** The code is written. No part of it has run against a real database, Supabase, Docker or a browser. Sprint 0 is complete only when every "Required" row below passes on macOS and the owner has reviewed it.

## 1. Completed tasks
- Audit findings resolved in all documents; decisions D1–D10 recorded; contract v1.2.0 passes the OpenAPI validator.
- Backend: safe-mode startup check, ES256 token verification, standard errors, structured logs, health, profile, workspaces, members, invitations, idempotent invites, audit entries.
- Database: role script, first migration with six tables, forced RLS, three bootstrap functions, last-owner guard.
- Frontend: sign-in, registration, password reset, workspaces, members, invitations, settings, simulation banner, light and dark themes, Indonesian text.
- Environment: Supabase configuration, Compose, Dockerfiles, Make commands, CI workflow.
- Tests: 38 backend and 8 frontend unit tests pass. 31 integration and 3 browser tests are written but not run.

## 2. Remaining tasks
| Order | Task | Command | State |
|---|---|---|---|
| 1 | Stack starts; tokens use ES256 | `make setup && make up` | Required, NOT_RUN |
| 2 | Migrations, RLS, real login, simultaneous requests | `make test-integration` | Required, NOT_RUN |
| 3 | Browser tests | `make e2e` | Required, NOT_RUN |
| 4 | Secret scan and audit through the documented command | `make scan` | Required, NOT_RUN |
| 5 | Record results in `PROGRESS.md`, owner review | | Open |
| 6 | Push and run CI | needs separate approval | Open |

Do not start Sprint 1 before this table is finished.

## 3. Architecture decisions
D1–D10 are in `DECISIONS.md`. Most relevant here: Supabase CLI plus Compose (D1), database roles (D2), invitations without email (D3), header and status rules (D4), ES256 only (D5). Redis and Celery are deferred (D9).

Choices made during implementation:
- The repository layer uses SQLAlchemy Core with explicit SQL rather than ORM models, so queries and RLS policies can be reviewed side by side. There is no `models` package.
- UI components are small accessible native elements. shadcn/ui is not installed yet; add it when Sprint 2 needs dialogs and data tables.
- Zustand, ECharts, Polars and openpyxl are not installed because nothing in Sprint 0 uses them.
- `eslint-plugin-jsx-a11y` does not support ESLint 10; accessibility is checked with axe in component and browser tests.

## 4. Dependency requirements
- Machine: see `ENVIRONMENT_SETUP.md`. Exact packages: `backend/uv.lock` and `frontend/package-lock.json`; both include macOS arm64 builds.
- TypeScript stays on 5.9.3 until `openapi-typescript` supports a later major version.
- Known notice: FastAPI's test client warns that `httpx` support is deprecated in favour of `httpx2`. Tests only.

## 5. Test results
See `PROGRESS.md` for commands and outcomes.

## 6. Known limitations
- RLS policies and SQL functions were checked for syntax only. Expect possible corrections on the first real run.
- The in-memory repository used by unit tests proves API rules, not isolation.
- No general request rate limiting; only a limit of five owned workspaces per user.
- Signing out ends the browser session, but an issued access token stays valid until it expires (one hour). Workspace access is still checked on every request.
- The frontend bundle is above Vite's 500 kB notice; split it when feature pages are added.
- The web Dockerfile is a development server. Production hosting is undecided.

## 7. Resume on macOS
The repository has no remote. On the current device, pack everything into one file and copy it to the Mac:
```
git bundle create whatsapp-saas.bundle --all
```
On the Mac:
```
git clone -b feat/sprint-0-foundation whatsapp-saas.bundle whatsapp-saas
cd whatsapp-saas
git branch main origin/main
git remote remove origin
git config user.name "YOUR NAME"
git config user.email "YOUR EMAIL"
make setup
make up
make check
make test
make test-integration
make e2e
make scan
```
Then start `claude` in the folder with: "Read CLAUDE.md and docs/HANDOVER.md. Finish the remaining Sprint 0 tasks, fix what fails, and record the results in docs/PROGRESS.md."
