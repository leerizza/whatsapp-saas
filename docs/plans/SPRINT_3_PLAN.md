# Sprint 3 plan: campaign engine

Status: **APPROVED**, 23 December 2026 (owner: "setuju semua rekomendasi, lanjut bangun 3.1").
D27 to D31 are recorded in `DECISIONS.md`. Slice 3.1 is merged (PR #36). Slice 3.2 is built on branch
`feat/sprint-3-dispatch`; how it keeps this plan, and where it differs, is D32 (proposed).

Sprint 3 in `ROADMAP.md`: wizard, immutable audience, estimates, budget balance, send attempts,
scheduler (Redis/Celery only if measured need), pause/cancel, dispatch checks. Exit evidence:
UAT-008b, 009, 010b, 013, 014, 015, 016, 017, 023, 024 and 036, all in MOCK with synthetic data.
Specification sources: PRD FR-08, FR-09 and FR-13; TDD sections 6 and 7; ERD; SECURITY; the
contract's 13 campaign operations (already present, unimplemented); and sections 5, 6 and 9 of
`docs/roadmaps/WHATSAPP_SAAS_UI_UX_ROADMAP.md`.

## 1. What exists and what is missing

| Exists | Missing |
|---|---|
| Outbox worker with leases, backoff, `message_attempts` committed before the call, UNKNOWN on an expired lease with an attempt (D8) | `campaigns`, `campaign_groups`, `campaign_quotes`, `campaign_recipients` tables |
| `messages`, `message_attempts`, `message_events`, status webhooks that append events without regression | Campaign columns on `messages` (`campaign_id`, `campaign_recipient_id`) and their partial unique indexes |
| MOCK and META_TEST adapters, `send_template`, D17 health check, allowlist | `pricing_rates`, `workspace_limits`, `usage_records`: budget, quote and reservation |
| Contacts, groups, consent ledger with a purpose per grant, suppressions by keyed hash | Purpose-aware consent at dispatch: the worker's `_has_consent` reads the latest event of any purpose. A campaign needs consent for **its** purpose (or ALL) |
| Approved template versions (D20) | A server-side renderer for one recipient, so the preview equals what is sent |
| The contract's campaign operations and schemas | Their implementation, the scheduler, the frontend |

## 2. Decisions needed from the owner

These are listed in `DECISIONS.md` as open or are new. Each has a recommendation; slices 3.1–3.3
need only D27–D30, the approval question (D31) can wait until slice 3.4.

| # | Question | Recommendation |
|---|---|---|
| D27 | **Frequency cap and quiet hours** (UAT-036). `DECISIONS.md` lists "frequency limits and business hours by use case" as open. | Per workspace, in `workspace_limits`: quiet hours default 21:00–08:00 in the workspace timezone, during which sends are **deferred** to the next allowed time, not skipped. Frequency cap default: at most **1 campaign message per contact per 24 hours** across campaigns; a contact over the cap is **skipped** with reason `FREQUENCY_CAP`. The owner can change both in Pengaturan. |
| D28 | **Budget limit when none is set.** TDD requires reserving against the campaign budget and the workspace period. | Start is refused with 422 `BUDGET_LIMIT_MISSING` until the owner sets a monthly limit (`PUT /usage/limits`, owner only, already in the contract). MOCK uses a labelled synthetic tariff (`mode = MOCK`, as TDD section 7 says), so every reservation is real arithmetic but on synthetic money, marked "simulasi" in the UI. A live (META_TEST) launch without a rate for the destination and category stays refused. |
| D29 | **Purpose and template category.** Not written down anywhere. | APPOINTMENT, ORDER_UPDATE and CUSTOMER_CARE need a UTILITY template; CONSENTED_MARKETING needs a MARKETING template. Validation refuses other pairs with 422 `PURPOSE_CATEGORY_MISMATCH`. Consent is checked for the campaign's purpose: a grant of that purpose or of ALL, not revoked later. |
| D30 | **Contract additions for Sprint 3** (`DECISIONS.md` "Contract additions needed", row 3). | Contract v1.5.0, all additive: (a) `POST /campaigns/{id}/render` with a `contact_id`, returning the server-rendered components for that recipient and the missing variables, so the preview uses the one renderer; (b) exclusion reasons as a fixed enum (`INVALID_NUMBER`, `DUPLICATE`, `OPTED_OUT`, `NO_CONSENT_FOR_PURPOSE`, `FREQUENCY_CAP`, `ARCHIVED`) with counts; (c) list filters `status` and `q` on `list_campaigns`; (d) `contact_id` and the contact's name in `campaign_results` items (contact reference); (e) read the workspace's frequency cap and quiet hours. |
| D31 | **Campaign approval** (maker-checker, roadmap section 6). Two open choices: whether to add it in Sprint 3 at all, and as a new state `PENDING_APPROVAL` or as a separate `approval_status` field. | Defer to slice 3.4, after the engine works. When built: the **separate field** (`approval_status`: NOT_REQUIRED, PENDING, APPROVED, REJECTED), because it leaves the approved state machine untouched; off by default; the approver cannot be the maker of that revision. Today's rule stays: only Owner/Admin may `confirm`, which already freezes scope and budget. |
| — | **Test message in the page** (roadmap section 5). Conflicts with D12. | Not in Sprint 3. `make send-test` stays the only real send. |

## 3. Slices

Each slice is its own branch, PR and owner review. The order follows the dependency.

### 3.1 Campaign drafts, audience snapshot and preview (API only)
- Migration `0007_campaigns`: `campaigns`, `campaign_groups`, `campaign_quotes`, `campaign_recipients`, `pricing_rates` (global; overlapping effective intervals refused by a trigger, because the migration role cannot install `btree_gist` for an exclusion constraint), `workspace_limits`, `usage_records`; `messages.campaign_id` and `campaign_recipient_id` with the ERD's partial unique indexes; composite tenant FKs; RLS like the existing tables (Owner/Admin/Operator read and write drafts, Owner/Admin write the frozen recipients). The launch outbox kind arrives with slice 3.2.
- Seed: a MOCK synthetic tariff, labelled, never `mode = META_TEST`.
- Endpoints: create, list (with filters), get, update (only DRAFT; READY/SCHEDULED need `reopen` first, refused once any message intent exists), validate, render, confirm, reopen, `GET` and `PUT /usage/limits`.
- `validate` (synchronous for ≤10 000 recipients, measured; moved to the worker only if it is slow) resolves the groups into recipients, normalises and de-duplicates, applies suppressions, purpose consent, archived contacts and the frequency cap, renders a sample, takes a quote, and stores `preview_hash` = hash(revision, sorted recipient ids, template version, mapping, quote). `confirm` requires the same revision, hash and an unexpired quote, freezes `campaign_recipients` for that revision, and moves to READY. Any material edit bumps the revision and makes the hash stale (UAT-023).

### 3.2 Launch and dispatch (API and worker)
- `start`, `schedule`, `pause`, `resume`, `cancel`, `results`.
- Launch: one transaction creates one `messages` row per eligible recipient (unique per campaign and contact) and one `SEND_MESSAGE` outbox job each; 202, never a delivery claim.
- Scheduler: the worker claims due SCHEDULED campaigns with `FOR UPDATE SKIP LOCKED`; no Redis or Celery.
- Dispatch preflight, on fresh rows immediately before the attempt: campaign state (PAUSED/CANCELLED stop it), account CONNECTED and same mode, template version still APPROVED, purpose consent, suppression, frequency cap, quiet hours (defer), then an **atomic budget reservation** that locks the `workspace_limits` row and checks the campaign budget (UAT-015), then the attempt row, then the provider call outside any transaction.
- Outcomes: acceptance keeps the reservation; definite failure releases it; UNKNOWN keeps it and is never resent (UAT-016). 429 and transient errors: capped backoff with jitter, honouring the provider's retry hint; policy and permanent errors are terminal (UAT-009).
- Account restricted mid-campaign: pause every RUNNING campaign on that account and stop dispatch (UAT-010b).
- Completion: COMPLETED, or COMPLETED_WITH_ERRORS when any message is FAILED or UNKNOWN; late status events update aggregates, never the terminal state (UAT-017).
- The MOCK adapter gains scripted outcomes (429 then accept, timeout, reject) driven by a fake clock in tests; nothing leaves the machine (UAT-008b, 700 recipients).

### 3.3 Campaign pages (frontend)
Slices 3.1 (PR #36) and 3.2 (PR #37) are merged. 3.3 is built on `feat/sprint-3-pages`; see PROGRESS.

- Navigation: Kampanye appears (roadmap section 4).
- `/campaigns`: list with status filter.
- Wizard, one URL per step, saving the server draft on each step: Informasi, Penerima, Template dan variabel, Pratinjau dan validasi, Jadwal dan kirim. The preview uses `render`; the confirm button is enabled only for a fresh preview with an approved template and at least one eligible recipient, and names the recipient count and the estimate. Status labels follow roadmap section 9 (READY "Siap", RUNNING "Sedang diproses", COMPLETED_WITH_ERRORS "Selesai sebagian").
- `/campaigns/{id}`: monitoring with counts by status, pause, resume, cancel (keeping the approved sentence that accepted messages cannot be recalled), and the results table.
- Pengaturan gains the monthly limit, the frequency cap and quiet hours (owner only).

### 3.4 Approval (P1, only after D31)
Built only if the owner chooses it in D31.

## 4. Acceptance tests

| UAT | Test |
|---|---|
| 008b | Integration: 700 synthetic recipients in MOCK reach their expected outcomes; the adapter's request log shows zero real requests |
| 009 | Unit and integration: scripted 429 then success; attempts are capped and spaced; a policy error is not retried |
| 010b | Integration: account set RESTRICTED mid-run; no new attempt; the campaign is PAUSED |
| 013 | Integration: opt-out recorded after scheduling; that recipient becomes SKIPPED with no provider call |
| 014 | Integration: cancel while running; unsent becomes CANCELLED, accepted and in-flight are reported as they are |
| 015 | Integration: parallel workers near the cap; total reserved never exceeds the limit; a missing rate refuses a META_TEST launch |
| 016 | Integration: timeout after possible acceptance, and a crash between attempt and result; UNKNOWN, zero resend |
| 017 | Integration: READ before SENT and a duplicate old event; events appended, status not regressed, no invented timestamp |
| 023 | Integration: change audience or template after preview; confirm and start refused until a fresh validate |
| 024 | Integration: duplicate job delivery, pause and resume, worker crash; one logical send per recipient |
| 036 | Integration: frequency cap reached (skipped, `FREQUENCY_CAP`) and quiet hours (deferred to the next allowed time, fake clock) |
| — | Role matrix for every new operation; cross-workspace access denied; contract validation of every response; Vitest with axe for each wizard step; one Playwright flow in MOCK from draft to COMPLETED |

## 5. Risks
- **Largest change so far.** Seven tables and the money path. Mitigation: four PRs, each reviewed, the budget arithmetic in pure functions with unit tests before it touches the database.
- **Concurrency.** Reservation and claim under parallel workers. Mitigation: row locks on `workspace_limits`, unique constraints as the final guard, a test with real parallel connections.
- **Prices.** No verified Meta rate card (open question). MOCK uses a synthetic tariff; META_TEST launches stay refused without a real rate, so no campaign can reach Meta in this sprint unless the owner records a rate.
- **Meta UAT-021 stays BLOCKED.** Every Sprint 3 result is MOCK only; nothing here claims live delivery.
- **Validation time** for 10 000 recipients is unmeasured; it moves to the worker if it is slow.

## 6. Dependencies
No new package is expected. The outbox worker already takes a `clock` parameter; the scheduler and the quiet-hours check will use it, so tests run on a fake clock.
