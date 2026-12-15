# WhatsApp Campaign & Automation Platform
Development documentation package • v1.2 • 15 December 2026

This repository seed contains specifications, not a runnable application. Product name is a working title. React + Vite / FastAPI / Supabase PostgreSQL is fixed. Default mode: MOCK; no real messages or real customer data.

## Start with Claude Code
1. Extract this archive to a new directory; do not merge blindly into an existing repository.
2. Open a terminal in `whatsapp-saas/`. Initialize Git if needed (`git init`).
3. Run `claude` (install/authenticate Claude Code separately if required).
4. Paste the contents of `START_HERE.md`. Review its Sprint 0 plan before approving implementation.
5. After each sprint inspect diffs, run tests, and update `docs/PROGRESS.md`.

## Documents
| File | Purpose |
|---|---|
| CLAUDE.md | Standing engineering instructions |
| START_HERE.md | Initial agent prompt |
| docs/PRD.md | Product scope and requirements (consolidated from v1.0) |
| docs/TDD.md | Technical decisions, execution model |
| docs/ERD.md | Mermaid ERD and relational dictionary |
| docs/API_CONTRACT.yaml | OpenAPI 3.1 contract for PoC/MVP |
| docs/SECURITY.md | Security and compliance gates |
| docs/UI_UX_GUIDELINES.md | UI specification |
| docs/UAT_TEST_PLAN.md | Traceable acceptance cases |
| docs/ROADMAP.md | Delivery order and exit gates |
| docs/PROGRESS.md | Initial status, no implementation claimed |
| docs/DECISIONS.md | Decisions, limitations and open questions |
| docs/REFERENCES.md | Official technical reference links |
| .env.example | Placeholder configuration only |

`frontend/`, `backend/`, `infrastructure/`, `.github/workflows/` are empty placeholders. No cloud resource, database migration, credential or paid subscription is provisioned. Do not run production until release gates pass. Contract changes require review and synchronized documentation.
