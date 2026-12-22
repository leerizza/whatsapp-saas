# Delivery Roadmap
No time guarantee. Previous 96-hour estimate was a rough PoC hypothesis, not a commitment. Scope is sequenced by gates rather than dates.

| Sprint | Deliverables | Exit evidence |
|---|---|---|
| 0 Foundation | repo, SPA, API, local Supabase, roles/RLS, Auth, workspace, CI, config | health, login, migrations reversible in disposable DB, UAT-001/002/029–033 and UAT-020 (Sprint 0 part), all on macOS with Docker |
| 1 Messaging core | PostgreSQL outbox worker, provider interface, contact identities, MOCK, META_TEST adapter behind server gate, webhook verify/dedup, account status, single authorized test | UAT-008a/010a/011/012/021/034; real test optional until credentials authorized; record blocker |
| 2 Contacts/templates | CRUD, consent, groups, import mapping/preview/commit, template version sync and approval | UAT-003–007/035; no real contacts |
| 2b UI foundation | design tokens (color, type, spacing, radius, shadow) per section 3 of `docs/roadmaps/WHATSAPP_SAAS_UI_UX_ROADMAP.md`, with D22 for the component pattern; app shell (sidebar, header, workspace switcher, MOCK banner); shared components (button, form field, data table with filters, status badge, dialog, empty/loading/error states); existing pages restyled: auth, workspaces, integrations, contacts, templates. No API, schema or behavior change | component and axe tests, Playwright at 360 px and desktop, before/after screenshots of each page, owner review of the result |
| 3 Campaign engine | wizard, immutable audience, estimates, budget balance, send attempts, scheduler (Redis/Celery only if measured need), pause/cancel, dispatch checks | UAT-008b/009/010b/013–017/023/024/036 |
| 4 Reporting/inbox | dashboard, status analytics, export, inbox, service-window rule | UAT-018/022/026 |
| 5 Automation/hardening | reconciliation, constrained automation, retention, security/load/restore and documentation | UAT-019/020/025/027/028; release review |
| Phase 2 commercial | eligible pilots, embedded signup if approved, billing, platform admin, production monitoring | policy/legal/security review, verified billing, owner approval, 1 paid pilot |

Priorities: Sprint 0–3 prove core PoC; Sprint 4–5 complete planned MVP/P1 features, not all needed to validate core. Phase 2 not authorized now. Sprint 2b (brief: `docs/roadmaps/WHATSAPP_SAAS_UI_UX_ROADMAP.md`, audit not started) was added by the owner on 18 December 2026 and runs after the contact import, before Sprint 3, so new campaign screens start from the shared components. At each sprint: review plan → implement → run tests → inspect diff → update progress → human approval before next sprint. Never use real data to meet a test gate.
