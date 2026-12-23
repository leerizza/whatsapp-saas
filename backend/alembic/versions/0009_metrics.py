"""Aggregate metrics any member may read, viewers included (Sprint 4 slice 4.1, D37, D40).

Viewers read aggregate reports only (SECURITY role matrix), yet the rows behind them are
readable by owners, admins and operators alone, and message events by the worker alone.
Two SECURITY DEFINER functions answer with numbers and never with rows: they answer only
for the workspace of the verified request context, and only to a member of it. As in 0001
and 0002, app_bootstrap owns them and lends them read access; its new policies are bound
to the current tenant, so no function it owns can read another workspace through them.

Revision ID: 0009
Revises: 0008
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

READ_TABLES = (
    "messages",
    "message_events",
    "message_attempts",
    "contacts",
    "contact_consents",
    "contact_identities",
    "campaigns",
    "usage_records",
    "workspace_limits",
)
PURPOSES = "'APPOINTMENT', 'ORDER_UPDATE', 'CUSTOMER_CARE', 'CONSENTED_MARKETING'"
# The consent reducer's order (app/core/consent.py), frozen here as migrations must be;
# tests/unit/test_migration_sql.py checks that the two still agree.
CONSENT_ORDER = "k.occurred_at DESC, (k.action = 'REVOKED') DESC, k.created_at DESC"

BOOTSTRAP_ACCESS = [
    statement
    for table in READ_TABLES
    for statement in (
        f"GRANT SELECT ON app.{table} TO app_bootstrap",
        f"CREATE POLICY bootstrap_metrics ON app.{table} FOR SELECT TO app_bootstrap"
        " USING (tenant_id = app.current_tenant_id())",
    )
]

# Counts follow TDD section 9 and D37. Every count is of unique messages: one row per
# message, whatever events arrived for it. Campaign messages only; replies join in 4.2.
METRICS = f"""
CREATE FUNCTION app.workspace_metrics(p_start timestamptz, p_end timestamptz, p_campaign uuid)
RETURNS TABLE (
    contacts bigint, eligible bigint, active_campaigns bigint,
    queued bigint, accepted bigint, sent bigint, delivered bigint, read_count bigint,
    failed bigint, skipped bigint, unknown bigint, attempted bigint, failed_attempted bigint,
    delivered_recipients bigint, unique_replies bigint,
    estimated_minor bigint, actual_minor bigint, currency text
)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = ''
AS $$
WITH tenant AS (
    SELECT app.current_tenant_id() AS id
    WHERE app.member_role(app.current_tenant_id()) IS NOT NULL
),
scope AS (
    SELECT m.id, m.account_id, m.contact_id, m.status, m.provider_message_id,
        EXISTS (SELECT 1 FROM app.message_attempts a
                WHERE a.tenant_id = m.tenant_id AND a.message_id = m.id) AS attempted
    FROM app.messages m JOIN tenant t ON m.tenant_id = t.id
    WHERE m.direction = 'OUTBOUND' AND m.campaign_id IS NOT NULL
      AND (p_campaign IS NULL OR m.campaign_id = p_campaign)
      AND m.created_at >= p_start AND m.created_at < p_end
),
reached AS (
    -- Delivered or read, with the provider's earliest such time.
    SELECT s.id, s.account_id, s.contact_id,
        (SELECT min(e.occurred_at) FROM app.message_events e
         WHERE e.tenant_id = (SELECT id FROM tenant) AND e.message_id = s.id
           AND e.type IN ('DELIVERED', 'READ')) AS at
    FROM scope s WHERE s.status IN ('DELIVERED', 'READ')
),
replies AS (
    -- A reply counts once per contact, within 24 hours after delivery (D37).
    SELECT DISTINCT r.contact_id FROM reached r
    WHERE r.at IS NOT NULL AND EXISTS (
        SELECT 1 FROM app.messages i
        WHERE i.tenant_id = (SELECT id FROM tenant) AND i.direction = 'INBOUND'
          AND i.account_id = r.account_id AND i.contact_id = r.contact_id
          AND coalesce(i.received_at, i.created_at) > r.at
          AND coalesce(i.received_at, i.created_at) <= r.at + interval '24 hours'
    )
),
money AS (
    SELECT
        coalesce(sum(CASE u.kind WHEN 'RESERVE' THEN u.amount_minor
                                 WHEN 'RELEASE' THEN -u.amount_minor ELSE 0 END), 0) AS estimated,
        sum(u.amount_minor) FILTER (WHERE u.kind = 'ACTUAL') AS actual,
        min(u.currency) AS currency
    FROM app.usage_records u JOIN scope s ON s.id = u.message_id
    WHERE u.tenant_id = (SELECT id FROM tenant)
),
people AS (
    SELECT c.id,
        c.phone_e164 IS NOT NULL OR EXISTS (
            SELECT 1 FROM app.contact_identities i
            WHERE i.tenant_id = c.tenant_id AND i.contact_id = c.id
              AND i.kind = 'PROVIDER_USER_ID') AS reachable,
        EXISTS (
            SELECT 1 FROM unnest(ARRAY[{PURPOSES}]) AS p(purpose)
            WHERE (SELECT k.action FROM app.contact_consents k
                   WHERE k.tenant_id = c.tenant_id AND k.contact_id = c.id
                     AND k.scope IN ('ALL', p.purpose)
                   ORDER BY {CONSENT_ORDER} LIMIT 1) = 'GRANTED') AS consented
    FROM app.contacts c JOIN tenant t ON c.tenant_id = t.id
    WHERE c.status = 'ACTIVE'
)
SELECT
    (SELECT count(*) FROM people),
    (SELECT count(*) FROM people WHERE reachable AND consented),
    (SELECT count(*) FROM app.campaigns c JOIN tenant t ON c.tenant_id = t.id
     WHERE c.status IN ('SCHEDULED', 'RUNNING', 'PAUSED')),
    count(*) FILTER (WHERE s.status IN ('PENDING', 'QUEUED')),
    count(*) FILTER (WHERE s.status IN ('ACCEPTED', 'SENT', 'DELIVERED', 'READ')
                        OR (s.status = 'FAILED' AND s.provider_message_id IS NOT NULL)),
    count(*) FILTER (WHERE s.status IN ('SENT', 'DELIVERED', 'READ')),
    count(*) FILTER (WHERE s.status IN ('DELIVERED', 'READ')),
    count(*) FILTER (WHERE s.status = 'READ'),
    count(*) FILTER (WHERE s.status = 'FAILED'),
    count(*) FILTER (WHERE s.status = 'SKIPPED'),
    count(*) FILTER (WHERE s.status = 'UNKNOWN'),
    count(*) FILTER (WHERE s.attempted),
    count(*) FILTER (WHERE s.attempted AND s.status = 'FAILED'),
    (SELECT count(DISTINCT contact_id) FROM reached),
    (SELECT count(*) FROM replies),
    (SELECT estimated FROM money),
    (SELECT actual FROM money),
    (SELECT currency FROM money)
