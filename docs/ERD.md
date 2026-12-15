# ERD and Logical Data Dictionary
v1.1 — logical specification, not a migration. Phase 2 billing tables are deferred.

## Core relationships (Mermaid)
```mermaid
erDiagram
  tenants ||--o{ tenant_members : owns
  profiles ||--o{ tenant_members : user_id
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
  tenants ||--o{ tasks : owns
  contacts ||--o{ tasks : contact_id
  automation_runs ||--o{ tasks : automation_run_id
```

Diagram shows parent-to-child maximum cardinality; nullable FKs and one-to-one constraints are specified in dictionary below.

## Data dictionary
All tenant tables have `id UUID PK`, `tenant_id UUID NOT NULL FK tenants(id)`, `created_at timestamptz`, `updated_at timestamptz` unless append-only, plus UNIQUE(tenant_id,id). All FK columns use UUID unless noted. Tenant FK references use composite `(tenant_id, parent_id)`; global references use the global PK. IDs never supplied as authorization. Timestamps UTC. `nullable` only where indicated; optional contact email/reference and provider outcomes are nullable. State/type fields constrained by enum or CHECK; statuses in PRD/TDD.

| Table | Scope | Additional columns and constraints | FK references |
|---|---|---|---|
| `profiles` | global | user_id UUID PK (auth.users), display_name, created_at, updated_at | — |
| `tenants` | global | id UUID PK, name, category, timezone, status, created_at, updated_at | — |
| `tenant_members` | tenant | user_id UUID, role, status, invited_at; UNIQUE(tenant_id,user_id) | user_id → profiles |
| `whatsapp_accounts` | tenant | waba_id text, phone_number_id text, mode, status, last_verified_at, webhook_status; UNIQUE(mode,phone_number_id) globally (mock IDs synthetic) | — |
| `account_credentials` | tenant | account_id UUID, ciphertext bytea, nonce bytea, key_version, rotated_at; UNIQUE(tenant_id,account_id) | account_id → whatsapp_accounts |
| `contacts` | tenant | full_name, phone_e164, external_reference nullable, email nullable, status, custom_attributes JSONB, tags text[], last_interaction_at, archived_at; UNIQUE(tenant_id,phone_e164), partial UNIQUE(tenant_id,external_reference) | — |
| `contact_groups` | tenant | name, description; UNIQUE(tenant_id,name) | — |
| `contact_group_members` | tenant | group_id, contact_id; UNIQUE(tenant_id,group_id,contact_id) | group_id → contact_groups, contact_id → contacts |
| `contact_consents` | tenant | contact_id, channel, scope, action GRANTED/REVOKED, source, evidence_ref nullable, occurred_at; append-only | contact_id → contacts |
| `import_jobs` | tenant | object_key, file_sha256, mapping JSONB, worksheet, state, preview_version, counts JSONB, created_by, committed_at | — |
| `import_job_errors` | tenant | job_id, row_number, field, error_code, safe_detail | job_id → import_jobs |
| `reconciliation_jobs` | tenant | import_job_id, matching_key, state, preview_version, changes JSONB, committed_at | import_job_id → import_jobs |
| `templates` | tenant | account_id, name, language, category, archived_at; UNIQUE(tenant_id,account_id,name,language) | account_id → whatsapp_accounts |
| `template_versions` | tenant | template_id, version int, provider_template_id nullable, components JSONB, status, provider_status_raw, synced_at; UNIQUE(tenant_id,template_id,version) | template_id → templates |
| `campaigns` | tenant | account_id, template_version_id, name, purpose, status, revision, audience_filter JSONB, variable_mapping JSONB, schedule_at, preview_hash, quote JSONB, currency, budget_minor bigint, approved_by nullable, approved_at nullable | account_id → whatsapp_accounts, template_version_id → template_versions |
| `campaign_recipients` | tenant | campaign_id, contact_id, snapshot_revision, variables JSONB, eligibility, skip_reason; UNIQUE(tenant_id,campaign_id,contact_id,snapshot_revision) | campaign_id → campaigns, contact_id → contacts |
| `conversations` | tenant | account_id, contact_id, assigned_user_id nullable, status, last_inbound_at, last_read_at, tags text[]; UNIQUE(tenant_id,account_id,contact_id) | account_id → whatsapp_accounts, contact_id → contacts |
| `messages` | tenant | account_id, contact_id, conversation_id nullable, campaign_recipient_id nullable, direction, status, provider_message_id nullable, payload JSONB, sent_at nullable, attempt_count, last_error_code; partial UNIQUE(tenant_id,campaign_recipient_id) for outbound; partial UNIQUE(account_id,provider_message_id) | account_id → whatsapp_accounts, contact_id → contacts, conversation_id → conversations, campaign_recipient_id → campaign_recipients |
| `message_events` | tenant | message_id, event_key, type, occurred_at, received_at, details JSONB; UNIQUE(tenant_id,event_key); append-only | message_id → messages |
| `conversation_notes` | tenant | conversation_id, author_user_id, body, created_at | conversation_id → conversations |
| `automation_rules` | tenant | name, trigger_type, conditions JSONB, actions JSONB, enabled, revision | — |
| `automation_runs` | tenant | rule_id, trigger_key, state, outcome JSONB; UNIQUE(tenant_id,rule_id,trigger_key) | rule_id → automation_rules |
| `webhook_events` | tenant | account_id, event_key, payload JSONB, processing_state, received_at, processed_at; UNIQUE(tenant_id,account_id,event_key) | account_id → whatsapp_accounts |
| `outbox_jobs` | tenant | message_id nullable, webhook_event_id nullable, kind, state, available_at, lease_until, attempts, dedup_key; UNIQUE(tenant_id,dedup_key) | message_id → messages, webhook_event_id → webhook_events |
| `usage_records` | tenant | message_id, kind RESERVE/RELEASE/ACTUAL, amount_minor bigint, currency, pricing_rate_id nullable, source_ref, event_key; UNIQUE(tenant_id,event_key) | message_id → messages, pricing_rate_id → pricing_rates |
| `workspace_limits` | tenant | period_start, period_end, currency, limit_minor, frequency_cap, timezone, quiet_hours JSONB; UNIQUE(tenant_id,period_start,currency) | — |
| `pricing_rates` | global | id UUID PK, country, category, currency, amount_minor bigint, effective_from, effective_to, source_ref, mode; prevent overlapping effective intervals | — |
| `subscription_plans` | global | id UUID PK, code UNIQUE, name, price_minor, currency, entitlements JSONB, active | — |
| `subscriptions` | tenant | plan_id, state, period_start, period_end, external_ref; at most one active subscription | plan_id → subscription_plans |
| `invoices` | tenant | subscription_id, amount_minor, currency, state, provider_ref, issued_at, paid_at nullable | subscription_id → subscriptions |
| `audit_logs` | tenant | actor_user_id nullable, action, resource_type, resource_id, correlation_id, redacted_metadata JSONB, occurred_at; append-only | — |
| `idempotency_keys` | tenant | actor_user_id, operation, key, request_hash, response_ref, expires_at; UNIQUE(tenant_id,actor_user_id,operation,key) | — |
| `tasks` | tenant | contact_id nullable, automation_run_id nullable, title, assignee_user_id nullable, status, due_at nullable | contact_id → contacts, automation_run_id → automation_runs |

## Integrity rules
- Validate account/template/campaign recipient consistency beyond tenant FK: template version belongs to campaign account; contact matches conversation and recipient; immutable snapshot references correct campaign revision. Use constraints where possible, otherwise locked transactional service checks.
- User assignments reference active tenant membership via composite tenant/user key; global profile link is never authorization. Nullable actors for system tasks; audit tombstones preserved under retention policy.
- Unique provider account routing prevents cross-tenant webhook ambiguity. Unknown routes quarantined in separate restricted operational storage with short retention; never attached to guessed tenant.
- Consent reducer orders event timestamp and stored sequence, revoke wins on equal timestamps; absence of grant denies sends. Opt-out suppression separate minimal lawful retention.
- Index tenant + created_at, tenant + status, normalized phone, provider ID, scheduler state/available_at, webhook state/received_at, campaign recipient revision. Use currency and effective date constraints, nonnegative budget, atomic reservation checks. No cascading deletions of audit or payment history.
- Global tables read-only to normal runtime except narrow workspace creation/membership bootstrap; P2 plan/billing isolated. All app tables private and RLS as described in SECURITY. No executable SQL migration provided; create/test in approved sprint.
