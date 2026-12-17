"""Template submissions: a persisted intent, and a category that belongs to a version

Revision ID: 0005
Revises: 0004

- `template_versions.submission` records a submission before the provider is called:
  QUEUED by the endpoint, SENDING by the worker, UNKNOWN when no answer came back. While it
  is set the version cannot be edited or submitted again, so the stored wording is always
  the wording that was sent, and an unknown outcome is never sent again on its own.
- `category` moves from the template to the version. The provider reviews it together with
  the wording, so relabelling an approved template must not change what was approved.
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

CATEGORIES = "'UTILITY', 'MARKETING', 'AUTHENTICATION'"

# FORCE row level security applies to the table owner too, so each backfill lifts it.
UPGRADE = (
    "ALTER TABLE app.template_versions ADD COLUMN submission text"
    " CONSTRAINT template_versions_submission_allowed"
    " CHECK (submission IN ('QUEUED', 'SENDING', 'UNKNOWN'))",
    "ALTER TABLE app.template_versions ADD CONSTRAINT template_versions_submission_is_draft"
    " CHECK (submission IS NULL OR status = 'DRAFT')",
    "ALTER TABLE app.template_versions ADD COLUMN category text"
    f" CONSTRAINT template_versions_category_allowed CHECK (category IN ({CATEGORIES}))",
    "ALTER TABLE app.templates NO FORCE ROW LEVEL SECURITY",
    "ALTER TABLE app.template_versions NO FORCE ROW LEVEL SECURITY",
    "UPDATE app.template_versions v SET category = t.category FROM app.templates t"
    " WHERE t.tenant_id = v.tenant_id AND t.id = v.template_id",
    "ALTER TABLE app.template_versions FORCE ROW LEVEL SECURITY",
    "ALTER TABLE app.templates FORCE ROW LEVEL SECURITY",
    "ALTER TABLE app.template_versions ALTER COLUMN category SET NOT NULL",
    "ALTER TABLE app.templates DROP COLUMN category",
    "GRANT INSERT (category), UPDATE (category, submission) ON app.template_versions TO app_api",
)

DOWNGRADE = (
    f"ALTER TABLE app.templates ADD COLUMN category text CHECK (category IN ({CATEGORIES}))",
    "ALTER TABLE app.templates NO FORCE ROW LEVEL SECURITY",
    "ALTER TABLE app.template_versions NO FORCE ROW LEVEL SECURITY",
    "UPDATE app.templates t SET category = (SELECT v.category FROM app.template_versions v"
    " WHERE v.tenant_id = t.tenant_id AND v.template_id = t.id ORDER BY v.version DESC LIMIT 1)",
    # A template always has a version; the fallback only keeps the downgrade from failing.
    "UPDATE app.templates SET category = 'MARKETING' WHERE category IS NULL",
    "ALTER TABLE app.template_versions FORCE ROW LEVEL SECURITY",
    "ALTER TABLE app.templates FORCE ROW LEVEL SECURITY",
    "ALTER TABLE app.templates ALTER COLUMN category SET NOT NULL",
    "GRANT INSERT (category), UPDATE (category) ON app.templates TO app_api",
    "ALTER TABLE app.template_versions DROP COLUMN category",
    "ALTER TABLE app.template_versions DROP CONSTRAINT template_versions_submission_is_draft",
    "ALTER TABLE app.template_versions DROP COLUMN submission",
)


def _run(*statements: str) -> None:
    for statement in statements:
        op.execute(statement)


def upgrade() -> None:
    _run(*UPGRADE)


def downgrade() -> None:
    _run(*DOWNGRADE)