FROM tenant LEFT JOIN scope s ON true
-- Grouped, so a caller who is not a member gets no row rather than a row of zeros.
GROUP BY tenant.id
$$
"""  # noqa: S608 - only the module constants above are interpolated

# The month's limit for viewers too: amounts and settings, never who changed them.
USAGE = """
CREATE FUNCTION app.workspace_usage(p_at timestamptz)
RETURNS TABLE (
    period_start timestamptz, period_end timestamptz, currency text,
    limit_minor bigint, reserved_minor bigint, frequency_cap integer, quiet_hours jsonb
)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = ''
AS $$
SELECT l.period_start, l.period_end, l.currency, l.limit_minor, l.reserved_minor,
       l.frequency_cap, l.quiet_hours
FROM app.workspace_limits l
WHERE l.tenant_id = app.current_tenant_id()
  AND app.member_role(app.current_tenant_id()) IS NOT NULL
  AND l.period_start <= p_at AND p_at < l.period_end
ORDER BY l.period_start DESC
LIMIT 1
$$
"""

SIGNATURES = (
    "workspace_metrics(timestamptz, timestamptz, uuid)",
    "workspace_usage(timestamptz)",
)


def _run(*statements: str) -> None:
    for statement in statements:
        op.execute(statement)


def upgrade() -> None:
    _run(*BOOTSTRAP_ACCESS)
    # As in 0001 and 0002: app_bootstrap creates its own functions, with CREATE only here.
    _run("GRANT CREATE ON SCHEMA app TO app_bootstrap", "SET ROLE app_bootstrap")
    _run(METRICS, USAGE)
    for signature in SIGNATURES:
        _run(
            f"REVOKE ALL ON FUNCTION app.{signature} FROM PUBLIC",
            f"GRANT EXECUTE ON FUNCTION app.{signature} TO app_api",
        )
    _run("SET ROLE app_owner", "REVOKE CREATE ON SCHEMA app FROM app_bootstrap")


def downgrade() -> None:
    _run("SET ROLE app_bootstrap")
    for signature in reversed(SIGNATURES):
        _run(f"DROP FUNCTION app.{signature}")
    _run("SET ROLE app_owner")
    for table in reversed(READ_TABLES):
        _run(
            f"DROP POLICY bootstrap_metrics ON app.{table}",
            f"REVOKE SELECT ON app.{table} FROM app_bootstrap",  # noqa: S608 - a constant
        )
