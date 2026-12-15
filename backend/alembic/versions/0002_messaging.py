"""Messaging core: accounts, contacts and identities, messages, webhooks and the outbox

Revision ID: 0002
Revises: 0001

Decisions D6, D8, D9, D11, D14 and D15. The worker uses the app_api login with the
transaction-local marker app.actor = 'worker' and the tenant of the job it claimed;
the API never sets that marker. As in 0001, RLS guards against application mistakes,
not against code that can set its own context.
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

# Creation order; downgrade drops them in reverse.
TABLES = (
    "whatsapp_accounts",
    "contacts",
    "contact_identities",
    "contact_consents",
    "suppressions",
    "conversations",
    "messages",
    "message_attempts",
    "message_events",
    "webhook_events",
    "outbox_jobs",
    "webhook_quarantine",
)

# Tenant tables the worker may use inside the tenant of its job.
WORKER_TABLES = TABLES[:-1]

MESSAGE_STATUSES = (
    "'PENDING', 'QUEUED', 'ACCEPTED', 'SENT', 'DELIVERED', 'READ',"
    " 'FAILED', 'SKIPPED', 'CANCELLED', 'UNKNOWN'"
)

CONTEXT_FUNCTIONS = (
    """
    CREATE FUNCTION app.is_worker() RETURNS boolean LANGUAGE sql STABLE SET search_path = ''
    AS $$ SELECT coalesce(current_setting('app.actor', true), '') = 'worker' $$
    """,
)

CREATE_TABLES = (
    """
    CREATE TABLE app.whatsapp_accounts (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        label text NOT NULL CHECK (char_length(label) BETWEEN 1 AND 120),
        waba_id text NOT NULL CHECK (char_length(waba_id) BETWEEN 1 AND 64),
        phone_number_id text NOT NULL CHECK (char_length(phone_number_id) BETWEEN 1 AND 64),
        mode text NOT NULL CHECK (mode IN ('MOCK', 'META_TEST')),
        status text NOT NULL DEFAULT 'PENDING'
            CHECK (status IN ('PENDING', 'CONNECTED', 'DISCONNECTED', 'RESTRICTED', 'ERROR')),
        last_verified_at timestamptz,
        webhook_status text NOT NULL DEFAULT 'UNKNOWN'
            CHECK (webhook_status IN ('UNKNOWN', 'ACTIVE', 'ERROR')),
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        UNIQUE (mode, phone_number_id)
    )
    """,
    "CREATE INDEX whatsapp_accounts_page_idx ON app.whatsapp_accounts (tenant_id, created_at, id)",
    """
    CREATE TABLE app.contacts (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        full_name text NOT NULL CHECK (char_length(full_name) BETWEEN 1 AND 200),
        phone_e164 text CHECK (phone_e164 ~ '^\\+[1-9][0-9]{6,14}$'),
        external_reference text CHECK (char_length(external_reference) BETWEEN 1 AND 128),
        email text CHECK (email = lower(email)),
        status text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'ARCHIVED')),
        custom_attributes jsonb NOT NULL DEFAULT '{}',
        tags text[] NOT NULL DEFAULT '{}',
        last_interaction_at timestamptz,
        archived_at timestamptz,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        CHECK ((status = 'ARCHIVED') = (archived_at IS NOT NULL))
    )
    """,
    """
    CREATE UNIQUE INDEX contacts_phone_idx ON app.contacts (tenant_id, phone_e164)
        WHERE phone_e164 IS NOT NULL
    """,
    """
    CREATE UNIQUE INDEX contacts_reference_idx ON app.contacts (tenant_id, external_reference)
        WHERE external_reference IS NOT NULL
    """,
    "CREATE INDEX contacts_page_idx ON app.contacts (tenant_id, created_at, id)",
    """
    CREATE TABLE app.contact_identities (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        contact_id uuid NOT NULL,
        account_id uuid NOT NULL,
        kind text NOT NULL CHECK (kind IN ('PHONE', 'PROVIDER_USER_ID')),
        value text NOT NULL CHECK (char_length(value) BETWEEN 1 AND 160),
        first_seen_at timestamptz NOT NULL DEFAULT now(),
        last_seen_at timestamptz NOT NULL DEFAULT now(),
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        UNIQUE (tenant_id, account_id, kind, value),
        FOREIGN KEY (tenant_id, contact_id) REFERENCES app.contacts (tenant_id, id),
        FOREIGN KEY (tenant_id, account_id) REFERENCES app.whatsapp_accounts (tenant_id, id)
    )
    """,
    "CREATE INDEX contact_identities_contact_idx ON app.contact_identities (tenant_id, contact_id)",
    # Append-only ledger. Revoke wins on equal timestamps (ERD integrity rules).
    """
    CREATE TABLE app.contact_consents (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        contact_id uuid NOT NULL,
        channel text NOT NULL CHECK (channel IN ('WHATSAPP')),
        scope text NOT NULL CHECK (scope IN ('ALL', 'APPOINTMENT', 'ORDER_UPDATE',
            'CUSTOMER_CARE', 'CONSENTED_MARKETING')),
        action text NOT NULL CHECK (action IN ('GRANTED', 'REVOKED')),
        source text NOT NULL CHECK (char_length(source) BETWEEN 1 AND 80),
        evidence_ref text CHECK (char_length(evidence_ref) <= 256),
        occurred_at timestamptz NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        CHECK (action = 'GRANTED' OR scope = 'ALL'),
        FOREIGN KEY (tenant_id, contact_id) REFERENCES app.contacts (tenant_id, id)
    )
    """,
    """
    CREATE INDEX contact_consents_contact_idx
        ON app.contact_consents (tenant_id, contact_id, occurred_at, created_at)
    """,
    # A keyed hash, so an opt-out survives deletion of the contact without keeping the number.
    """
    CREATE TABLE app.suppressions (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        identifier_hash text NOT NULL CHECK (identifier_hash ~ '^[0-9a-f]{64}$'),
        reason text NOT NULL CHECK (reason IN ('OPT_OUT', 'MANUAL')),
        occurred_at timestamptz NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        UNIQUE (tenant_id, identifier_hash)
    )
    """,
    """
    CREATE TABLE app.conversations (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        account_id uuid NOT NULL,
        contact_id uuid NOT NULL,
        assigned_user_id uuid,
        status text NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'RESOLVED')),
        last_inbound_at timestamptz,
        last_read_at timestamptz,
        tags text[] NOT NULL DEFAULT '{}',
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        UNIQUE (tenant_id, account_id, contact_id),
        FOREIGN KEY (tenant_id, account_id) REFERENCES app.whatsapp_accounts (tenant_id, id),
        FOREIGN KEY (tenant_id, contact_id) REFERENCES app.contacts (tenant_id, id),
        FOREIGN KEY (tenant_id, assigned_user_id)
            REFERENCES app.tenant_members (tenant_id, user_id)
    )
    """,
    # Campaign columns arrive with the campaigns table in Sprint 3.
    f"""
    CREATE TABLE app.messages (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        account_id uuid NOT NULL,
        contact_id uuid NOT NULL,
        conversation_id uuid,
        direction text NOT NULL CHECK (direction IN ('INBOUND', 'OUTBOUND')),
        status text NOT NULL,
        provider_message_id text CHECK (char_length(provider_message_id) BETWEEN 1 AND 256),
        payload jsonb NOT NULL DEFAULT '{{}}',
        sent_at timestamptz,
        received_at timestamptz,
        attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
        last_error_code text CHECK (char_length(last_error_code) <= 64),
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        CHECK (
            (direction = 'INBOUND' AND status = 'RECEIVED' AND received_at IS NOT NULL)
            OR (direction = 'OUTBOUND' AND status IN ({MESSAGE_STATUSES}))
        ),
        FOREIGN KEY (tenant_id, account_id) REFERENCES app.whatsapp_accounts (tenant_id, id),
        FOREIGN KEY (tenant_id, contact_id) REFERENCES app.contacts (tenant_id, id),
        FOREIGN KEY (tenant_id, conversation_id) REFERENCES app.conversations (tenant_id, id)
    )
    """,
    """
    CREATE UNIQUE INDEX messages_provider_idx ON app.messages (account_id, provider_message_id)
        WHERE provider_message_id IS NOT NULL
    """,
    "CREATE INDEX messages_contact_idx ON app.messages (tenant_id, contact_id, created_at)",
    # Committed before every provider call (D8).
    """
    CREATE TABLE app.message_attempts (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        message_id uuid NOT NULL,
        attempt_no integer NOT NULL CHECK (attempt_no >= 1),
        started_at timestamptz NOT NULL DEFAULT now(),
        finished_at timestamptz,
        outcome text CHECK (outcome IN ('ACCEPTED', 'REJECTED', 'UNKNOWN')),
        error_code text CHECK (char_length(error_code) <= 64),
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        UNIQUE (tenant_id, message_id, attempt_no),
        CHECK ((outcome IS NULL) = (finished_at IS NULL)),
        FOREIGN KEY (tenant_id, message_id) REFERENCES app.messages (tenant_id, id)
    )
    """,
    # Append-only; the reducer derives message status without regressions.
    """
    CREATE TABLE app.message_events (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        message_id uuid NOT NULL,
        event_key text NOT NULL CHECK (char_length(event_key) BETWEEN 1 AND 256),
        type text NOT NULL CHECK (type IN ('ACCEPTED', 'SENT', 'DELIVERED', 'READ', 'FAILED')),
        occurred_at timestamptz NOT NULL,
        received_at timestamptz NOT NULL DEFAULT now(),
        details jsonb NOT NULL DEFAULT '{}',
        UNIQUE (tenant_id, id),
        UNIQUE (tenant_id, event_key),
        FOREIGN KEY (tenant_id, message_id) REFERENCES app.messages (tenant_id, id)
    )
    """,
    """
    CREATE INDEX message_events_message_idx
        ON app.message_events (tenant_id, message_id, occurred_at)
    """,
    """
    CREATE TABLE app.webhook_events (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        account_id uuid NOT NULL,
        event_key text NOT NULL CHECK (event_key ~ '^[0-9a-f]{64}$'),
        payload jsonb NOT NULL,
        processing_state text NOT NULL DEFAULT 'RECEIVED'
            CHECK (processing_state IN ('RECEIVED', 'PROCESSED', 'FAILED')),
        received_at timestamptz NOT NULL DEFAULT now(),
        processed_at timestamptz,
        UNIQUE (tenant_id, id),
        UNIQUE (tenant_id, account_id, event_key),
        CHECK ((processing_state = 'RECEIVED') = (processed_at IS NULL)),
        FOREIGN KEY (tenant_id, account_id) REFERENCES app.whatsapp_accounts (tenant_id, id)
    )
    """,
    """
    CREATE INDEX webhook_events_state_idx
        ON app.webhook_events (processing_state, received_at)
    """,
    """
    CREATE TABLE app.outbox_jobs (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        kind text NOT NULL CHECK (kind IN ('PROCESS_WEBHOOK', 'SEND_MESSAGE', 'VALIDATE_ACCOUNT')),
        message_id uuid,
        webhook_event_id uuid,
        account_id uuid,
        state text NOT NULL DEFAULT 'PENDING'
            CHECK (state IN ('PENDING', 'LEASED', 'DONE', 'FAILED')),
        available_at timestamptz NOT NULL DEFAULT now(),
        lease_until timestamptz,
        attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
        last_error text CHECK (char_length(last_error) <= 256),
        dedup_key text NOT NULL CHECK (char_length(dedup_key) BETWEEN 1 AND 256),
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        UNIQUE (tenant_id, dedup_key),
        CHECK ((state = 'LEASED') = (lease_until IS NOT NULL)),
        CHECK (
            (kind = 'PROCESS_WEBHOOK' AND webhook_event_id IS NOT NULL)
            OR (kind = 'SEND_MESSAGE' AND message_id IS NOT NULL)
            OR (kind = 'VALIDATE_ACCOUNT' AND account_id IS NOT NULL)
        ),
        FOREIGN KEY (tenant_id, message_id) REFERENCES app.messages (tenant_id, id),
        FOREIGN KEY (tenant_id, webhook_event_id) REFERENCES app.webhook_events (tenant_id, id),
        FOREIGN KEY (tenant_id, account_id) REFERENCES app.whatsapp_accounts (tenant_id, id)
    )
    """,
    """
    CREATE INDEX outbox_jobs_due_idx ON app.outbox_jobs (available_at)
        WHERE state IN ('PENDING', 'LEASED')
    """,
    # Global and unreadable by runtime roles (D11). Short retention via expires_at.
    """
    CREATE TABLE app.webhook_quarantine (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        payload jsonb NOT NULL,
        reason text NOT NULL CHECK (reason IN ('UNKNOWN_ACCOUNT')),
        received_at timestamptz NOT NULL DEFAULT now(),
        expires_at timestamptz NOT NULL
    )
    """,
)

CONSENT_GUARD = (
    """
    CREATE FUNCTION app.reject_future_consent() RETURNS trigger
    LANGUAGE plpgsql SET search_path = ''
    AS $$
    BEGIN
        IF NEW.occurred_at > now() + interval '1 minute' THEN
            RAISE EXCEPTION 'consent cannot be dated in the future' USING ERRCODE = 'AP002';
        END IF;
        RETURN NEW;
    END $$
    """,
    """
    CREATE TRIGGER reject_future_consent BEFORE INSERT ON app.contact_consents
        FOR EACH ROW EXECUTE FUNCTION app.reject_future_consent()
    """,
    """
    CREATE TRIGGER reject_future_suppression BEFORE INSERT ON app.suppressions
        FOR EACH ROW EXECUTE FUNCTION app.reject_future_consent()
    """,
)

# app_bootstrap lends these rights to the two functions below and nothing else.
BOOTSTRAP_ACCESS = (
    "GRANT SELECT ON app.whatsapp_accounts TO app_bootstrap",
    "GRANT SELECT, INSERT ON app.webhook_events TO app_bootstrap",
    "GRANT SELECT, INSERT, UPDATE (state, lease_until, attempts, updated_at)"
    " ON app.outbox_jobs TO app_bootstrap",
    "GRANT INSERT ON app.webhook_quarantine TO app_bootstrap",
    "CREATE POLICY bootstrap_read ON app.whatsapp_accounts FOR SELECT TO app_bootstrap"
    " USING (true)",
    "CREATE POLICY bootstrap_all ON app.webhook_events TO app_bootstrap"
    " USING (true) WITH CHECK (true)",
    "CREATE POLICY bootstrap_all ON app.outbox_jobs TO app_bootstrap"
    " USING (true) WITH CHECK (true)",
    "CREATE POLICY bootstrap_insert ON app.webhook_quarantine FOR INSERT TO app_bootstrap"
    " WITH CHECK (true)",
)

BOOTSTRAP_FUNCTIONS = (
    # Leases due jobs across tenants. An expired lease is claimed again; for a send, the
    # worker then finds the committed attempt and marks the message UNKNOWN (D8).
    """
    CREATE FUNCTION app.claim_outbox_jobs(p_limit integer, p_lease_seconds integer)
    RETURNS TABLE (id uuid, tenant_id uuid, kind text, attempts integer)
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
    AS $$
    BEGIN
        IF p_limit NOT BETWEEN 1 AND 100 OR p_lease_seconds NOT BETWEEN 5 AND 3600 THEN
            RAISE EXCEPTION 'invalid claim size or lease' USING ERRCODE = 'invalid_parameter_value';
        END IF;
        RETURN QUERY
        UPDATE app.outbox_jobs j
            SET state = 'LEASED',
                lease_until = now() + make_interval(secs => p_lease_seconds),
                attempts = j.attempts + 1,
                updated_at = now()
            WHERE j.id IN (
                SELECT d.id FROM app.outbox_jobs d
                WHERE d.available_at <= now()
                    AND (d.state = 'PENDING' OR (d.state = 'LEASED' AND d.lease_until < now()))
                ORDER BY d.available_at, d.id
                LIMIT p_limit
                FOR UPDATE SKIP LOCKED
            )
            RETURNING j.id, j.tenant_id, j.kind, j.attempts;
    END $$
    """,
    # Called after the signature check. Returns STORED, DUPLICATE or QUARANTINED only,
    # so the caller learns nothing about other tenants.
    """
    CREATE FUNCTION app.ingest_webhook(
        p_mode text, p_phone_number_id text, p_event_key text, p_payload jsonb
    ) RETURNS text
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
    AS $$
    DECLARE
        v_account record;
        v_event uuid;
    BEGIN
        SELECT a.id, a.tenant_id INTO v_account FROM app.whatsapp_accounts a
            WHERE a.mode = p_mode AND a.phone_number_id = p_phone_number_id;
        IF NOT FOUND THEN
            INSERT INTO app.webhook_quarantine (payload, reason, expires_at)
                VALUES (p_payload, 'UNKNOWN_ACCOUNT', now() + interval '30 days');
            RETURN 'QUARANTINED';
        END IF;
        INSERT INTO app.webhook_events (tenant_id, account_id, event_key, payload)
            VALUES (v_account.tenant_id, v_account.id, p_event_key, p_payload)
            ON CONFLICT (tenant_id, account_id, event_key) DO NOTHING
            RETURNING webhook_events.id INTO v_event;
        IF v_event IS NULL THEN
            RETURN 'DUPLICATE';
        END IF;
        INSERT INTO app.outbox_jobs (tenant_id, kind, webhook_event_id, dedup_key)
            VALUES (v_account.tenant_id, 'PROCESS_WEBHOOK', v_event, 'webhook:' || v_event);
        RETURN 'STORED';
    END $$
    """,
)

BOOTSTRAP_SIGNATURES = (
    "claim_outbox_jobs(integer, integer)",
    "ingest_webhook(text, text, text, jsonb)",
)

_TENANT = "tenant_id = app.current_tenant_id()"
_WORKER = f"{_TENANT} AND app.is_worker()"
_READERS = f"{_TENANT} AND app.member_role(tenant_id) IN ('OWNER', 'ADMIN', 'OPERATOR')"
_OWNER = f"{_TENANT} AND app.member_role(tenant_id) = 'OWNER'"

# Members reach only accounts in Sprint 1; contacts and messages get member policies with
# their endpoints in Sprint 2. Append-only tables get no UPDATE or DELETE.
API_ACCESS = (
    "GRANT SELECT, INSERT (tenant_id, label, waba_id, phone_number_id, mode),"
    " UPDATE (label, waba_id, status, last_verified_at, webhook_status, updated_at)"
    " ON app.whatsapp_accounts TO app_api",
    "GRANT SELECT, INSERT, UPDATE (full_name, phone_e164, last_interaction_at, updated_at)"
    " ON app.contacts TO app_api",
    "GRANT SELECT, INSERT, UPDATE (contact_id, last_seen_at, updated_at)"
    " ON app.contact_identities TO app_api",
    "GRANT SELECT, INSERT ON app.contact_consents TO app_api",
    "GRANT SELECT, INSERT ON app.suppressions TO app_api",
    "GRANT SELECT, INSERT, UPDATE (status, last_inbound_at, updated_at)"
    " ON app.conversations TO app_api",
    "GRANT SELECT, INSERT, UPDATE (status, provider_message_id, sent_at, attempt_count,"
    " last_error_code, updated_at) ON app.messages TO app_api",
    "GRANT SELECT, INSERT, UPDATE (finished_at, outcome, error_code, updated_at)"
    " ON app.message_attempts TO app_api",
    "GRANT SELECT, INSERT ON app.message_events TO app_api",
    "GRANT SELECT, UPDATE (processing_state, processed_at) ON app.webhook_events TO app_api",
    "GRANT SELECT, INSERT (tenant_id, kind, message_id, account_id, dedup_key),"
    " UPDATE (state, lease_until, available_at, last_error, updated_at)"
    " ON app.outbox_jobs TO app_api",
    *(
        f"CREATE POLICY worker_all ON app.{table} TO app_api"
        f" USING ({_WORKER}) WITH CHECK ({_WORKER})"
        for table in WORKER_TABLES
    ),
    f"CREATE POLICY read_members ON app.whatsapp_accounts FOR SELECT TO app_api USING ({_READERS})",
    f"CREATE POLICY insert_owner ON app.whatsapp_accounts FOR INSERT TO app_api"
    f" WITH CHECK ({_OWNER})",
    f"CREATE POLICY update_owner ON app.whatsapp_accounts FOR UPDATE TO app_api"
    f" USING ({_OWNER}) WITH CHECK ({_OWNER})",
    # The owner's validate request enqueues a job; it cannot read or change other jobs.
    f"CREATE POLICY enqueue_owner ON app.outbox_jobs FOR INSERT TO app_api"
    f" WITH CHECK ({_OWNER} AND kind = 'VALIDATE_ACCOUNT')",
    f"CREATE POLICY read_owner ON app.outbox_jobs FOR SELECT TO app_api USING ({_OWNER})",
)


def _run(*statements: str) -> None:
    for statement in statements:
        op.execute(statement)


def upgrade() -> None:
    _run(*CONTEXT_FUNCTIONS)
    _run(
        "REVOKE ALL ON FUNCTION app.is_worker() FROM PUBLIC",
        "GRANT EXECUTE ON FUNCTION app.is_worker() TO app_api, app_bootstrap",
    )
    _run(*CREATE_TABLES)
    for table in TABLES:
        _run(
            f"ALTER TABLE app.{table} ENABLE ROW LEVEL SECURITY",
            f"ALTER TABLE app.{table} FORCE ROW LEVEL SECURITY",
        )
    _run(*CONSENT_GUARD)
    _run(*BOOTSTRAP_ACCESS)

    # As in 0001: app_bootstrap creates its own functions, with CREATE only for this step.
    _run("GRANT CREATE ON SCHEMA app TO app_bootstrap", "SET ROLE app_bootstrap")
    _run(*BOOTSTRAP_FUNCTIONS)
    for signature in BOOTSTRAP_SIGNATURES:
        _run(
            f"REVOKE ALL ON FUNCTION app.{signature} FROM PUBLIC",
            f"GRANT EXECUTE ON FUNCTION app.{signature} TO app_api",
        )
    _run("SET ROLE app_owner", "REVOKE CREATE ON SCHEMA app FROM app_bootstrap")
    _run(*API_ACCESS)


def downgrade() -> None:
    # No policy here reads another table, so tables can go in reverse creation order.
    _run("SET ROLE app_bootstrap")
    for signature in reversed(BOOTSTRAP_SIGNATURES):
        _run(f"DROP FUNCTION app.{signature}")
    _run("SET ROLE app_owner")
    for table in reversed(TABLES):
        _run(f"DROP TABLE app.{table}")
    _run("DROP FUNCTION app.reject_future_consent()", "DROP FUNCTION app.is_worker()")
