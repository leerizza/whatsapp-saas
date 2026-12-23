# ERD and Logical Data Dictionary
v1.2 — logical specification, not a migration. `subscription_plans`, `subscriptions` and `invoices` are Phase 2 and must not be created earlier. Sprint 0 creates only `profiles`, `tenants`, `tenant_members`, `workspace_invitations`, `audit_logs` and `idempotency_keys`. Sprint 1 (migration 0002) adds the accounts, contacts, identities, consent, suppression, conversation, message, webhook and outbox tables; campaign columns on `messages` arrive with `campaigns` in Sprint 3.

## Core relationships (Mermaid)
```mermaid
erDiagram
  tenants ||--o{ tenant_members : owns
  profiles ||--o{ tenant_members : user_id
  tenants ||--o{ workspace_invitations : owns
  profiles ||--o{ workspace_invitations : invited_by
  tenants ||--o{ whatsapp_accounts : owns
  tenants ||--o{ account_credentials : owns
  whatsapp_accounts ||--o{ account_credentials : account_id
  tenants ||--o{ contacts : owns
  tenants ||--o{ contact_groups : owns
  tenants ||--o{ contact_group_members : owns
  contact_groups ||--o{ contact_group_members : group_id
  contacts ||--o{ contact_group_members : contact_id
  tenants ||--o{ contact_consents : owns
  contacts ||--o{ contact_consents : contact_id
  tenants ||--o{ contact_identities : owns
  contacts ||--o{ contact_identities : contact_id
  whatsapp_accounts ||--o{ contact_identities : account_id
  tenants ||--o{ suppressions : owns
  tenants ||--o{ import_jobs : owns
  tenants ||--o{ import_job_errors : owns
  import_jobs ||--o{ import_job_errors : job_id
  tenants ||--o{ reconciliation_jobs : owns
  import_jobs ||--o{ reconciliation_jobs : import_job_id
  tenants ||--o{ templates : owns
  whatsapp_accounts ||--o{ templates : account_id
  tenants ||--o{ template_versions : owns
  templates ||--o{ template_versions : template_id
  tenants ||--o{ campaigns : owns
  whatsapp_accounts ||--o{ campaigns : account_id
  template_versions ||--o{ campaigns : template_version_id
  tenants ||--o{ campaign_groups : owns
  campaigns ||--o{ campaign_groups : campaign_id
  contact_groups ||--o{ campaign_groups : group_id
  tenants ||--o{ campaign_quotes : owns
  campaigns ||--o{ campaign_quotes : campaign_id
  tenants ||--o{ campaign_recipients : owns
  campaigns ||--o{ campaign_recipients : campaign_id
  contacts ||--o{ campaign_recipients : contact_id
  tenants ||--o{ conversations : owns
  whatsapp_accounts ||--o{ conversations : account_id
  contacts ||--o{ conversations : contact_id
  tenants ||--o{ messages : owns
  whatsapp_accounts ||--o{ messages : account_id
  contacts ||--o{ messages : contact_id
  conversations ||--o{ messages : conversation_id
  campaign_recipients ||--o{ messages : campaign_recipient_id
  tenants ||--o{ message_attempts : owns
  messages ||--o{ message_attempts : message_id
  tenants ||--o{ message_events : owns
  messages ||--o{ message_events : message_id
  tenants ||--o{ conversation_notes : owns
  conversations ||--o{ conversation_notes : conversation_id
  tenants ||--o{ automation_rules : owns
  tenants ||--o{ automation_runs : owns
  automation_rules ||--o{ automation_runs : rule_id
  tenants ||--o{ webhook_events : owns
  whatsapp_accounts ||--o{ webhook_events : account_id
  tenants ||--o{ outbox_jobs : owns
  messages ||--o{ outbox_jobs : message_id
  webhook_events ||--o{ outbox_jobs : webhook_event_id
  tenants ||--o{ usage_records : owns
  messages ||--o{ usage_records : message_id
  pricing_rates ||--o{ usage_records : pricing_rate_id
  tenants ||--o{ workspace_limits : owns
  tenants ||--o{ subscriptions : owns
  subscription_plans ||--o{ subscriptions : plan_id
  tenants ||--o{ invoices : owns
  subscriptions ||--o{ invoices : subscription_id
  tenants ||--o{ audit_logs : owns
  tenants ||--o{ idempotency_keys : owns
  tenants ||--o{ export_jobs : owns
  tenants ||--o{ deletion_requests : owns
  tenants ||--o{ tasks : owns
  contacts ||--o{ tasks : contact_id
  automation_runs ||--o{ tasks : automation_run_id
```

