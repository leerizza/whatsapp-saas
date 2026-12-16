"""Contacts, groups, templates and imports: the Sprint 2 schema

Revision ID: 0003
Revises: 0002

Decision D18 (contract v1.3.0) and D19 (the outbox gains the two references its new job
kinds need). This migration also adds the member policies that 0002 deferred to Sprint 2:
until now only the worker and the account endpoints reached the contact tables.

Reconciliation (FR-06) belongs to Sprint 5 and gets no tables here. No function is added,
so the privileged functions stay the five that 0001 and 0002 created.
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

# Creation order; downgrade drops them in reverse.
TABLES = (
    "contact_groups",
    "contact_group_members",
    "templates",
    "template_versions",
    "import_jobs",
    "import_job_errors",
)

# Tables the import and template jobs write inside the tenant of the claimed job.
WORKER_TABLES = ("templates", "template_versions", "import_jobs", "import_job_errors")

TEMPLATE_STATUSES = "'DRAFT', 'PENDING', 'APPROVED', 'REJECTED', 'PAUSED', 'DISABLED', 'ARCHIVED'"
IMPORT_STATES = "'UPLOADED', 'PROCESSING', 'PREVIEWED', 'COMMITTED', 'FAILED'"
OUTBOX_KINDS = (
    "'PROCESS_WEBHOOK', 'SEND_MESSAGE', 'VALIDATE_ACCOUNT',"
    " 'PREVIEW_IMPORT', 'COMMIT_IMPORT', 'SUBMIT_TEMPLATE', 'SYNC_TEMPLATES'"
)
# The kinds an owner or admin may enqueue from an endpoint in this sprint.
SPRINT_2_KINDS = "'PREVIEW_IMPORT', 'COMMIT_IMPORT', 'SUBMIT_TEMPLATE', 'SYNC_TEMPLATES'"

CREATE_TABLES = (
    """
    CREATE TABLE app.contact_groups (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 120),
        description text CHECK (char_length(description) <= 500),
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        UNIQUE (tenant_id, name)
    )
    """,
    "CREATE INDEX contact_groups_page_idx ON app.contact_groups (tenant_id, created_at, id)",
    """
    CREATE TABLE app.contact_group_members (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        group_id uuid NOT NULL,
        contact_id uuid NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        UNIQUE (tenant_id, group_id, contact_id),
        FOREIGN KEY (tenant_id, group_id) REFERENCES app.contact_groups (tenant_id, id)
            ON DELETE CASCADE,
        FOREIGN KEY (tenant_id, contact_id) REFERENCES app.contacts (tenant_id, id)
    )
    """,
    """
    CREATE INDEX contact_group_members_contact_idx
        ON app.contact_group_members (tenant_id, contact_id)
    """,
    # Deleting a group removes its membership rows and nothing else: contacts, consent
    # and message history never cascade.
    """
    CREATE TABLE app.templates (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        account_id uuid NOT NULL,
        name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 512 AND name ~ '^[a-z0-9_]+$'),
        language text NOT NULL CHECK (language ~ '^[a-z]{2,3}(_[A-Z]{2})?$'),
        category text NOT NULL CHECK (category IN ('UTILITY', 'MARKETING', 'AUTHENTICATION')),
        archived_at timestamptz,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        UNIQUE (tenant_id, account_id, name, language),
        FOREIGN KEY (tenant_id, account_id) REFERENCES app.whatsapp_accounts (tenant_id, id)
    )
    """,
    "CREATE INDEX templates_page_idx ON app.templates (tenant_id, created_at, id)",
    # One row per submitted shape. A new version is created rather than editing an
    # approved one, so a campaign can hold an immutable reference (FR-07).
    """
    CREATE TABLE app.template_versions (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        template_id uuid NOT NULL,
        version integer NOT NULL CHECK (version >= 1),
        provider_template_id text CHECK (char_length(provider_template_id) <= 128),
        components jsonb NOT NULL CHECK (jsonb_typeof(components) = 'array'),
        status text NOT NULL DEFAULT 'DRAFT'
            CHECK (status IN ("""
    + TEMPLATE_STATUSES
    + """)),
        provider_status_raw text CHECK (char_length(provider_status_raw) <= 128),
        synced_at timestamptz,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        UNIQUE (tenant_id, template_id, version),
        CHECK (status IN ('DRAFT', 'ARCHIVED') OR provider_template_id IS NOT NULL),
        FOREIGN KEY (tenant_id, template_id) REFERENCES app.templates (tenant_id, id)
    )
    """,
    # A file in private storage plus the mapping it was read with. The preview version
    # binds file, mapping and worksheet, so a commit cannot use a stale preview (TDD 4).
    """
    CREATE TABLE app.import_jobs (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        object_key text NOT NULL CHECK (char_length(object_key) BETWEEN 1 AND 512),
        file_sha256 text NOT NULL CHECK (file_sha256 ~ '^[0-9a-f]{64}$'),
        mapping jsonb NOT NULL DEFAULT '{}',
        worksheet text CHECK (char_length(worksheet) <= 128),
        state text NOT NULL DEFAULT 'UPLOADED'
            CHECK (state IN ("""
    + IMPORT_STATES
    + """)),
        preview_version text CHECK (preview_version ~ '^[0-9a-f]{64}$'),
        counts jsonb NOT NULL DEFAULT '{}',
        created_by uuid NOT NULL REFERENCES app.profiles (user_id),
        committed_at timestamptz,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        UNIQUE (tenant_id, object_key),
        CHECK ((state = 'COMMITTED') = (committed_at IS NOT NULL)),
        CHECK (state IN ('UPLOADED', 'PROCESSING', 'FAILED') OR preview_version IS NOT NULL)
    )
    """,
    "CREATE INDEX import_jobs_page_idx ON app.import_jobs (tenant_id, created_at, id)",
    # One row per rejected cell. safe_detail carries a reason, never the cell value.
    """
    CREATE TABLE app.import_job_errors (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        job_id uuid NOT NULL,
        row_number integer NOT NULL CHECK (row_number >= 1),
        field text NOT NULL CHECK (char_length(field) BETWEEN 1 AND 128),
        error_code text NOT NULL CHECK (char_length(error_code) BETWEEN 1 AND 64),
        safe_detail text CHECK (char_length(safe_detail) <= 256),
        created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        FOREIGN KEY (tenant_id, job_id) REFERENCES app.import_jobs (tenant_id, id)
            ON DELETE CASCADE
    )
    """,
    """
    CREATE INDEX import_job_errors_job_idx
        ON app.import_job_errors (tenant_id, job_id, row_number)
    """,
    # Filtering contacts by tag (FR-04) reads the array, not a prefix.
    "CREATE INDEX contacts_tags_idx ON app.contacts USING gin (tags)",
)


def _drop_check(probe: str) -> str:
    """Drop the one unnamed check on outbox_jobs whose definition contains `probe`.

    0002 created both checks without a name, and generated names must not be guessed.
    INTO STRICT fails the migration if the probe does not match exactly one constraint.
    """
    return f"""
    DO $$
    DECLARE
        v_name text;
    BEGIN
        SELECT conname INTO STRICT v_name FROM pg_catalog.pg_constraint
            WHERE conrelid = CAST('app.outbox_jobs' AS regclass)
                AND contype = 'c'
                AND position('{probe}' in pg_catalog.pg_get_constraintdef(oid)) > 0;
        EXECUTE 'ALTER TABLE app.outbox_jobs DROP CONSTRAINT '
            || pg_catalog.quote_ident(v_name);
    END $$
    """  # noqa: S608 - the probe is a literal from this module, never input


# D19: an import job and a template submission are neither a message, a webhook event nor
# an account, so the outbox needs a reference for each. Both are nullable and only the one
# matching the kind is required.
OUTBOX_CHANGES = (
    _drop_check("kind = ANY"),
    _drop_check("webhook_event_id IS NOT NULL"),
    "ALTER TABLE app.outbox_jobs ADD COLUMN import_job_id uuid",
    "ALTER TABLE app.outbox_jobs ADD COLUMN template_version_id uuid",
    "ALTER TABLE app.outbox_jobs ADD CONSTRAINT outbox_jobs_import_job_fkey"
    " FOREIGN KEY (tenant_id, import_job_id) REFERENCES app.import_jobs (tenant_id, id)",
    "ALTER TABLE app.outbox_jobs ADD CONSTRAINT outbox_jobs_template_version_fkey"
    " FOREIGN KEY (tenant_id, template_version_id)"
    " REFERENCES app.template_versions (tenant_id, id)",
    "ALTER TABLE app.outbox_jobs ADD CONSTRAINT outbox_jobs_kind_allowed"
    f" CHECK (kind IN ({OUTBOX_KINDS}))",
    """
    ALTER TABLE app.outbox_jobs ADD CONSTRAINT outbox_jobs_reference_matches_kind CHECK (
        (kind = 'PROCESS_WEBHOOK' AND webhook_event_id IS NOT NULL)
        OR (kind = 'SEND_MESSAGE' AND message_id IS NOT NULL)
        OR (kind IN ('VALIDATE_ACCOUNT', 'SYNC_TEMPLATES') AND account_id IS NOT NULL)
        OR (kind IN ('PREVIEW_IMPORT', 'COMMIT_IMPORT') AND import_job_id IS NOT NULL)
        OR (kind = 'SUBMIT_TEMPLATE' AND template_version_id IS NOT NULL)
    )
    """,
)

_TENANT = "tenant_id = app.current_tenant_id()"
_WORKER = f"{_TENANT} AND app.is_worker()"
_READERS = f"{_TENANT} AND app.member_role(tenant_id) IN ('OWNER', 'ADMIN', 'OPERATOR')"
_MANAGERS = f"{_TENANT} AND app.member_role(tenant_id) IN ('OWNER', 'ADMIN')"

# Viewers reach none of this: SECURITY keeps them to aggregates, with no raw contact data.
# Operators read contacts, groups and templates, because campaigns and the inbox need them,
# and may record an opt-out, which the contract allows them to do. Everything else that
# writes is owner or admin.
API_ACCESS = (
    "GRANT SELECT, INSERT (tenant_id, name, description),"
    " UPDATE (name, description, updated_at), DELETE ON app.contact_groups TO app_api",
    "GRANT SELECT, INSERT (tenant_id, group_id, contact_id), DELETE"
    " ON app.contact_group_members TO app_api",
    "GRANT SELECT, INSERT (tenant_id, account_id, name, language, category),"
    " UPDATE (category, archived_at, updated_at) ON app.templates TO app_api",
    "GRANT SELECT, INSERT (tenant_id, template_id, version, components, provider_template_id),"
    " UPDATE (provider_template_id, status, provider_status_raw, synced_at, updated_at)"
    " ON app.template_versions TO app_api",
    "GRANT SELECT,"
    " INSERT (tenant_id, object_key, file_sha256, mapping, worksheet, created_by),"
    " UPDATE (mapping, worksheet, state, preview_version, counts, committed_at, updated_at)"
    " ON app.import_jobs TO app_api",
    # A repeated preview replaces the previous rows, so the worker may delete them.
    "GRANT SELECT, INSERT, DELETE ON app.import_job_errors TO app_api",
    # The import worker writes the columns the webhook path never needed.
    "GRANT UPDATE (external_reference, email, status, custom_attributes, tags, archived_at)"
    " ON app.contacts TO app_api",
    "GRANT INSERT (import_job_id, template_version_id) ON app.outbox_jobs TO app_api",
    *(
        f"CREATE POLICY worker_all ON app.{table} TO app_api"
        f" USING ({_WORKER}) WITH CHECK ({_WORKER})"
        for table in WORKER_TABLES
    ),
    # Contacts and the ledgers 0002 created: members reach them from this sprint on.
    f"CREATE POLICY read_members ON app.contacts FOR SELECT TO app_api USING ({_READERS})",
    f"CREATE POLICY insert_managers ON app.contacts FOR INSERT TO app_api WITH CHECK ({_MANAGERS})",
    f"CREATE POLICY update_managers ON app.contacts FOR UPDATE TO app_api"
    f" USING ({_MANAGERS}) WITH CHECK ({_MANAGERS})",
    f"CREATE POLICY read_members ON app.contact_identities FOR SELECT TO app_api"
    f" USING ({_READERS})",
    # Operators read consent because a contact list shows its state; the history endpoint
    # itself stays owner and admin in the contract.
    f"CREATE POLICY read_members ON app.contact_consents FOR SELECT TO app_api USING ({_READERS})",
    f"CREATE POLICY insert_managers ON app.contact_consents FOR INSERT TO app_api"
    f" WITH CHECK ({_MANAGERS})",
    f"CREATE POLICY revoke_members ON app.contact_consents FOR INSERT TO app_api"
    f" WITH CHECK ({_READERS} AND action = 'REVOKED' AND scope = 'ALL')",
    f"CREATE POLICY insert_managers ON app.suppressions FOR INSERT TO app_api"
    f" WITH CHECK ({_MANAGERS})",
    f"CREATE POLICY revoke_members ON app.suppressions FOR INSERT TO app_api"
    f" WITH CHECK ({_READERS} AND reason = 'OPT_OUT')",
    # No SELECT on suppressions for members: a keyed hash is operational data, and the
    # worker checks it at dispatch. Nothing in the contract reads it back.
    f"CREATE POLICY read_members ON app.contact_groups FOR SELECT TO app_api USING ({_READERS})",
    f"CREATE POLICY write_managers ON app.contact_groups TO app_api"
    f" USING ({_MANAGERS}) WITH CHECK ({_MANAGERS})",
    f"CREATE POLICY read_members ON app.contact_group_members FOR SELECT TO app_api"
    f" USING ({_READERS})",
    f"CREATE POLICY write_managers ON app.contact_group_members TO app_api"
    f" USING ({_MANAGERS}) WITH CHECK ({_MANAGERS})",
    f"CREATE POLICY read_members ON app.templates FOR SELECT TO app_api USING ({_READERS})",
    f"CREATE POLICY write_managers ON app.templates TO app_api"
    f" USING ({_MANAGERS}) WITH CHECK ({_MANAGERS})",
    f"CREATE POLICY read_members ON app.template_versions FOR SELECT TO app_api USING ({_READERS})",
    f"CREATE POLICY write_managers ON app.template_versions TO app_api"
    f" USING ({_MANAGERS}) WITH CHECK ({_MANAGERS})",
    f"CREATE POLICY read_managers ON app.import_jobs FOR SELECT TO app_api USING ({_MANAGERS})",
    f"CREATE POLICY write_managers ON app.import_jobs TO app_api"
    f" USING ({_MANAGERS}) WITH CHECK ({_MANAGERS})",
    f"CREATE POLICY read_managers ON app.import_job_errors FOR SELECT TO app_api"
    f" USING ({_MANAGERS})",
    # The endpoints enqueue their own work and read only the kinds they enqueue.
    f"CREATE POLICY enqueue_managers ON app.outbox_jobs FOR INSERT TO app_api"
    f" WITH CHECK ({_MANAGERS} AND kind IN ({SPRINT_2_KINDS}))",
    f"CREATE POLICY read_managers ON app.outbox_jobs FOR SELECT TO app_api"
    f" USING ({_MANAGERS} AND kind IN ({SPRINT_2_KINDS}))",
)

# Policies added to tables that 0002 created, dropped by name on the way down.
POLICIES_ON_OLDER_TABLES = (
    ("contacts", ("read_members", "insert_managers", "update_managers")),
    ("contact_identities", ("read_members",)),
    ("contact_consents", ("read_members", "insert_managers", "revoke_members")),
    ("suppressions", ("insert_managers", "revoke_members")),
    ("outbox_jobs", ("enqueue_managers", "read_managers")),
)

REVOKE_ON_OLDER_TABLES = (
    "REVOKE UPDATE (external_reference, email, status, custom_attributes, tags, archived_at)"
    " ON app.contacts FROM app_api",
    "REVOKE INSERT (import_job_id, template_version_id) ON app.outbox_jobs FROM app_api",
)

# Restores exactly what 0002 created, without names, so a second upgrade finds the shape
# its probes expect. Queued work of the four kinds this migration added is deleted first:
# the features that produce it are going away with the tables it points at, and 0002's
# narrow check would otherwise be refused by those rows. FORCE row level security applies
# to the table owner too, so the delete needs it lifted for the length of that statement.
OUTBOX_RESTORE = (
    "ALTER TABLE app.outbox_jobs NO FORCE ROW LEVEL SECURITY",
    f"DELETE FROM app.outbox_jobs WHERE kind IN ({SPRINT_2_KINDS})",  # noqa: S608 - fixed list
    "ALTER TABLE app.outbox_jobs FORCE ROW LEVEL SECURITY",
    "ALTER TABLE app.outbox_jobs DROP CONSTRAINT outbox_jobs_reference_matches_kind",
    "ALTER TABLE app.outbox_jobs DROP CONSTRAINT outbox_jobs_kind_allowed",
    "ALTER TABLE app.outbox_jobs DROP CONSTRAINT outbox_jobs_template_version_fkey",
    "ALTER TABLE app.outbox_jobs DROP CONSTRAINT outbox_jobs_import_job_fkey",
    "ALTER TABLE app.outbox_jobs DROP COLUMN template_version_id",
    "ALTER TABLE app.outbox_jobs DROP COLUMN import_job_id",
    "ALTER TABLE app.outbox_jobs ADD CHECK (kind IN ('PROCESS_WEBHOOK', 'SEND_MESSAGE',"
    " 'VALIDATE_ACCOUNT'))",
    """
    ALTER TABLE app.outbox_jobs ADD CHECK (
        (kind = 'PROCESS_WEBHOOK' AND webhook_event_id IS NOT NULL)
        OR (kind = 'SEND_MESSAGE' AND message_id IS NOT NULL)
        OR (kind = 'VALIDATE_ACCOUNT' AND account_id IS NOT NULL)
    )
    """,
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
    _run(*OUTBOX_CHANGES)
    _run(*API_ACCESS)


def downgrade() -> None:
    for table, policies in POLICIES_ON_OLDER_TABLES:
        for policy in policies:
            _run(f"DROP POLICY {policy} ON app.{table}")
    _run(*REVOKE_ON_OLDER_TABLES)
    _run(*OUTBOX_RESTORE)
    _run("DROP INDEX app.contacts_tags_idx")
    for table in reversed(TABLES):
        _run(f"DROP TABLE app.{table}")
