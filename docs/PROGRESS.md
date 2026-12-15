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

## Sprint log template
Date / sprint / task IDs / changed files / test commands and exact outcomes / UAT IDs / known defects / blockers / decisions / next approved task. Mark PASS only with reproducible evidence; distinguish SKIPPED and BLOCKED. Update after each implementation session.