Diagram shows parent-to-child maximum cardinality; nullable FKs and one-to-one constraints are specified in dictionary below.

## Data dictionary
All tenant tables have `id UUID PK`, `tenant_id UUID NOT NULL FK tenants(id)`, `created_at timestamptz`, `updated_at timestamptz` unless append-only, plus UNIQUE(tenant_id,id). All FK columns use UUID unless noted. Tenant FK references use composite `(tenant_id, parent_id)`; global references use the global PK. IDs never supplied as authorization. Timestamps UTC. `nullable` only where indicated; optional contact email/reference and provider outcomes are nullable. State/type fields constrained by enum or CHECK; statuses in PRD/TDD.

| Table | Scope | Additional columns and constraints | FK references |
|---|---|---|---|
| `profiles` | global | user_id UUID PK (Supabase Auth user ID, no physical FK), email, display_name nullable, created_at, updated_at | — |
| `tenants` | global | id UUID PK, name, category, timezone, status, created_at, updated_at | — |
| `tenant_members` | tenant | user_id UUID, role OWNER/ADMIN/OPERATOR/VIEWER, status ACTIVE/REVOKED; UNIQUE(tenant_id,user_id); a tenant always keeps one active owner | user_id → profiles |
| `workspace_invitations` | tenant | email (lowercase), role ADMIN/OPERATOR/VIEWER, status PENDING/ACCEPTED/CANCELLED/EXPIRED, invited_by, expires_at, accepted_by nullable, accepted_at nullable; partial UNIQUE(tenant_id,email) while PENDING | invited_by, accepted_by → profiles |
| `whatsapp_accounts` | tenant | label, waba_id text, phone_number_id text, mode, status, last_verified_at, webhook_status; UNIQUE(mode,phone_number_id) globally (mock IDs synthetic) | — |
| `account_credentials` | tenant | account_id UUID, ciphertext bytea, nonce bytea, key_version, rotated_at; UNIQUE(tenant_id,account_id). Deferred until tenant credentials are approved (D15) | account_id → whatsapp_accounts |
| `contacts` | tenant | full_name, phone_e164 nullable, external_reference nullable, email nullable, status, custom_attributes JSONB, tags text[], last_interaction_at, archived_at; partial UNIQUE(tenant_id,phone_e164), partial UNIQUE(tenant_id,external_reference) | — |
| `contact_identities` | tenant | contact_id, account_id, kind PHONE/PROVIDER_USER_ID, value, first_seen_at, last_seen_at; UNIQUE(tenant_id,account_id,kind,value) | contact_id → contacts, account_id → whatsapp_accounts |
| `suppressions` | tenant | identifier_hash (keyed hash), reason, occurred_at; UNIQUE(tenant_id,identifier_hash); survives contact deletion | — |
| `contact_groups` | tenant | name, description; UNIQUE(tenant_id,name) | — |
| `contact_group_members` | tenant | group_id, contact_id; UNIQUE(tenant_id,group_id,contact_id) | group_id → contact_groups, contact_id → contacts |
| `contact_consents` | tenant | contact_id, channel, scope, action GRANTED/REVOKED, source, evidence_ref nullable, occurred_at; append-only | contact_id → contacts |
| `import_jobs` | tenant | object_key, file_sha256, mapping JSONB, worksheet, sheets JSONB nullable (header row of each worksheet, D26), state UPLOADED/PROCESSING/PREVIEWED/COMMITTED/FAILED, preview_version, counts JSONB, created_by, committed_at; UNIQUE(tenant_id,object_key) | created_by → profiles |
| `import_job_errors` | tenant | job_id, row_number, field, error_code, safe_detail | job_id → import_jobs |
| `reconciliation_jobs` | tenant | import_job_id, matching_key, state, preview_version, changes JSONB, committed_at | import_job_id → import_jobs |
| `templates` | tenant | account_id, name, language, archived_at; UNIQUE(tenant_id,account_id,name,language) | account_id → whatsapp_accounts |
| `template_versions` | tenant | template_id, version int, provider_template_id nullable (shared by versions that edit the same provider template; only the newest of them is not ARCHIVED), components JSONB, category, status, submission nullable QUEUED/SENDING/UNKNOWN (only on a DRAFT), provider_status_raw, synced_at; UNIQUE(tenant_id,template_id,version) | template_id → templates |
| `campaigns` | tenant | account_id, template_version_id, name, purpose, status, revision, audience_filter JSONB, variable_mapping JSONB, schedule_at, preview_hash, currency, budget_minor bigint, approved_by nullable, approved_at nullable, created_by; a confirmed status requires approved_by (0007); status_reason (why it is paused, D32), launched_at, completed_at (set exactly in a final status) (0008) | account_id → whatsapp_accounts, template_version_id → template_versions |
| `campaign_groups` | tenant | campaign_id, group_id; UNIQUE(tenant_id,campaign_id,group_id) | campaign_id → campaigns, group_id → contact_groups |
| `campaign_quotes` | tenant | campaign_id, revision, currency, estimated_minor nullable, rate_version, recipient_count, expires_at, is_mock | campaign_id → campaigns |
| `campaign_recipients` | tenant | campaign_id, contact_id, snapshot_revision, variables JSONB, eligibility ELIGIBLE/EXCLUDED, skip_reason (the D30 reasons, null exactly when eligible); UNIQUE(tenant_id,campaign_id,contact_id,snapshot_revision) | campaign_id → campaigns, contact_id → contacts |
| `conversations` | tenant | account_id, contact_id, assigned_user_id nullable, status, last_inbound_at, last_read_at, tags text[]; UNIQUE(tenant_id,account_id,contact_id) | account_id → whatsapp_accounts, contact_id → contacts |
| `messages` | tenant | account_id, contact_id, conversation_id nullable, campaign_id nullable, campaign_recipient_id nullable, direction, status (outbound statuses per PRD; inbound rows use RECEIVED), received_at nullable (set for inbound), provider_message_id nullable, payload JSONB, sent_at nullable, attempt_count, last_error_code; partial UNIQUE(tenant_id,campaign_recipient_id) and partial UNIQUE(tenant_id,campaign_id,contact_id) for outbound; partial UNIQUE(account_id,provider_message_id) | account_id → whatsapp_accounts, contact_id → contacts, conversation_id → conversations, campaign_recipient_id → campaign_recipients |
| `message_attempts` | tenant | message_id, attempt_no, started_at, finished_at nullable, outcome nullable ACCEPTED/REJECTED/UNKNOWN, error_code nullable; UNIQUE(tenant_id,message_id,attempt_no); committed before the provider call | message_id → messages |
| `message_events` | tenant | message_id, event_key, type, occurred_at, received_at, details JSONB; UNIQUE(tenant_id,event_key); append-only | message_id → messages |
| `conversation_notes` | tenant | conversation_id, author_user_id (the caller, checked by policy), body 1 to 2000 characters, created_at; internal, never sent (migration 0010) | conversation_id → conversations |
| `automation_rules` | tenant | name, trigger_type, conditions JSONB, actions JSONB, enabled, revision | — |
| `automation_runs` | tenant | rule_id, trigger_key, state, outcome JSONB; UNIQUE(tenant_id,rule_id,trigger_key) | rule_id → automation_rules |
| `webhook_events` | tenant | account_id, event_key, payload JSONB, processing_state, received_at, processed_at; UNIQUE(tenant_id,account_id,event_key) | account_id → whatsapp_accounts |
| `webhook_quarantine` | global | id UUID PK, payload JSONB, reason, received_at, expires_at; written only through `ingest_webhook`, unreadable by runtime roles (D11) | — |
| `outbox_jobs` | tenant | kind PROCESS_WEBHOOK/SEND_MESSAGE/VALIDATE_ACCOUNT/INSPECT_IMPORT/PREVIEW_IMPORT/COMMIT_IMPORT/SUBMIT_TEMPLATE/SYNC_TEMPLATES/RUN_CAMPAIGN, campaign_id nullable (RUN_CAMPAIGN, 0008), message_id nullable, webhook_event_id nullable, account_id nullable, import_job_id nullable, template_version_id nullable (the reference matching the kind is required; SYNC_TEMPLATES uses account_id), state PENDING/LEASED/DONE/FAILED, available_at, lease_until, attempts, last_error nullable, dedup_key; UNIQUE(tenant_id,dedup_key) | message_id → messages, webhook_event_id → webhook_events, account_id → whatsapp_accounts, import_job_id → import_jobs, template_version_id → template_versions |
| `usage_records` | tenant | message_id, kind RESERVE/RELEASE/ACTUAL, amount_minor bigint, currency, pricing_rate_id nullable, limit_id (the period row reserved from, 0008), source_ref, event_key; UNIQUE(tenant_id,event_key) | message_id → messages, pricing_rate_id → pricing_rates, limit_id → workspace_limits |
| `workspace_limits` | tenant | period_start, period_end, currency, limit_minor, reserved_minor, settled_minor, frequency_cap (default 1, D27), timezone, quiet_hours JSONB (default 21:00–08:00, D27), updated_by; UNIQUE(tenant_id,period_start,currency); reserved + settled never above the limit | updated_by → profiles |
| `pricing_rates` | global | id UUID PK, country (ISO code, or `*` for the MOCK tariff only), category UTILITY/MARKETING/AUTHENTICATION/SERVICE (SERVICE: free-text replies, D36), currency, amount numeric(18,6) in minor units per message, version, effective_from, effective_to, source_ref, mode MOCK/META; overlapping effective intervals refused by a trigger; written only by migrations (D28) | — |
| `subscription_plans` (Phase 2) | global | id UUID PK, code UNIQUE, name, price_minor, currency, entitlements JSONB, active | — |
| `subscriptions` (Phase 2) | tenant | plan_id, state, period_start, period_end, external_ref; at most one active subscription | plan_id → subscription_plans |
| `invoices` (Phase 2) | tenant | subscription_id, amount_minor, currency, state, provider_ref, issued_at, paid_at nullable | subscription_id → subscriptions |
| `audit_logs` | tenant | actor_user_id nullable, action, resource_type, resource_id, correlation_id, redacted_metadata JSONB, occurred_at; append-only | — |
| `idempotency_keys` | tenant | actor_user_id, operation, key, request_hash, response JSONB nullable, expires_at; UNIQUE(tenant_id,actor_user_id,operation,key) | — |
| `export_jobs` | tenant | requested_by, report_type, format, filters JSONB, state, object_key nullable, expires_at | — |
| `deletion_requests` | tenant | contact_id, requested_by, state, approved_by nullable, completed_at nullable; contact_id retained without FK after deletion | — |
| `tasks` | tenant | contact_id nullable, automation_run_id nullable, title, assignee_user_id nullable, status, due_at nullable | contact_id → contacts, automation_run_id → automation_runs |

