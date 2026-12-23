# Sprint 4 plan: reporting and inbox

Status: **APPROVED**, 23 December 2026 (owner: "setuju semua rekomendasi, lanjut bangun 4.1"). D34 to D39 are recorded in `DECISIONS.md`. Slice 4.1 merged in PR #40; slice 4.2 is built on `feat/sprint-4-inbox`.

Roadmap row 4: dashboard, status analytics, export, inbox, service-window rule. Exit evidence: UAT-018, UAT-022 and UAT-026.

Sprint 3 is closed; its review is in `SPRINT_3_REVIEW.md`. Everything in this sprint runs in MOCK with synthetic data. A live send needs separate approval.

## 1. What exists and what is missing

| Area | Exists | Missing |
|---|---|---|
| Inbound | Signed webhooks are stored, deduplicated and processed by the worker. Inbound messages create or update `conversations` (one per account and contact) and set `last_inbound_at`. Opt-out words record an opt-out first (D13) | Reading them: no conversation endpoint is built |
| Conversations table | `conversations` (status, assignment, tags, `last_read_at`) since migration 0002 | `conversation_notes`, unread counting, search |
| Sending | The outbox, attempts, UNKNOWN handling, the budget reservation and the dispatch checks (D32); `send_text` in both adapters | A reply path from the inbox; the 24-hour window check |
| Contract | Endpoints `conversations` (list, update), `conversations/{id}/messages` (list, reply), `conversations/{id}/notes` (create), `analytics/overview`, `analytics/campaigns`, `analytics/usage`, `reports/export` (create, read); schemas `Metrics`, `TextReply`, `TemplateReply`, `ExportInput`, `ExportJob` | DECISIONS "Contract additions" row 4: read one conversation, list notes, a budget error on replies. Plus the gaps listed in D34 |
| Prices | `pricing_rates` for UTILITY, MARKETING and AUTHENTICATION, with a synthetic MOCK tariff | No SERVICE (free-text reply) category |
| Files | Private Storage bucket `contact-imports`, reached only by the API (D23) | A bucket for exports and a download path |
| Pages | Kontak, Template Pesan, Kampanye, Integrasi, Pengguna dan Hak Akses, Pengaturan | Ringkasan (`/overview`), Kotak Masuk (`/inbox`), Analitik (`/analytics`) (UI roadmap section 4) |

## 2. Decisions needed from the owner

Each decision has a recommendation. Slices 4.1 and 4.2 can start once D34 to D37 are approved; D38 is needed only for slice 4.4.

| ID | Question | Recommendation |
|---|---|---|
| D34 | **Contract additions for Sprint 4** (v1.7.0, additive only) | (a) `GET /conversations/{id}`. (b) `Conversation` gains `contact_name`, `tags`, `last_message_at` and `window_open` (computed by the server on the server clock), and never the number. (c) `GET /conversations` takes filters `status`, `assigned` (me, none, anyone), `unread` and `q` (contact name). (d) `PATCH /conversations/{id}` takes `read: true` to mark it read. (e) `GET /conversations/{id}/notes`. (f) Error codes `WINDOW_CLOSED`, `BUDGET_EXCEEDED`, `NO_CONSENT_FOR_PURPOSE` and `CONTACT_SUPPRESSED` on replies. (g) `GET /reports/export/{id}/download`, served by the API, so `download_url` points at the API and never at Storage |
| D35 | **The 24-hour service window** (FR-10, UAT-022) | The window is open until 24 hours after the latest inbound message's provider timestamp, read on the server clock (TDD section 8). Outbound time never opens it. Inside the window, free text is allowed and so are approved templates. Outside it, only an APPROVED template, with consent for the chosen purpose (D29), the same as campaigns. In both cases an opt-out or suppression blocks every reply, and a restricted account refuses. A reply goes through the outbox like any send: persisted first, never resent when UNKNOWN |
| D36 | **Cost of replies** (D7: "inbox replies checked against budget") | A template reply reserves its category's rate exactly like a campaign message. Free text adds a `SERVICE` category to `pricing_rates`: MOCK gets a labelled synthetic service tariff, and META_TEST refuses with `RATE_MISSING` until the owner records a verified rate. Whether service messages are free is an open question in DECISIONS, so nothing assumes zero. Without this month's limit a reply is refused, as a launch is (D28) |
| D37 | **Metric definitions** (FR-12, UAT-026) | Exactly as TDD section 9. **Delivery rate** = unique delivered-or-read / unique accepted. **Read rate** = unique read / unique delivered-or-read. **Failure rate** = failed / attempted. **Reply rate** = unique contacts who wrote within **24 hours** after a campaign message to them was delivered / unique delivered recipients. A zero denominator gives null, never 0. **Period:** `period_start` and `period_end` in the workspace time zone, default the current month; messages count by when they were created. **Costs:** `estimated_minor` is what was reserved; `actual_minor` stays null until the provider reports a charge, and MOCK never reports one. `as_of` and `attribution_rule` are returned with every answer. Viewers get these aggregates and nothing that names a contact |
| D38 | **Exports** (FR-12/17, UAT-018) | **Scope:** report types CAMPAIGN (per-recipient results), FAILURE and CONTACTS this sprint; the other enum values answer `REPORT_TYPE_UNSUPPORTED` until built. **Formats:** CSV and XLSX; openpyxl is already a pinned dependency. **Who:** owner and admin only (SECURITY: "Export identifiable data"); viewer and operator get 403. **Processing:** the worker writes the file to a new private bucket `exports`, and the API streams it after re-checking membership. **Expiry:** the link expires after 24 hours and the worker deletes the file after 7 days. **Safety:** every cell that starts with `=`, `+`, `-`, `@`, tab or CR is prefixed with `'` (formula injection) |
| D39 | **Inbox scope this sprint** (FR-10 is P1) | Built: list with unread and search, conversation history, reply (text or template), assign, tags, notes, resolve and reopen, and the window indicator. Polling with backoff, as in TDD; no WebSocket. Read state is shared per conversation (`last_read_at`, ERD), not per user. Deferred: contact profile editing from the inbox (it links to Kontak instead), media messages and canned replies |

