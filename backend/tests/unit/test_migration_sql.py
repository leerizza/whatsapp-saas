"""Static checks on the generated SQL. They do not prove that isolation works."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).parents[2]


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
    }
    for table in tables:
        assert f"ALTER TABLE app.{table} ENABLE ROW LEVEL SECURITY" in upgrade_sql
        assert f"ALTER TABLE app.{table} FORCE ROW LEVEL SECURITY" in upgrade_sql
        assert re.search(rf"CREATE POLICY \w+ ON app\.{table}\b[^;]*TO app_api", upgrade_sql)


def test_functions_pin_search_path_and_exclude_public(upgrade_sql: str) -> None:
    functions = re.findall(r"CREATE FUNCTION app\.(\w+)\(.*?AS \$\$", upgrade_sql, re.S)
    assert len(functions) == 7
    assert upgrade_sql.count("SET search_path = ''") == len(functions)
    assert upgrade_sql.count("SECURITY DEFINER") == 3
    for name in set(functions) - {"keep_last_owner"}:
        assert re.search(rf"REVOKE ALL ON FUNCTION app\.{name}\(.*?\) FROM PUBLIC", upgrade_sql)


def test_no_unsafe_statements(upgrade_sql: str) -> None:
    assert "BYPASSRLS" not in upgrade_sql
    assert "PASSWORD" not in upgrade_sql.upper()
    assert "%" not in upgrade_sql
    assert not re.search(r"\b(anon|authenticated|service_role)\b", upgrade_sql)
    assert not re.search(r"\bauth\.", upgrade_sql)
