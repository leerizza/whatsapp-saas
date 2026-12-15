# Delivery Roadmap
No time guarantee. Previous 96-hour estimate was a rough PoC hypothesis, not a commitment. Scope is sequenced by gates rather than dates.

| Sprint | Deliverables | Exit evidence |
|---|---|---|
| 0 Foundation | repo, SPA, API, local Supabase, roles/RLS, Auth, workspace, CI, config | health, login, unauthorized/tenant tests, migrations reversible in disposable DB |
| 1 Messaging core | provider interface, MOCK, META_TEST adapter behind server gate, webhook verify/dedup, account status, single authorized test | UAT-008/010/011/012/021; real test optional until credentials authorized; record blocker |
| 2 Contacts/templates | CRUD, consent, groups, import mapping/preview/commit, template version sync and approval | UAT-003–007; no real contacts |
| 3 Campaign engine | wizard, immutable audience, estimates, outbox, Redis/Celery, scheduler, pause/cancel, dispatch checks | UAT-008/009/013–017/023/024 |
| 4 Reporting/inbox | dashboard, status analytics, export, inbox, service-window rule | UAT-018/022/026 |
| 5 Automation/hardening | reconciliation, constrained automation, retention, security/load/restore and documentation | UAT-019/020/025/027/028; release review |
| Phase 2 commercial | eligible pilots, embedded signup if approved, billing, platform admin, production monitoring | policy/legal/security review, verified billing, owner approval, 1 paid pilot |

Priorities: Sprint 0–3 prove core PoC; Sprint 4–5 complete planned MVP/P1 features, not all needed to validate core. Phase 2 not authorized now. At each sprint: review plan → implement → run tests → inspect diff → update progress → human approval before next sprint. Never use real data to meet a test gate.
