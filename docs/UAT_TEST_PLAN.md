# UAT and Test Plan
All scenarios NOT_RUN. Use local disposable DB, synthetic contacts, fake clock and provider spy; no real customer data. META_TEST only with explicit test authorization. Unit tests for validation, reducer, permission, budget and parser; integration for database constraints, RLS, jobs, webhooks and API contract; Playwright for login/import/wizard/report/inbox. Tests must assert side effects, not just response codes. Store sanitized logs and actual pass/fail evidence.

| UAT ID | Sprint | Requirement | Scenario | Expected result |
|---|---|---|---|---|
| UAT-001 | 0 | FR-01 | Valid session / invalid JWT / revoked member | Authorized read succeeds; invalid JWT 401, removed membership denied |
| UAT-002 | 0 | FR-01/02 | Two tenants, spoof workspace header and IDs | 403/404; no cross-tenant rows or side effects including pooled connection |
| UAT-003 | 2 | FR-05 | Import 700 synthetic rows | Preview counts accurate; commit inserts exactly 700 |
| UAT-004 | 2 | FR-04/05 | Duplicate rows and repeated commit | Unique contacts; same idempotency key returns same result |
| UAT-005 | 2 | FR-05 | Invalid phone/ambiguous region and bad file | Row errors; valid rows retained; malformed/oversized file rejected |
| UAT-006 | 2/3 | FR-04/08 | Contact without consent or forbidden purpose | Launch/dispatch denied; no network call |
| UAT-007 | 2/3 | FR-07 | Rejected or paused template | No live send; actionable error |
| UAT-008a | 1 | FR-16 | 700 synthetic sends directly through the MOCK adapter with network spy | All expected mock outcomes; zero provider requests |
| UAT-008b | 3 | FR-09/16 | Full campaign to 700 synthetic recipients in MOCK | All expected mock outcomes; zero provider requests |
| UAT-009 | 3 | FR-09 | Mock 429 then success | Capped controlled backoff; no policy error retry |
| UAT-010a | 1 | FR-03 | Simulated account becomes restricted | Account RESTRICTED; adapter refuses new sends |
| UAT-010b | 3 | FR-03/09 | Account restricted mid-campaign | No new dispatch; affected queue paused |
| UAT-011 | 1 | FR-09 | Duplicate signed webhook event | One normalized event and one logical update |
| UAT-012 | 1 | FR-09 | Bad signature or verification token | Request rejected, no persistence/processing of untrusted data |
| UAT-013 | 3 | FR-08 | Opt-out after scheduling | Pending recipient skipped; no provider call |
| UAT-014 | 3 | FR-08 | Cancel while running | Unsent work cancelled; accepted/in-flight tracked truthfully |
| UAT-015 | 3 | FR-13 | Parallel workers near budget cap | Atomic reserve never exceeds configured cap; missing rate denies live launch |
| UAT-016 | 3 | FR-09 | Timeout after possible acceptance / crash | UNKNOWN; zero automatic duplicate resend |
| UAT-017 | 3 | FR-09 | READ before SENT, duplicate old event | Append events, no regression, no invented timestamps |
| UAT-018 | 4 | FR-12/17 | Report export with other tenant or Viewer | Denied; raw data not leaked; aggregate viewer permitted |
| UAT-019 | 5 | FR-06 | Compare updated dataset with missing/conflicting records | Preview changes; no silent deletes; stale commit rejected |
| UAT-020 | 0/5 | FR-03/17 | Scan frontend bundle, logs, repository and responses | No service key or Meta credentials; secrets write-only |
| UAT-021 | 1 | FR-16 | Authorized official test recipient and real webhook | Verify actual provider ID/event; if no approved credentials mark BLOCKED, not PASS |
| UAT-022 | 4 | FR-10 | Fake clock inside and outside 24-hour service window | Free text outside window blocked; approved permitted template only |
| UAT-023 | 3 | FR-08 | Change audience/template after preview | Version stale; launch rejected until fresh confirmation |
| UAT-024 | 3 | FR-09 | Duplicate broker delivery, pause/resume and worker crash | One logical send; uncertain lease not blindly replayed |
| UAT-025 | 5 | FR-17 | Retention/deletion in disposable DB and private storage | Scope enforced, deletion audited, suppression preserved lawfully |
| UAT-026 | 4 | FR-12 | No accepted/delivered rows and mixed outcomes | Null denominator, count unique messages, estimates distinct from actual |
| UAT-027 | 5 | FR-11 | Repeated automation trigger + opt-out | Idempotent execution; no loops; stop/budget conditions enforced |
| UAT-028 | 5 | FR-05/09 | 10k synthetic rows/campaign and restore drill | Record measured time, hardware, no network, RPO/RTO result |
| UAT-029 | 0 | FR-01 | Invitation: correct email, other email, expired, cancelled, repeated request | Only the confirmed, invited email can accept; repeated key returns the same result, different payload 409 |
| UAT-030 | 0 | FR-02 | Demote or revoke the last owner, including two simultaneous requests | 409; an active owner always remains |
| UAT-031 | 0 | FR-02 | Every Sprint 0 endpoint with all four roles | Matches the SECURITY matrix and contract roles |
| UAT-032 | 0 | FR-01 | Register, confirm, sign out, reset password with local mail capture | Works; unknown emails are not revealed |
| UAT-033 | 0 | FR-16 | Start with an unknown mode or production sending enabled | Process refuses to start |
| UAT-034 | 1 | FR-04 | Signed inbound message without phone number, then opt-out word | Stored once; person identified and opt-out recorded |
| UAT-035 | 2 | FR-04 | Consent grant dated in the future, or older than an opt-out | Future date rejected; opt-out remains in force |
| UAT-036 | 3 | FR-09/13 | Frequency cap and quiet hours reached | Send skipped or deferred with a clear reason; no provider call |

## Release checklist
All applicable P0 cases pass; report P1 deferrals. Critical authorization, consent, budget, restriction and duplicate-send cases are blockers. Test direct Data API grants and RLS with two tenants plus unauthenticated/worker roles. Run dependency/secret scan and verify no production credentials in CI. Record benchmark configuration, not just target. Evidence template: ID, commit, environment, fixture, command, actual result, PASS/FAIL/BLOCKED, artifact, reviewer. Production requires separate approval and actual authorized provider test evidence.
