"""Campaign launch and dispatch: Sprint 3 slice 3.2

Revision ID: 0008
Revises: 0007

Plan `docs/plans/SPRINT_3_PLAN.md`, decisions D27 to D30 and D32.

- `RUN_CAMPAIGN` is the outbox kind that launches a campaign, hands paused work back to
  the queue and cancels what was not sent. Only the worker writes messages, so the API
  enqueues this job instead of writing them. A scheduled campaign's job is simply due at
  `schedule_at`: the outbox is the scheduler, claimed with SKIP LOCKED as before.
- `campaigns` gains `status_reason` (why the worker or a person paused it, or why it
  ended), `launched_at` (messages exist) and `completed_at`.
- `usage_records.limit_id` names the period row a reservation was taken from, so a
  release returns the money to that same row even after the month or timezone changes.
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

_TENANT = "tenant_id = app.current_tenant_id()"
_READERS = f"{_TENANT} AND app.member_role(tenant_id) IN ('OWNER', 'ADMIN', 'OPERATOR')"

KINDS = (
    "'PROCESS_WEBHOOK', 'SEND_MESSAGE', 'VALIDATE_ACCOUNT', 'PREVIEW_IMPORT', 'COMMIT_IMPORT',"
    " 'SUBMIT_TEMPLATE', 'SYNC_TEMPLATES', 'INSPECT_IMPORT'"
)
REASONS = (
    "'MANUAL', 'ACCOUNT_NOT_CONNECTED', 'TEMPLATE_NOT_APPROVED', 'BUDGET_LIMIT_MISSING',"
    " 'BUDGET_EXHAUSTED', 'CAMPAIGN_BUDGET_EXHAUSTED', 'RATE_MISSING'"
)


def _outbox(extra_kind: str, extra_reference: str) -> tuple[str, ...]:
    return (
        "ALTER TABLE app.outbox_jobs DROP CONSTRAINT outbox_jobs_kind_allowed",
        "ALTER TABLE app.outbox_jobs ADD CONSTRAINT outbox_jobs_kind_allowed"
        f" CHECK (kind IN ({KINDS}{extra_kind}))",
        "ALTER TABLE app.outbox_jobs DROP CONSTRAINT outbox_jobs_reference_matches_kind",
        f"""
        ALTER TABLE app.outbox_jobs ADD CONSTRAINT outbox_jobs_reference_matches_kind CHECK (
            (kind = 'PROCESS_WEBHOOK' AND webhook_event_id IS NOT NULL)
            OR (kind = 'SEND_MESSAGE' AND message_id IS NOT NULL)
            OR (kind IN ('VALIDATE_ACCOUNT', 'SYNC_TEMPLATES') AND account_id IS NOT NULL)
            OR (kind IN ('PREVIEW_IMPORT', 'COMMIT_IMPORT', 'INSPECT_IMPORT')
                AND import_job_id IS NOT NULL)
            OR (kind = 'SUBMIT_TEMPLATE' AND template_version_id IS NOT NULL)
            {extra_reference}
        )
        """,
    )


UPGRADE = (
    "ALTER TABLE app.outbox_jobs ADD COLUMN campaign_id uuid",
    "ALTER TABLE app.outbox_jobs ADD CONSTRAINT outbox_jobs_campaign_fkey"
    " FOREIGN KEY (tenant_id, campaign_id) REFERENCES app.campaigns (tenant_id, id)",
    *_outbox(", 'RUN_CAMPAIGN'", "OR (kind = 'RUN_CAMPAIGN' AND campaign_id IS NOT NULL)"),
    # A scheduled campaign's job is due at its schedule_at.
    "GRANT INSERT (campaign_id, available_at), SELECT (campaign_id) ON app.outbox_jobs TO app_api",
    # Quiet hours hand a claimed job back without spending its attempt (D27); the worker
    # policy is still the only one that updates outbox rows.
    "GRANT UPDATE (attempts) ON app.outbox_jobs TO app_api",
    # Owners, admins and operators start, pause, resume and cancel (contract x-roles).
    "CREATE POLICY enqueue_campaigns ON app.outbox_jobs FOR INSERT TO app_api"
    f" WITH CHECK ({_READERS} AND kind = 'RUN_CAMPAIGN')",
    "ALTER TABLE app.campaigns ADD COLUMN status_reason text"
    f" CONSTRAINT campaigns_status_reason_check CHECK (status_reason IN ({REASONS}))",
    "ALTER TABLE app.campaigns ADD COLUMN launched_at timestamptz",
    "ALTER TABLE app.campaigns ADD COLUMN completed_at timestamptz",
    "ALTER TABLE app.campaigns ADD CONSTRAINT campaigns_completed_is_final CHECK ("
    " (completed_at IS NOT NULL)"
    " = (status IN ('COMPLETED', 'COMPLETED_WITH_ERRORS', 'CANCELLED', 'FAILED')))",
    "GRANT UPDATE (status_reason, launched_at, completed_at) ON app.campaigns TO app_api",
    "ALTER TABLE app.usage_records ADD COLUMN limit_id uuid NOT NULL",
    "ALTER TABLE app.usage_records ADD CONSTRAINT usage_records_limit_fkey"
    " FOREIGN KEY (tenant_id, limit_id) REFERENCES app.workspace_limits (tenant_id, id)",
    "CREATE INDEX usage_records_message_idx ON app.usage_records (tenant_id, message_id)",
    # Only the worker moves these; write_owner never reaches them because the API's
    # limit statement names its own columns (repositories/campaigns.py save_limit).
    "GRANT UPDATE (reserved_minor, settled_minor) ON app.workspace_limits TO app_api",
    # The preview counts the frequency cap as dispatch does, from first attempts (D27);
    # attempts hold timings and outcomes, no content.
    f"CREATE POLICY read_members ON app.message_attempts FOR SELECT TO app_api USING ({_READERS})",
    "CREATE INDEX messages_campaign_page_idx ON app.messages (tenant_id, campaign_id,"
    " created_at, id) WHERE campaign_id IS NOT NULL",
)

DOWNGRADE = (
    "DROP INDEX app.messages_campaign_page_idx",
    "DROP POLICY read_members ON app.message_attempts",
    "REVOKE UPDATE (reserved_minor, settled_minor) ON app.workspace_limits FROM app_api",
    "DROP INDEX app.usage_records_message_idx",
    "ALTER TABLE app.usage_records DROP COLUMN limit_id",
    "REVOKE UPDATE (status_reason, launched_at, completed_at) ON app.campaigns FROM app_api",
    "ALTER TABLE app.campaigns DROP CONSTRAINT campaigns_completed_is_final",
    "ALTER TABLE app.campaigns DROP COLUMN completed_at",
    "ALTER TABLE app.campaigns DROP COLUMN launched_at",
    "ALTER TABLE app.campaigns DROP COLUMN status_reason",
    "DROP POLICY enqueue_campaigns ON app.outbox_jobs",
    "REVOKE UPDATE (attempts) ON app.outbox_jobs FROM app_api",
    "REVOKE INSERT (campaign_id, available_at), SELECT (campaign_id) ON app.outbox_jobs"
    " FROM app_api",
    # Queued campaign jobs go with the kind. FORCE applies to the table owner too.
    "ALTER TABLE app.outbox_jobs NO FORCE ROW LEVEL SECURITY",
    "DELETE FROM app.outbox_jobs WHERE kind = 'RUN_CAMPAIGN'",
    "ALTER TABLE app.outbox_jobs FORCE ROW LEVEL SECURITY",
    *_outbox("", ""),
    "ALTER TABLE app.outbox_jobs DROP COLUMN campaign_id",
)


def _run(*statements: str) -> None:
    for statement in statements:
        op.execute(statement)


def upgrade() -> None:
    _run(*UPGRADE)


def downgrade() -> None:
    _run(*DOWNGRADE)
