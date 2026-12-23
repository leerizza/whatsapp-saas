"""Campaign drafts, audience snapshots, quotes, rates and limits: Sprint 3 slice 3.1

Revision ID: 0007
Revises: 0006

Plan `docs/plans/SPRINT_3_PLAN.md`, decisions D27 to D30. Launch and dispatch (slice 3.2)
add their own outbox kind and worker writes; nothing here sends or reserves money.

- `pricing_rates` is global and read-only to the API. Rows come from reviewed migrations
  only, and a trigger refuses overlapping effective intervals (ERD). The seeded rows are a
  labelled synthetic MOCK tariff (D28), never a Meta price.
- `workspace_limits` holds the monthly limit, the frequency cap and the quiet hours (D27).
  Reservations can never pass the limit: a check enforces it in the database too.
- `messages` gains its campaign references now, so the frequency cap can be counted and
  slice 3.2 only has to write them.
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

TABLES = (
    "pricing_rates",
    "workspace_limits",
    "campaigns",
    "campaign_groups",
    "campaign_quotes",
    "campaign_recipients",
    "usage_records",
)
WORKER_TABLES = (
    "workspace_limits",
    "campaigns",
    "campaign_groups",
    "campaign_quotes",
    "campaign_recipients",
    "usage_records",
)

CAMPAIGN_STATUSES = (
    "'DRAFT', 'VALIDATING', 'READY', 'SCHEDULED', 'RUNNING', 'PAUSED', 'CANCELLED', 'FAILED',"
    " 'COMPLETED', 'COMPLETED_WITH_ERRORS'"
)
PURPOSES = "'APPOINTMENT', 'ORDER_UPDATE', 'CUSTOMER_CARE', 'CONSENTED_MARKETING'"
EXCLUSIONS = (
    "'INVALID_NUMBER', 'OPTED_OUT', 'NO_CONSENT_FOR_PURPOSE', 'FREQUENCY_CAP', 'ARCHIVED',"
    " 'MISSING_VARIABLE'"
)
_HHMM = "'^([01][0-9]|2[0-3]):[0-5][0-9]$'"

CREATE_TABLES = (
    """
    CREATE TABLE app.pricing_rates (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        country text NOT NULL CHECK (country ~ '^([A-Z]{2}|[*])$'),
        category text NOT NULL CHECK (category IN ('UTILITY', 'MARKETING', 'AUTHENTICATION')),
        currency text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
        amount numeric(18, 6) NOT NULL CHECK (amount >= 0),
        version text NOT NULL CHECK (char_length(version) BETWEEN 1 AND 64),
        effective_from timestamptz NOT NULL,
        effective_to timestamptz,
        source_ref text NOT NULL CHECK (char_length(source_ref) BETWEEN 1 AND 256),
        mode text NOT NULL CHECK (mode IN ('MOCK', 'META')),
        created_at timestamptz NOT NULL DEFAULT now(),
        CHECK (effective_to IS NULL OR effective_to > effective_from),
        CHECK (country <> '*' OR mode = 'MOCK')
    )
    """,
    """
    CREATE INDEX pricing_rates_lookup_idx
        ON app.pricing_rates (mode, category, currency, country, effective_from)
    """,
    """
    CREATE TABLE app.workspace_limits (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        period_start timestamptz NOT NULL,
        period_end timestamptz NOT NULL,
        currency text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
        limit_minor bigint NOT NULL CHECK (limit_minor >= 0),
        reserved_minor bigint NOT NULL DEFAULT 0 CHECK (reserved_minor >= 0),
        settled_minor bigint NOT NULL DEFAULT 0 CHECK (settled_minor >= 0),
        frequency_cap integer NOT NULL DEFAULT 1 CHECK (frequency_cap BETWEEN 1 AND 100),
        timezone text NOT NULL CHECK (char_length(timezone) BETWEEN 1 AND 64),
        quiet_hours jsonb NOT NULL DEFAULT '{"start": "21:00", "end": "08:00"}',
        updated_by uuid NOT NULL REFERENCES app.profiles (user_id),
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        UNIQUE (tenant_id, period_start, currency),
        CHECK (period_end > period_start),
        CHECK (reserved_minor + settled_minor <= limit_minor),
        CHECK (quiet_hours ->> 'start' ~ """
    + _HHMM
    + """ AND quiet_hours ->> 'end' ~ """
    + _HHMM
    + """)
    )
    """,
    """
    CREATE TABLE app.campaigns (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        account_id uuid NOT NULL,
        template_version_id uuid NOT NULL,
        name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 120),
        purpose text NOT NULL CHECK (purpose IN ("""
    + PURPOSES
    + """)),
        status text NOT NULL DEFAULT 'DRAFT' CHECK (status IN ("""
    + CAMPAIGN_STATUSES
    + """)),
        revision integer NOT NULL DEFAULT 1 CHECK (revision >= 1),
        audience_filter jsonb NOT NULL DEFAULT '{}'
            CHECK (jsonb_typeof(audience_filter) = 'object'),
        variable_mapping jsonb NOT NULL DEFAULT '{}'
            CHECK (jsonb_typeof(variable_mapping) = 'object'),
        schedule_at timestamptz,
        preview_hash text CHECK (preview_hash ~ '^[0-9a-f]{64}$'),
        currency text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
        budget_minor bigint NOT NULL CHECK (budget_minor >= 0),
        approved_by uuid REFERENCES app.profiles (user_id),
        approved_at timestamptz,
        created_by uuid NOT NULL REFERENCES app.profiles (user_id),
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
        -- A confirmed scope carries its approval (contract: confirm moves to READY).
        CHECK (status NOT IN ('READY', 'SCHEDULED', 'RUNNING', 'PAUSED', 'COMPLETED',
            'COMPLETED_WITH_ERRORS') OR approved_by IS NOT NULL),
        FOREIGN KEY (tenant_id, account_id) REFERENCES app.whatsapp_accounts (tenant_id, id),
        FOREIGN KEY (tenant_id, template_version_id)
            REFERENCES app.template_versions (tenant_id, id)
    )
    """,
    "CREATE INDEX campaigns_page_idx ON app.campaigns (tenant_id, created_at, id)",
    # Deleting a group takes it out of drafts. A changed audience gives a different preview
    # hash, so a draft confirmed on the old audience is refused (UAT-023); a confirmed
    # campaign keeps its frozen recipients.
    """
    CREATE TABLE app.campaign_groups (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        campaign_id uuid NOT NULL,
        group_id uuid NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        UNIQUE (tenant_id, campaign_id, group_id),
        FOREIGN KEY (tenant_id, campaign_id) REFERENCES app.campaigns (tenant_id, id)
            ON DELETE CASCADE,
        FOREIGN KEY (tenant_id, group_id) REFERENCES app.contact_groups (tenant_id, id)
            ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE app.campaign_quotes (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        campaign_id uuid NOT NULL,
        revision integer NOT NULL CHECK (revision >= 1),
        currency text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
        estimated_minor bigint CHECK (estimated_minor >= 0),
        rate_version text CHECK (char_length(rate_version) <= 64),
        recipient_count integer NOT NULL CHECK (recipient_count >= 0),
        expires_at timestamptz NOT NULL,
        is_mock boolean NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        CHECK ((estimated_minor IS NULL) = (rate_version IS NULL)),
        FOREIGN KEY (tenant_id, campaign_id) REFERENCES app.campaigns (tenant_id, id)
            ON DELETE CASCADE
    )
    """,
    """
    CREATE INDEX campaign_quotes_campaign_idx
        ON app.campaign_quotes (tenant_id, campaign_id, revision)
    """,
    # The audience frozen by a confirmation, one row per contact and revision. Excluded
    # contacts are kept with their reason, so the results can explain who was left out.
    """
    CREATE TABLE app.campaign_recipients (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        campaign_id uuid NOT NULL,
        contact_id uuid NOT NULL,
        snapshot_revision integer NOT NULL CHECK (snapshot_revision >= 1),
        variables jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(variables) = 'object'),
        eligibility text NOT NULL CHECK (eligibility IN ('ELIGIBLE', 'EXCLUDED')),
        skip_reason text CHECK (skip_reason IN ("""
    + EXCLUSIONS
    + """)),
        created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        UNIQUE (tenant_id, campaign_id, contact_id, snapshot_revision),
        CHECK ((eligibility = 'ELIGIBLE') = (skip_reason IS NULL)),
        FOREIGN KEY (tenant_id, campaign_id) REFERENCES app.campaigns (tenant_id, id)
            ON DELETE CASCADE,
        FOREIGN KEY (tenant_id, contact_id) REFERENCES app.contacts (tenant_id, id)
    )
    """,
    # The money ledger (D7). The balance lives in workspace_limits; this is the audit trail.
    """
    CREATE TABLE app.usage_records (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        message_id uuid NOT NULL,
        kind text NOT NULL CHECK (kind IN ('RESERVE', 'RELEASE', 'ACTUAL')),
        amount_minor bigint NOT NULL CHECK (amount_minor >= 0),
        currency text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
        pricing_rate_id uuid REFERENCES app.pricing_rates (id),
        source_ref text CHECK (char_length(source_ref) <= 256),
        event_key text NOT NULL CHECK (char_length(event_key) BETWEEN 1 AND 256),
        created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        UNIQUE (tenant_id, event_key),
        FOREIGN KEY (tenant_id, message_id) REFERENCES app.messages (tenant_id, id)
    )
    """,
)

RATE_GUARD = (
    """
    CREATE FUNCTION app.reject_overlapping_rate() RETURNS trigger
    LANGUAGE plpgsql SET search_path = ''
    AS $$
    BEGIN
        IF EXISTS (
            SELECT 1 FROM app.pricing_rates r
            WHERE r.id <> NEW.id AND r.mode = NEW.mode AND r.country = NEW.country
                AND r.category = NEW.category AND r.currency = NEW.currency
                AND tstzrange(r.effective_from, r.effective_to)
                    && tstzrange(NEW.effective_from, NEW.effective_to)
        ) THEN
            RAISE EXCEPTION 'pricing rate overlaps another effective interval'
                USING ERRCODE = 'AP003';
        END IF;
        RETURN NEW;
    END $$
    """,
    """
    CREATE TRIGGER reject_overlapping_rate BEFORE INSERT OR UPDATE ON app.pricing_rates
        FOR EACH ROW EXECUTE FUNCTION app.reject_overlapping_rate()
    """,
)

# A labelled synthetic tariff for MOCK only (D28): amounts are minor units per message. The
# '*' country is allowed for MOCK alone, so no real-money mode can match it.
MOCK_TARIFF = (
    """
    INSERT INTO app.pricing_rates
        (country, category, currency, amount, version, effective_from, source_ref, mode)
    VALUES
        ('*', 'UTILITY', 'IDR', 30000, 'mock-1', '2026-01-01', 'synthetic MOCK tariff', 'MOCK'),
        ('*', 'MARKETING', 'IDR', 60000, 'mock-1', '2026-01-01', 'synthetic MOCK tariff', 'MOCK'),
        ('*', 'UTILITY', 'USD', 2, 'mock-1', '2026-01-01', 'synthetic MOCK tariff', 'MOCK'),
        ('*', 'MARKETING', 'USD', 4, 'mock-1', '2026-01-01', 'synthetic MOCK tariff', 'MOCK')
    """,
)

MESSAGE_CHANGES = (
    "ALTER TABLE app.messages ADD COLUMN campaign_id uuid",
    "ALTER TABLE app.messages ADD COLUMN campaign_recipient_id uuid",
    "ALTER TABLE app.messages ADD CONSTRAINT messages_campaign_fkey"
    " FOREIGN KEY (tenant_id, campaign_id) REFERENCES app.campaigns (tenant_id, id)",
    "ALTER TABLE app.messages ADD CONSTRAINT messages_campaign_recipient_fkey"
    " FOREIGN KEY (tenant_id, campaign_recipient_id)"
    " REFERENCES app.campaign_recipients (tenant_id, id)",
    "ALTER TABLE app.messages ADD CONSTRAINT messages_campaign_outbound"
    " CHECK (campaign_id IS NULL OR direction = 'OUTBOUND')",
    # One outbound campaign message per campaign and contact (D8, ERD).
    "CREATE UNIQUE INDEX messages_campaign_recipient_idx ON app.messages"
    " (tenant_id, campaign_recipient_id) WHERE campaign_recipient_id IS NOT NULL",
    "CREATE UNIQUE INDEX messages_campaign_contact_idx ON app.messages"
    " (tenant_id, campaign_id, contact_id) WHERE campaign_id IS NOT NULL",
)

_TENANT = "tenant_id = app.current_tenant_id()"
_WORKER = f"{_TENANT} AND app.is_worker()"
_READERS = f"{_TENANT} AND app.member_role(tenant_id) IN ('OWNER', 'ADMIN', 'OPERATOR')"
_MANAGERS = f"{_TENANT} AND app.member_role(tenant_id) IN ('OWNER', 'ADMIN')"
_OWNER = f"{_TENANT} AND app.member_role(tenant_id) = 'OWNER'"

# Owner, admin and operator build drafts; only owner and admin confirm, which is the one
# write that sets approved_by and freezes recipients (contract x-roles, SECURITY). Viewers
# reach none of it. The limit is the owner's alone.
API_ACCESS = (
    "GRANT SELECT ON app.pricing_rates TO app_api",
    "CREATE POLICY read_all ON app.pricing_rates FOR SELECT TO app_api USING (true)",
    "GRANT SELECT,"
    " INSERT (tenant_id, period_start, period_end, currency, limit_minor, frequency_cap,"
    " timezone, quiet_hours, updated_by),"
    " UPDATE (limit_minor, frequency_cap, quiet_hours, updated_by, updated_at)"
    " ON app.workspace_limits TO app_api",
    "GRANT SELECT,"
    " INSERT (tenant_id, account_id, template_version_id, name, purpose, audience_filter,"
    " variable_mapping, currency, budget_minor, created_by),"
    " UPDATE (account_id, template_version_id, name, purpose, status, revision,"
    " audience_filter, variable_mapping, schedule_at, preview_hash, currency, budget_minor,"
    " approved_by, approved_at, updated_at)"
    " ON app.campaigns TO app_api",
    "GRANT SELECT, INSERT (tenant_id, campaign_id, group_id), DELETE"
    " ON app.campaign_groups TO app_api",
    "GRANT SELECT,"
    " INSERT (tenant_id, campaign_id, revision, currency, estimated_minor, rate_version,"
    " recipient_count, expires_at, is_mock)"
    " ON app.campaign_quotes TO app_api",
    "GRANT SELECT,"
    " INSERT (tenant_id, campaign_id, contact_id, snapshot_revision, variables, eligibility,"
    " skip_reason)"
    " ON app.campaign_recipients TO app_api",
    "GRANT SELECT, INSERT ON app.usage_records TO app_api",
    "GRANT SELECT (campaign_id, campaign_recipient_id),"
    " INSERT (campaign_id, campaign_recipient_id) ON app.messages TO app_api",
    *(
        f"CREATE POLICY worker_all ON app.{table} TO app_api"
        f" USING ({_WORKER}) WITH CHECK ({_WORKER})"
        for table in WORKER_TABLES
    ),
    f"CREATE POLICY read_members ON app.workspace_limits FOR SELECT TO app_api USING ({_READERS})",
    f"CREATE POLICY write_owner ON app.workspace_limits TO app_api"
    f" USING ({_OWNER}) WITH CHECK ({_OWNER})",
    f"CREATE POLICY read_members ON app.campaigns FOR SELECT TO app_api USING ({_READERS})",
    f"CREATE POLICY insert_members ON app.campaigns FOR INSERT TO app_api"
    f" WITH CHECK ({_READERS} AND approved_by IS NULL)",
    # Operators start and pause approved campaigns in slice 3.2, so an update cannot be
    # refused for carrying an approval. Who may confirm is checked by the endpoint, and the
    # frozen recipients it writes are owner and admin only below.
    f"CREATE POLICY update_members ON app.campaigns FOR UPDATE TO app_api"
    f" USING ({_READERS}) WITH CHECK ({_READERS})",
    f"CREATE POLICY read_members ON app.campaign_groups FOR SELECT TO app_api USING ({_READERS})",
    f"CREATE POLICY write_members ON app.campaign_groups TO app_api"
    f" USING ({_READERS}) WITH CHECK ({_READERS})",
    f"CREATE POLICY read_members ON app.campaign_quotes FOR SELECT TO app_api USING ({_READERS})",
    f"CREATE POLICY insert_members ON app.campaign_quotes FOR INSERT TO app_api"
    f" WITH CHECK ({_READERS})",
    f"CREATE POLICY read_members ON app.campaign_recipients FOR SELECT TO app_api"
    f" USING ({_READERS})",
    f"CREATE POLICY insert_managers ON app.campaign_recipients FOR INSERT TO app_api"
    f" WITH CHECK ({_MANAGERS})",
    f"CREATE POLICY read_managers ON app.usage_records FOR SELECT TO app_api USING ({_MANAGERS})",
    # Campaign results and the frequency cap read messages; viewers never do (SECURITY).
    f"CREATE POLICY read_members ON app.messages FOR SELECT TO app_api USING ({_READERS})",
)


def _run(*statements: str) -> None:
    for statement in statements:
        op.execute(statement)


def upgrade() -> None:
    _run(*CREATE_TABLES)
    for table in TABLES:
        _run(
            f"ALTER TABLE app.{table} ENABLE ROW LEVEL SECURITY",
            f"ALTER TABLE app.{table} FORCE ROW LEVEL SECURITY",
        )
    # Migrations run as app_owner, the only role that writes rates; the overlap trigger
    # needs to see every row, which forced RLS would otherwise hide from it.
    _run(
        "CREATE POLICY migrations_all ON app.pricing_rates TO app_owner"
        " USING (true) WITH CHECK (true)"
    )
    _run(*RATE_GUARD)
    _run(*MOCK_TARIFF)
    _run(*MESSAGE_CHANGES)
    _run(*API_ACCESS)


def downgrade() -> None:
    _run(
        "DROP POLICY read_members ON app.messages",
        "REVOKE SELECT (campaign_id, campaign_recipient_id),"
        " INSERT (campaign_id, campaign_recipient_id) ON app.messages FROM app_api",
        "DROP INDEX app.messages_campaign_contact_idx",
        "DROP INDEX app.messages_campaign_recipient_idx",
        "ALTER TABLE app.messages DROP CONSTRAINT messages_campaign_outbound",
        "ALTER TABLE app.messages DROP CONSTRAINT messages_campaign_recipient_fkey",
        "ALTER TABLE app.messages DROP CONSTRAINT messages_campaign_fkey",
        "ALTER TABLE app.messages DROP COLUMN campaign_recipient_id",
        "ALTER TABLE app.messages DROP COLUMN campaign_id",
    )
    for table in reversed(TABLES):
        _run(f"DROP TABLE app.{table}")
    _run("DROP FUNCTION app.reject_overlapping_rate()")
