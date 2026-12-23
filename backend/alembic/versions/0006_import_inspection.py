"""Import inspection: the worksheets and header names of an uploaded file

Revision ID: 0006
Revises: 0005

A mapping names columns of the file, but nothing told the person which columns the file
has. After an upload the worker now reads only the header row of each worksheet
(INSPECT_IMPORT) and stores it in `import_jobs.sheets`, so the page can offer them. The
file is still read only by the worker (D23); no other cell is stored.
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

# The same predicate 0003 used for owners and admins.
_MANAGERS = (
    "tenant_id = app.current_tenant_id() AND app.member_role(tenant_id) IN ('OWNER', 'ADMIN')"
)

KINDS = (
    "'PROCESS_WEBHOOK', 'SEND_MESSAGE', 'VALIDATE_ACCOUNT',"
    " 'PREVIEW_IMPORT', 'COMMIT_IMPORT', 'SUBMIT_TEMPLATE', 'SYNC_TEMPLATES'"
)
ENDPOINT_KINDS = "'PREVIEW_IMPORT', 'COMMIT_IMPORT', 'SUBMIT_TEMPLATE', 'SYNC_TEMPLATES'"


def _kinds(extra: str) -> str:
    return KINDS + extra


def _endpoint(extra: str) -> str:
    return ENDPOINT_KINDS + extra


def _outbox(extra: str) -> tuple[str, ...]:
    return (
        "ALTER TABLE app.outbox_jobs DROP CONSTRAINT outbox_jobs_kind_allowed",
        "ALTER TABLE app.outbox_jobs ADD CONSTRAINT outbox_jobs_kind_allowed"
        f" CHECK (kind IN ({_kinds(extra)}))",
        "ALTER TABLE app.outbox_jobs DROP CONSTRAINT outbox_jobs_reference_matches_kind",
        f"""
        ALTER TABLE app.outbox_jobs ADD CONSTRAINT outbox_jobs_reference_matches_kind CHECK (
            (kind = 'PROCESS_WEBHOOK' AND webhook_event_id IS NOT NULL)
            OR (kind = 'SEND_MESSAGE' AND message_id IS NOT NULL)
            OR (kind IN ('VALIDATE_ACCOUNT', 'SYNC_TEMPLATES') AND account_id IS NOT NULL)
            OR (kind IN ('PREVIEW_IMPORT', 'COMMIT_IMPORT'{extra})
                AND import_job_id IS NOT NULL)
            OR (kind = 'SUBMIT_TEMPLATE' AND template_version_id IS NOT NULL)
        )
        """,
        "DROP POLICY enqueue_managers ON app.outbox_jobs",
        "DROP POLICY read_managers ON app.outbox_jobs",
        "CREATE POLICY enqueue_managers ON app.outbox_jobs FOR INSERT TO app_api"
        f" WITH CHECK (MANAGERS AND kind IN ({_endpoint(extra)}))",
        "CREATE POLICY read_managers ON app.outbox_jobs FOR SELECT TO app_api"
        f" USING (MANAGERS AND kind IN ({_endpoint(extra)}))",
    )


UPGRADE = (
    # A list of {name, columns}; name is null for a CSV. Null until the worker has read it.
    "ALTER TABLE app.import_jobs ADD COLUMN sheets jsonb"
    " CONSTRAINT import_jobs_sheets_is_list"
    " CHECK (sheets IS NULL OR jsonb_typeof(sheets) = 'array')",
    "GRANT UPDATE (sheets) ON app.import_jobs TO app_api",
    *_outbox(", 'INSPECT_IMPORT'"),
)

# Queued inspections go with the kind; 0005's narrower check would refuse them. FORCE row
# level security applies to the table owner too, so the delete lifts it for that statement.
DOWNGRADE = (
    "ALTER TABLE app.outbox_jobs NO FORCE ROW LEVEL SECURITY",
    "DELETE FROM app.outbox_jobs WHERE kind = 'INSPECT_IMPORT'",
    "ALTER TABLE app.outbox_jobs FORCE ROW LEVEL SECURITY",
    *_outbox(""),
    "REVOKE UPDATE (sheets) ON app.import_jobs FROM app_api",
    "ALTER TABLE app.import_jobs DROP COLUMN sheets",
)


def _run(*statements: str) -> None:
    for statement in statements:
        op.execute(statement.replace("MANAGERS", _MANAGERS))


def upgrade() -> None:
    _run(*UPGRADE)


def downgrade() -> None:
    _run(*DOWNGRADE)
