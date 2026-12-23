"""Inbox: reading conversations, notes and replies (Sprint 4 slice 4.2, D34 to D36, D39).

- Conversations become readable and updatable by owners, admins and operators: assignment,
  tags, status and the shared read mark (`last_read_at`, D39). Only the worker creates them.
- `conversation_notes`: internal notes, never sent. A note names its author, who must be
  the caller.
- Replies: the API records the reply as a PENDING outbound message of the conversation and
  one SEND_MESSAGE job for it, in one transaction, before any network call. The policies
  allow exactly that shape and nothing else: no campaign message, no status but PENDING,
  one job per reply (its deduplication key names the message). The worker repeats every
  check at dispatch (D35) and reserves the cost then, as for campaigns.
- `pricing_rates` gains the SERVICE category for free-text replies (D36), with a labelled
  synthetic MOCK tariff. No META rate is recorded, so a META_TEST free-text reply is
  refused with RATE_MISSING until the owner records a verified one.

Revision ID: 0010
Revises: 0009
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT = "tenant_id = app.current_tenant_id()"
_READERS = f"{_TENANT} AND app.member_role(tenant_id) IN ('OWNER', 'ADMIN', 'OPERATOR')"

NOTES = """
CREATE TABLE app.conversation_notes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES app.tenants (id),
    conversation_id uuid NOT NULL,
    author_user_id uuid NOT NULL,
    body text NOT NULL CHECK (char_length(body) BETWEEN 1 AND 2000),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, id),
    FOREIGN KEY (tenant_id, conversation_id) REFERENCES app.conversations (tenant_id, id)
)
"""

# A literal SERVICE rate for MOCK only; the '*' country cannot match a real-money mode.
SERVICE_TARIFF = """
INSERT INTO app.pricing_rates
    (country, category, currency, amount, version, effective_from, source_ref, mode)
SELECT * FROM (VALUES
    ('*', 'SERVICE', 'IDR', 10000, 'mock-1', '2026-01-01'::timestamptz, 'synthetic MOCK tariff',
     'MOCK'),
    ('*', 'SERVICE', 'USD', 1, 'mock-1', '2026-01-01'::timestamptz, 'synthetic MOCK tariff', 'MOCK')
) AS rate (country, category, currency, amount, version, effective_from, source_ref, mode)
-- Rows kept by an earlier downgrade (see DOWNGRADE) are not inserted twice.
WHERE NOT EXISTS (SELECT 1 FROM app.pricing_rates r WHERE r.category = 'SERVICE'
    AND r.mode = 'MOCK' AND r.currency = rate.currency)
"""

# One SEND_MESSAGE job per reply, and only for a PENDING reply of a conversation.
REPLY_JOB = (
    "kind = 'SEND_MESSAGE' AND dedup_key = 'reply:' || message_id::text"
    " AND EXISTS (SELECT 1 FROM app.messages m WHERE m.tenant_id = outbox_jobs.tenant_id"
    " AND m.id = outbox_jobs.message_id AND m.direction = 'OUTBOUND' AND m.status = 'PENDING'"
    " AND m.conversation_id IS NOT NULL AND m.campaign_id IS NULL)"
)

UPGRADE = [
    NOTES,
    "CREATE INDEX conversation_notes_page_idx"
    " ON app.conversation_notes (tenant_id, conversation_id, created_at, id)",
    "ALTER TABLE app.conversation_notes ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE app.conversation_notes FORCE ROW LEVEL SECURITY",
    "GRANT SELECT ON app.conversation_notes TO app_api",
    "GRANT INSERT (tenant_id, conversation_id, author_user_id, body)"
    " ON app.conversation_notes TO app_api",
    f"CREATE POLICY read_members ON app.conversation_notes FOR SELECT TO app_api"
    f" USING ({_READERS})",
    f"CREATE POLICY insert_members ON app.conversation_notes FOR INSERT TO app_api"
    f" WITH CHECK ({_READERS} AND author_user_id = app.current_user_id())",
    # The inbox list is ordered by the latest inbound message.
    "CREATE INDEX conversations_inbox_idx"
    " ON app.conversations (tenant_id, last_inbound_at DESC, id DESC)",
    "GRANT UPDATE (assigned_user_id, tags, last_read_at) ON app.conversations TO app_api",
    f"CREATE POLICY read_members ON app.conversations FOR SELECT TO app_api USING ({_READERS})",
    f"CREATE POLICY update_members ON app.conversations FOR UPDATE TO app_api"
    f" USING ({_READERS}) WITH CHECK ({_READERS})",
    f"CREATE POLICY reply_members ON app.messages FOR INSERT TO app_api WITH CHECK ({_READERS}"
    " AND direction = 'OUTBOUND' AND status = 'PENDING' AND conversation_id IS NOT NULL"
    " AND campaign_id IS NULL AND campaign_recipient_id IS NULL"
    " AND provider_message_id IS NULL AND attempt_count = 0)",
    f"CREATE POLICY enqueue_replies ON app.outbox_jobs FOR INSERT TO app_api"
    f" WITH CHECK ({_READERS} AND {REPLY_JOB})",
    "ALTER TABLE app.pricing_rates DROP CONSTRAINT pricing_rates_category_check",
    "ALTER TABLE app.pricing_rates ADD CONSTRAINT pricing_rates_category_check"
    " CHECK (category IN ('UTILITY', 'MARKETING', 'AUTHENTICATION', 'SERVICE'))",
    SERVICE_TARIFF,
]

DOWNGRADE = [
    # Usage records may point at the SERVICE rates, and a ledger is never erased: the rates
    # stay, and the old check holds for new rows only (NOT VALID).
    "ALTER TABLE app.pricing_rates DROP CONSTRAINT pricing_rates_category_check",
    "ALTER TABLE app.pricing_rates ADD CONSTRAINT pricing_rates_category_check"
    " CHECK (category IN ('UTILITY', 'MARKETING', 'AUTHENTICATION')) NOT VALID",
    "DROP POLICY enqueue_replies ON app.outbox_jobs",
    "DROP POLICY reply_members ON app.messages",
    "DROP POLICY update_members ON app.conversations",
    "DROP POLICY read_members ON app.conversations",
    "REVOKE UPDATE (assigned_user_id, tags, last_read_at) ON app.conversations FROM app_api",
    "DROP INDEX app.conversations_inbox_idx",
    "DROP TABLE app.conversation_notes",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
