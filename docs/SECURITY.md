# Security and Compliance
## Threat model
Cross-tenant IDOR, forged JWT/webhook, credential disclosure, spreadsheet injection, unauthorized contact upload, duplicate sends, overspending, spam and misuse, privileged support access, SSRF through arbitrary provider URLs. Default deny; no production launch in current package.

## Authorization matrix
| Operation | Owner | Admin | Operator | Viewer |
|---|---|---|---|---|
| Read workspace and aggregate reports | yes | yes | yes | yes |
| Manage members, plan, account secrets | yes | no | no | no |
| Read contacts (Operator as needed for campaigns and inbox) | yes | yes | yes | no |
| Manage contacts, import, consent grants, templates | yes | yes | no | no |
| Record opt-out | yes | yes | yes | no |
| Draft/validate campaign | yes | yes | yes | no |
| Approve budget and launch | yes | yes | no | no |
| Start preapproved scheduled campaign, pause/cancel | yes | yes | yes | no |
| Inbox reply/assign/note | yes | yes | yes | no |
| Export identifiable data | yes | yes | no | no |
| Retention/deletion approval | yes | no | no | no |
The last active owner cannot be demoted or revoked. Operator cannot increase budget or change approved scope. Viewer aggregate-only, no message bodies or raw contact data. Super Admin separate platform role; content access prohibited by default. Audit explicit support escalation (future, owner-approved, time-bound).

## Tenant enforcement
JWT validated against project issuer/audience/key/expiry, ES256 only (D5); live membership check for every request; never trust editable user_metadata. Use non-exposed app schema, no anon/authenticated grants to business tables. For tenant relations, enforce `(tenant_id,id)` unique and composite foreign keys. RLS USING and WITH CHECK on tenant-owned tables (force where appropriate); app/worker role non-owner and no BYPASSRLS. Transaction-local tenant/user context set only by trusted backend; context unset means deny. Verify connection pool reset, worker scope, views and export paths. Membership bootstrap is limited to three functions owned by the no-login role `app_bootstrap` (D2), each with a fixed search path; do not expose security-definer functions to public. Audit migration role separately. Frontend only public Supabase project URL/publishable key, never secret or service role.

Invitations are matched on the confirmed email in the verified token, so email confirmation must stay enabled in every environment (D3).

## Secrets and ingress
The API refuses to start unless `MESSAGING_MODE` is MOCK or META_TEST and `ENABLE_PRODUCTION_SEND` is false. No production adapter is shipped, so a flag alone cannot enable production. Provider test credentials are server configuration; tenants cannot submit tokens.
Encrypt token with authenticated encryption, unique nonce and key version; keys in server secret store separate from DB. Restrict provider host to configured official endpoint, TLS and timeout; no arbitrary URL fetch. Rotate keys and revoke access; no tokens in logs/URLs. Webhook signature on raw body before parse, constant-time check, durable event dedup, size limits, unknown account quarantine. CORS explicit origins; no wildcard credentialed requests. Rate-limit by user/tenant and IP where appropriate. Safe file names, private buckets, signed URLs short TTL, validated tenant path, no executable uploads, cap XLSX ZIP expansion; escape CSV cells that could be interpreted as formulas.

## Consent and permitted use
Record contact, channel, purpose/scope, source, event timestamp and evidence reference. Upload is not consent. Opt-out immediately disqualifies and covers all purposes, including inbound opt-out words and people without a visible phone number; client-supplied consent times in the future are rejected; consent history append-only; retain minimal suppression record where lawful. Only allowed use cases, approved active templates and actual service window. Reject prohibited activity including debt collection; manually review templates and tenant eligibility for production; purpose labels alone are not sufficient. No unofficial API, evasion, unsolicited bulk messages or intentional live policy violations. Frequency caps, business hours and budget enforced per tenant/contact. Restricted accounts stop dispatch. Mock data synthetic; test recipients explicitly authorized. No data from the initial interview may be imported.

## Data lifecycle (proposed, approve before launch)
Raw import files 30 days, raw webhook payloads 30 days, message content 90 days, operational metadata/audit 365 days unless legal/contract obligations require different retention. Deletion requests scoped, reviewed and audited; backups expire per schedule; keep minimum lawful opt-out record. Avoid sensitive personal data; redact identifiers in logs; review Indonesia PDP and any sector requirements with qualified counsel. Policy compliance is not legal certification.

## Release gate
- All P0 UAT plus negative tenant tests pass, dependency and secret scans clean, no critical/high unresolved security findings.
- Restore drill verified, least-privilege roles verified, credentials rotated and environment separation proven.
- Provider terms, app review/permissions, allowed business category, consent and template use rechecked; cost rate source verified.
- Explicit owner approval before any live sends or production provisioning. No anti-ban SLA. Incident: stop sends, preserve minimal evidence, revoke credentials, assess scope and notify affected parties/authorities as applicable.
