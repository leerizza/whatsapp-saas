# Sprint 3 review: campaign engine

Status: **APPROVED**, 23 December 2026. The owner merged PR #39, which carried this review ("sudah merge"). Sprint 3 is closed.

Everything below ran in MOCK with synthetic contacts. No META_TEST or live send was made in Sprint 3.

## 1. What was delivered

| Slice | PR | Content |
|---|---|---|
| 3.1 Drafts and preview | #36 | Campaign drafts, frozen audience snapshot, preview with exclusion reasons, estimate (quote), confirmation that freezes scope and budget |
| 3.2 Launch and dispatch | #37 | `RUN_CAMPAIGN` through the outbox; checks at dispatch (consent, opt-out, account, template, budget, frequency cap, quiet hours); atomic budget reservation; pause, resume, cancel, schedule; results; migration 0008 |
| 3.3 Pages | #38 | Kampanye list, five-step wizard, monitoring with polling, usage limits in Pengaturan |
| Closing | this branch | UAT-017 through the webhook processor; simulated review verdicts in MOCK (D33); a browser test of the whole campaign flow; polling fix and a focusable results table on the monitoring page |

Not built: slice 3.4 (maker-checker approval). It is optional and deferred by D31. Today, only owner and admin confirm a campaign.

Decisions taken in this sprint: D27 to D32 (APPROVED) and D33 (PROPOSED).

## 2. Exit evidence (roadmap: UAT-008b/009/010b/013–017/023/024/036)

| UAT | Result | Evidence |
|---|---|---|
| 008b | PASS | `test_campaign_dispatch.py`: 700 synthetic recipients. Outcomes: 698 accepted, 1 refused, 1 timeout. Exactly 700 fake provider calls and no network request |
| 009 | PASS | A 429 backs off within the cap and honours `Retry-After`; a policy error is not retried |
| 010b | PASS | An account restricted mid-campaign pauses the campaign with its reason, and nothing more is sent |
| 013 | PASS | An opt-out after scheduling skips the pending message with no provider call |
| 014 | PASS | Cancel while running cancels unsent work. Accepted messages stay accepted, and the page states that they cannot be recalled |
| 015 | PASS | Two campaigns race for one limit across 6 workers without exceeding it. A held limit row is also tested. Launch is refused without a limit (`BUDGET_LIMIT_MISSING`) |
| 016 | PASS | A timeout after a possible acceptance becomes UNKNOWN and is never resent. The page shows the fixed "do not resend" sentence |
| 017 | PASS | Real signed webhooks after completion: READ before SENT, an old duplicate, and a late failure. Each event is stored once at the provider's time. The status never moves back, the counts follow, and the campaign keeps its final status. A mutation that removes the forward-only rule fails the test |
| 023 | PASS | Changing the draft after preview makes the preview stale. Confirmation is refused at the API and disabled in the page |
| 024 | PASS | Duplicate jobs, a crash after the attempt, and pause/resume give one logical send |
| 036 | PASS | Quiet hours defer the message without spending an attempt; the frequency cap skips with a reason |

Checks run on the closing branch (commands in PROGRESS):

| Check | Result |
|---|---|
| Integration | 209 passed |
| Backend unit | PASS |
| `make check` | PASS |
| `npm test` | 92 passed |
| Playwright | 8 passed, including the whole campaign flow in the browser: account, consented contact, group, approved template, limit, wizard, confirm, send, monitoring |

## 3. Not run or partial
- **Live sending:** no META_TEST campaign and no live send. Sprint 3 does not require one, and none was authorized.
- **The pause for a missing rate:** built but not tested. MOCK always has its synthetic rate, and the rates table is written only by migrations.
- **Throughput:** not measured. Dispatch takes turns on the campaign row.

## 4. Open risks
- **Month rollover:** a campaign whose month rolls over pauses with `BUDGET_LIMIT_MISSING` until the owner sets the new month's limit.
- **Wizard lists:** the wizard reads templates from their first page only; groups have "load more".
- **Local databases from before PR #37:** a local database that applied an early draft of migration 0008 lacks three of its grants and policies. CI and fresh databases are correct. See PROGRESS for the local repair.

## 5. Next
After approval: Sprint 4 (reporting and inbox: dashboard, status analytics, export, inbox, 24-hour service window; UAT-018/022/026), starting with a plan for review. Slice 3.4 stays available if the owner wants approval before campaigns.
