"""Template writes: the column grants the endpoints need, and a refusal without an ID

Revision ID: 0004
Revises: 0003

Three defects in 0003, all found by the first CI run of the template endpoints:

- Rewriting a draft changes `components`, which the UPDATE grant did not include.
- A sync writes `status`, `provider_status_raw` and `synced_at` on a version it discovers,
  none of which the INSERT grant included.
- A version the provider refused is REJECTED and has no provider ID, which the stored
  check forbade: it required an ID for every status except DRAFT and ARCHIVED.

0003 is applied and is not edited (D19). The unnamed check is located by its definition
rather than by a generated name, as 0003 itself does.
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

# A refusal is the provider's verdict on this wording and carries no template ID; every
# other status that the provider gave us does.
SEEN_STATUSES = "'DRAFT', 'ARCHIVED', 'REJECTED'"
OLD_STATUSES = "'DRAFT', 'ARCHIVED'"


def _drop_unnamed_check(probe: str) -> str:
    """Drops the one unnamed check on template_versions whose definition contains `probe`."""
    return f"""
    DO $$
    DECLARE
        v_name text;
    BEGIN
        SELECT conname INTO STRICT v_name FROM pg_catalog.pg_constraint
            WHERE conrelid = CAST('app.template_versions' AS regclass)
                AND contype = 'c'
                AND position('{probe}' in pg_catalog.pg_get_constraintdef(oid)) > 0;
        EXECUTE 'ALTER TABLE app.template_versions DROP CONSTRAINT '
            || pg_catalog.quote_ident(v_name);
    END $$
    """  # noqa: S608 - the probe is a literal from this module, never input


UPGRADE = (
    "GRANT INSERT (status, provider_status_raw, synced_at) ON app.template_versions TO app_api",
    "GRANT UPDATE (components) ON app.template_versions TO app_api",
    _drop_unnamed_check("provider_template_id IS NOT NULL"),
    "ALTER TABLE app.template_versions ADD CONSTRAINT template_versions_provider_id_when_sent"
    f" CHECK (status IN ({SEEN_STATUSES}) OR provider_template_id IS NOT NULL)",
)

DOWNGRADE = (
    "REVOKE INSERT (status, provider_status_raw, synced_at) ON app.template_versions FROM app_api",
    "REVOKE UPDATE (components) ON app.template_versions FROM app_api",
    "ALTER TABLE app.template_versions DROP CONSTRAINT template_versions_provider_id_when_sent",
    # 0003's shape cannot hold a refusal without an ID, so those versions go back to being
    # drafts. The reason stays in provider_status_raw, so nothing is lost but the label.
    # FORCE row level security applies to the table owner too.
    "ALTER TABLE app.template_versions NO FORCE ROW LEVEL SECURITY",
    "UPDATE app.template_versions SET status = 'DRAFT', updated_at = now()"
    " WHERE status = 'REJECTED' AND provider_template_id IS NULL",
    "ALTER TABLE app.template_versions FORCE ROW LEVEL SECURITY",
    "ALTER TABLE app.template_versions ADD CHECK"
    f" (status IN ({OLD_STATUSES}) OR provider_template_id IS NOT NULL)",
)


def _run(*statements: str) -> None:
    for statement in statements:
        op.execute(statement)


def upgrade() -> None:
    _run(*UPGRADE)


def downgrade() -> None:
    _run(*DOWNGRADE)