## 3. Slices

Slice 4.1 needed migration 0009 for the aggregate functions (D40), so the inbox migration is 0010 and exports 0011. Each migration is created once in its slice and extended only while that PR is open (lesson from 0008: a migration is never edited after a local database has applied it; see PROGRESS, Sprint 3 closing).

### 4.1 Analytics (API and pages)
- `analytics/overview`, `analytics/campaigns` and `analytics/usage` per D37. Pure functions compute the rates from counts, with unit tests for zero denominators and mixed outcomes.
- **Ringkasan** (`/overview`): contacts, eligible contacts, active campaigns, counts by status, rates with their denominators shown, estimate versus actual cost, the period, `as_of` and the attribution rule.
- **Analitik** (`/analytics`): per-campaign metrics table, the same definitions, and a period selector.
- Viewers see both pages. Every rate is labelled with its denominator ("dari N diterima"). An empty period says so; it never shows 0%.

### 4.2 Inbox API and the service window
- Migration 0010: `conversation_notes`; the SERVICE category in `pricing_rates` with the MOCK tariff; grants and RLS (owner, admin, operator); indexes for listing and search.
- Conversations: list with filters, read one, update (assign, tags, status, read), notes, history.
- Reply: the window, consent, suppression, account and budget checks of D35 and D36, written to `messages`, then sent by the outbox worker. The worker repeats the checks at dispatch, because the window can close while the job waits.

### 4.3 Kotak Masuk page
- **Layout:** a two-pane layout on desktop and one pane at a time at 360 px.
- **Conversation list:** unread badge, filters and search.
- **History:** message statuses use the campaign labels ("Diterima penyedia" is not "Terkirim").
- **Window indicator:** shows the time left.
  - **Window open:** text box.
  - **Window closed:** the text box is replaced by a template picker that offers only approved templates for a purpose the contact consented to.
- **Conversation actions:** assignment, tags, notes, resolve.
- **Fixed sentences:** budget, unknown status and the MOCK banner as in UI guidelines. A reply is never shown as sent before the server answers.

### 4.4 Exports
- Migration 0011: `export_jobs` and the `exports` bucket.
- The worker writes CSV and XLSX with formula neutralisation; the API offers download and expiry; the worker cleans up.
- An "Ekspor" button on Analitik and on a campaign's monitoring page, for owner and admin only.

## 4. Acceptance tests

| UAT | Test |
|---|---|
| 018 | Integration: export denied to viewer and operator (403) and across workspaces (404). A viewer still reads the aggregate metrics. A download after membership is revoked is refused. The file holds only its own workspace's rows, and a formula-looking cell is neutralised. Playwright: an owner exports a campaign CSV in MOCK |
| 022 | Integration with a fake clock: free text 23 h 59 m after the last inbound message is accepted and 24 h 01 m after it is refused with `WINDOW_CLOSED`. An approved template with consent is accepted outside the window; a template without consent, or to a suppressed contact, is refused. A reply that waited in the queue past the window is not sent. Outbound messages never open the window |
| 026 | Unit and integration: with no accepted or delivered messages, the rates are null, not 0. Mixed outcomes (accepted, delivered, read, failed, unknown, duplicates of one status event) count unique messages. Replies outside the attribution window do not count. Estimated and actual cost are separate, and actual is null in MOCK |
| — | Role matrix for every new operation; cross-workspace denial; contract validation of every response; Vitest with axe for Ringkasan, Analitik and Kotak Masuk; Playwright at 360, 768 and 1440 px for each new page; one MOCK flow: an inbound webhook, the conversation appears unread, a reply inside the window, then a template reply outside it on a fake clock (API level) |

## 5. Risks
- **Metric correctness.** It is easy to divide by the wrong denominator. Mitigation: definitions in one module with unit tests, the denominator returned and shown, and UAT-026 cases written before the queries.
- **The window and the queue.** A reply accepted inside the window may be sent after it closes. Mitigation: re-check at dispatch, as campaigns do, and a test for it.
- **Export privacy.** A file outlives its request. Mitigation: download only through the API with a live membership check, 24-hour expiry, deletion after 7 days, no Storage URL in any page.
- **Pricing for service messages is unverified.** META_TEST replies stay refused until the owner records a verified rate. MOCK uses its synthetic, labelled tariff.
- **Search performance.** Contact-name search over conversations needs an index. Mitigation: a trigram or prefix index, measured on 10 000 synthetic conversations.

## 6. Dependencies
- **No new package expected:** openpyxl is already pinned, and CSV uses the standard library.
- **Storage:** a second private bucket in `supabase/config.toml`.
- **Fake clock:** the worker already takes a `clock`, and the window check will use it.

## 7. Order and pull requests
Four PRs in this order:
1. 4.1 analytics;
2. 4.2 inbox API;
3. 4.3 inbox page;
4. 4.4 exports.

Each PR has its own checks and PROGRESS entry, and the owner merges each one.
