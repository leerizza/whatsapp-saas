# Development Progress
| Work | Status | Evidence |
|---|---|---|
| Documentation baseline v1.2 | Complete | Decisions D1–D10; OpenAPI validator PASS |
| Sprint 0 Foundation | **IN_PROGRESS**, awaiting macOS verification | Log below |
| Sprint 1–5 | NOT_STARTED | none |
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

### Not executed
| Check | Status | Reason |
|---|---|---|
| `make scan` locally | NOT_RUN | Covered by the CI `checks` job, which passed |
| GitHub Actions after these fixes | NOT_RUN | Not pushed yet |

### Changed files
`backend/alembic/versions/0001_foundation.py`, `frontend/e2e/foundation.spec.ts`, `docs/PROGRESS.md`.

## Sprint log template
Date / sprint / task IDs / changed files / test commands and exact outcomes / UAT IDs / known defects / blockers / decisions / next approved task. Mark PASS only with reproducible evidence; distinguish SKIPPED and BLOCKED. Update after each implementation session.
