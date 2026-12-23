"""Static checks on the generated SQL. They do not prove that isolation works."""

import importlib.util
import re
import subprocess
import sys
from pathlib import Path

import pytest

from app.core.consent import latest_first

BACKEND = Path(__file__).parents[2]
MESSAGING_TABLES = (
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
SPRINT_2_TABLES = (
    "contact_groups",
    "contact_group_members",
    "templates",
    "template_versions",
    "import_jobs",
    "import_job_errors",
)
SPRINT_3_TABLES = (
    "pricing_rates",
    "workspace_limits",
    "campaigns",
    "campaign_groups",
    "campaign_quotes",
    "campaign_recipients",
    "usage_records",
)
SPRINT_4_TABLES = ("conversation_notes",)
# 0004 changes grants and one check on a table 0003 created; it creates no table.
# 0005 adds and moves columns on those tables; it creates none either.
TRIGGER_FUNCTIONS = {"keep_last_owner", "reject_future_consent", "reject_overlapping_rate"}


@pytest.fixture(scope="module")
def upgrade_sql() -> str:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def test_every_table_has_forced_rls_and_a_policy(upgrade_sql: str) -> None:
    tables = set(re.findall(r"CREATE TABLE app\.(\w+)", upgrade_sql)) - {"alembic_version"}
    assert tables == {
        "profiles",
        "tenants",
        "tenant_members",
        "workspace_invitations",
        "audit_logs",
        "idempotency_keys",
        *MESSAGING_TABLES,
        *SPRINT_2_TABLES,
        *SPRINT_3_TABLES,
        *SPRINT_4_TABLES,
    }
    for table in tables:
        assert f"ALTER TABLE app.{table} ENABLE ROW LEVEL SECURITY" in upgrade_sql
        assert f"ALTER TABLE app.{table} FORCE ROW LEVEL SECURITY" in upgrade_sql
        api_policy = re.search(rf"CREATE POLICY \w+ ON app\.{table}\b[^;]*TO app_api", upgrade_sql)
        # D11: quarantine is written only through ingest_webhook and readable by no runtime role.
        assert bool(api_policy) == (table != "webhook_quarantine"), table


def test_functions_pin_search_path_and_exclude_public(upgrade_sql: str) -> None:
    functions = re.findall(r"CREATE FUNCTION app\.(\w+)\(.*?AS \$\$", upgrade_sql, re.S)
    assert len(functions) == 14
    assert upgrade_sql.count("SET search_path = ''") == len(functions)
    # Seven bootstrap functions in total (D2, D11, D40).
    assert upgrade_sql.count("SECURITY DEFINER") == 7
    for name in set(functions) - TRIGGER_FUNCTIONS:
        assert re.search(rf"REVOKE ALL ON FUNCTION app\.{name}\(.*?\) FROM PUBLIC", upgrade_sql)


def test_regular_expressions_stay_within_postgresql_limits(upgrade_sql: str) -> None:
    """A repetition count above 255 is rejected when PostgreSQL compiles the expression,
    which happens on first use and not when the migration creates the constraint."""
    bounds = re.findall(r"\{(\d+)(?:,(\d+))?\}", upgrade_sql)
    counts = [int(value) for pair in bounds for value in pair if value]
    assert counts, "no bounded repetition found; the pattern or the SQL changed"
    assert max(counts) <= 255


def test_no_unsafe_statements(upgrade_sql: str) -> None:
    assert "BYPASSRLS" not in upgrade_sql
    assert "PASSWORD" not in upgrade_sql.upper()
    assert "%" not in upgrade_sql
    assert not re.search(r"\b(anon|authenticated|service_role)\b", upgrade_sql)
    assert not re.search(r"\bauth\.", upgrade_sql)


def test_metrics_read_consent_in_the_reducer_order() -> None:
    """0009 freezes the consent order; it must still be the one the API and worker use."""
    spec = importlib.util.spec_from_file_location(
        "metrics_migration", BACKEND / "alembic" / "versions" / "0009_metrics.py"
    )
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert migration.CONSENT_ORDER == latest_first("k")


def test_metrics_policies_are_bound_to_the_current_workspace(upgrade_sql: str) -> None:
    """D40: app_bootstrap's read access for the metric functions never spans workspaces."""
    policies = re.findall(
        r"CREATE POLICY bootstrap_metrics ON app\.(\w+) FOR SELECT TO app_bootstrap"
        r" USING \(([^;]*)\)",
        upgrade_sql,
    )
    assert len(policies) == 9
    assert {condition for _, condition in policies} == {"tenant_id = app.current_tenant_id()"}
