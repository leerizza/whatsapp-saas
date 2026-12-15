# WhatsApp Campaign & Automation Platform
v1.2 • 15 December 2026 • working title

Multi-tenant web application for permitted WhatsApp business communication. React + Vite + TypeScript, FastAPI, Supabase. Default mode is MOCK: no real messages and no real customer data. Production sending is not available.

**Status:** Sprint 0 is in progress and awaits verification on macOS. See `docs/PROGRESS.md`.

## Start
Needs macOS with Docker. Follow `docs/ENVIRONMENT_SETUP.md`:
```
make setup
make up
make test-integration
```
Run `make` to list all commands.

## Structure
| Path | Content |
|---|---|
| `backend/` | FastAPI application, Alembic migrations, tests |
| `frontend/` | React application, component and browser tests |
| `supabase/` | Local Supabase configuration |
| `compose.yaml`, `Makefile`, `scripts/` | Local environment |
| `docs/` | Specifications and records |
| `CLAUDE.md` | Standing engineering instructions |

## Documents
| File | Purpose |
|---|---|
| docs/HANDOVER.md | Current state and next steps |
| docs/ENVIRONMENT_SETUP.md | macOS setup and commands |
| docs/PROGRESS.md | Actual results, including what was not run |
| docs/DECISIONS.md | Approved decisions and open questions |
| docs/PRD.md, docs/TDD.md, docs/ERD.md | Product, technical design, data model |
| docs/API_CONTRACT.yaml | OpenAPI 3.1 contract |
| docs/SECURITY.md | Security and compliance gates |
| docs/UI_UX_GUIDELINES.md | UI specification |
| docs/UAT_TEST_PLAN.md, docs/ROADMAP.md | Acceptance cases and delivery order |
| docs/REFERENCES.md | Official references |

Contract changes need review and synchronized documentation. Nothing is provisioned in any cloud.