## Integrity rules
- Aggregate reads for every member (D40, migration 0009): `app.workspace_metrics(period_start, period_end, campaign_id)` and `app.workspace_usage(at)` are SECURITY DEFINER functions that return counts and amounts only, for the current workspace and only to its members. They are the one way a viewer reads anything derived from messages, contacts or usage.
- Budget reservations lock the matching `workspace_limits` row; `usage_records` is the audit ledger, not the balance.
- Consent and opt-out `occurred_at` must not be in the future.
- Validate account/template/campaign recipient consistency beyond tenant FK: template version belongs to campaign account; contact matches conversation and recipient; immutable snapshot references correct campaign revision. Use constraints where possible, otherwise locked transactional service checks.
- User assignments reference active tenant membership via composite tenant/user key; global profile link is never authorization. Nullable actors for system tasks; audit tombstones preserved under retention policy.
- Unique provider account routing prevents cross-tenant webhook ambiguity. Unknown routes quarantined in separate restricted operational storage with short retention; never attached to guessed tenant.
- Consent reducer orders event timestamp and stored sequence, revoke wins on equal timestamps; absence of grant denies sends. Opt-out suppression separate minimal lawful retention.
- Index tenant + created_at, tenant + status, normalized phone, provider ID, scheduler state/available_at, webhook state/received_at, campaign recipient revision. Use currency and effective date constraints, nonnegative budget, atomic reservation checks. No cascading deletions of audit or payment history.
- Global tables read-only to normal runtime except narrow workspace creation/membership bootstrap; P2 plan/billing isolated. All app tables private and RLS as described in SECURITY. No executable SQL migration provided; create/test in approved sprint.
