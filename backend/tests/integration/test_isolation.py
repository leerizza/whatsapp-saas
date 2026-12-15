"""UAT-002: tenant isolation as the real app_api role, below the application's own checks."""

from uuid import UUID

import psycopg
import pytest
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import DBAPIError

from app.core.errors import ApiError
from app.db.session import Database
from app.repositories.workspaces import SqlUnitOfWork
from app.schemas.workspaces import MemberInput, WorkspaceInput
from app.services.workspaces import WorkspaceService
from tests.integration.conftest import Urls, World, alembic, person

READABLE = ("profiles", "tenants", "tenant_members", "workspace_invitations", "idempotency_keys")
DENIED = "42501"


def count(connection: Connection, table: str) -> int:
    return int(connection.execute(text(f"SELECT count(*) FROM app.{table}")).scalar_one())  # noqa: S608


def tenant_ids(connection: Connection) -> set[UUID]:
    return set(connection.execute(text("SELECT id FROM app.tenants")).scalars())


def sqlstate(error: pytest.ExceptionInfo[DBAPIError]) -> str | None:
    return getattr(error.value.orig, "sqlstate", None)


def test_runtime_role_is_unprivileged(database: Database, world: World) -> None:
    with database.transaction(world.ani) as connection:
        role = connection.execute(
            text(
                "SELECT current_user AS name, rolsuper, rolbypassrls, rolcreaterole"
                " FROM pg_roles WHERE rolname = current_user"
            )
        ).one()
    assert tuple(role) == ("app_api", False, False, False)


def test_unset_context_sees_nothing(urls: Urls, world: World) -> None:
    engine = create_engine(urls.api)
    with engine.connect() as connection:
        assert [count(connection, table) for table in READABLE] == [0] * len(READABLE)
    engine.dispose()


def test_reads_stay_inside_the_tenant(
    database: Database, service: WorkspaceService, world: World
) -> None:
    service.invite_member(
        world.budi, world.budi_tenant, MemberInput(email="c@example.com", role="VIEWER"), "key-0001"
    )
    # The second case forges the tenant context, as a faulty application might.
    for tenant in (world.ani_tenant, world.budi_tenant):
        with database.transaction(world.ani, tenant) as connection:
            assert tenant_ids(connection) == {world.ani_tenant}
            assert count(connection, "workspace_invitations") == 0
            assert count(connection, "idempotency_keys") == 0
            members = connection.execute(text("SELECT user_id FROM app.tenant_members")).scalars()
            assert set(members) == {world.ani.user_id}
            profiles = connection.execute(text("SELECT user_id FROM app.profiles")).scalars()
            assert set(profiles) == {world.ani.user_id}


def test_writes_cannot_cross_tenants(
    database: Database, world: World, admin: psycopg.Connection
) -> None:
    for context in (world.ani_tenant, world.budi_tenant):
        with database.transaction(world.ani, context) as connection:
            for statement in (
                "UPDATE app.tenants SET name = 'x' WHERE id = :tenant",
                "UPDATE app.tenant_members SET role = 'VIEWER' WHERE tenant_id = :tenant",
                "DELETE FROM app.idempotency_keys WHERE tenant_id = :tenant",
            ):
                result = connection.execute(text(statement), {"tenant": world.budi_tenant})
                assert result.rowcount == 0
        for statement in (
            "INSERT INTO app.workspace_invitations (tenant_id, email, role, invited_by, expires_at)"
            " VALUES (:tenant, 'x@example.com', 'ADMIN', :user, now() + interval '1 day')",
            "INSERT INTO app.audit_logs (tenant_id, actor_user_id, action, resource_type)"
            " VALUES (:tenant, :user, 'x', 'x')",
        ):
            with (
                pytest.raises(DBAPIError) as error,
                database.transaction(world.ani, context) as connection,
            ):
                connection.execute(
                    text(statement), {"tenant": world.budi_tenant, "user": world.ani.user_id}
                )
            assert sqlstate(error) == DENIED
    row = admin.execute(
        "SELECT name FROM app.tenants WHERE id = %s", (world.budi_tenant,)
    ).fetchone()
    assert row == ("Toko",)


def test_api_denies_other_tenants(service: WorkspaceService, world: World) -> None:
    data = WorkspaceInput(name="Diambil", category="retail", timezone="Asia/Jakarta")
    for call in (
        lambda: service.get_workspace(world.ani, world.budi_tenant),
        lambda: service.update_workspace(world.ani, world.budi_tenant, data),
        lambda: service.list_members(world.ani, world.budi_tenant, None, 25),
    ):
        with pytest.raises(ApiError) as error:
            call()
        assert error.value.status == 404


def test_reused_connection_carries_no_context(urls: Urls, world: World) -> None:
    engine = create_engine(urls.api, pool_size=1, max_overflow=0)
    database = Database(engine)
    with database.transaction(world.ani, world.ani_tenant) as connection:
        first = connection.execute(text("SELECT pg_backend_pid()")).scalar_one()
        assert count(connection, "tenants") == 1

    def assert_clean() -> None:
        with engine.connect() as connection:
            assert connection.execute(text("SELECT pg_backend_pid()")).scalar_one() == first
            assert [count(connection, table) for table in READABLE] == [0] * len(READABLE)

    assert_clean()
    with (
        pytest.raises(RuntimeError),
        database.transaction(world.ani, world.ani_tenant),
    ):
        raise RuntimeError
    assert_clean()
    engine.dispose()


@pytest.mark.parametrize(
    "statement",
    [
        "ALTER TABLE app.tenants DISABLE ROW LEVEL SECURITY",
        "DROP POLICY update_owner ON app.tenants",
        "CREATE TABLE app.extra (id int)",
        "CREATE ROLE app_extra",
        "SET ROLE app_owner",
        "SET ROLE app_bootstrap",
        "INSERT INTO app.tenants (name, category, timezone) VALUES ('x', 'x', 'UTC')",
        "INSERT INTO app.tenant_members (tenant_id, user_id, role)"
        " VALUES (app.current_tenant_id(), app.current_user_id(), 'OWNER')",
        "DELETE FROM app.tenant_members",
        "SELECT * FROM app.audit_logs",
        "UPDATE app.audit_logs SET action = 'x'",
        "DELETE FROM app.audit_logs",
    ],
)
def test_runtime_role_cannot_escalate(database: Database, world: World, statement: str) -> None:
    with (
        pytest.raises(DBAPIError) as error,
        database.transaction(world.ani, world.ani_tenant) as connection,
    ):
        connection.execute(text(statement))
    assert sqlstate(error) == DENIED


def test_turning_row_security_off_fails(database: Database, world: World) -> None:
    with (
        pytest.raises(DBAPIError) as error,
        database.transaction(world.ani, world.ani_tenant) as connection,
    ):
        connection.execute(text("SET LOCAL row_security = off"))
        connection.execute(text("SELECT * FROM app.tenants"))
    assert sqlstate(error) == DENIED


def test_non_owner_cannot_write_directly(
    database: Database, service: WorkspaceService, world: World
) -> None:
    citra = person("citra")
    invitation = service.invite_member(
        world.ani, world.ani_tenant, MemberInput(email=citra.email, role="ADMIN"), "key-0002"
    )
    service.accept_invitation(citra, invitation.id)
    with database.transaction(citra, world.ani_tenant) as connection:
        assert connection.execute(text("UPDATE app.tenants SET name = 'x'")).rowcount == 0
        promoted = connection.execute(
            text("UPDATE app.tenant_members SET role = 'OWNER' WHERE user_id = :id"),
            {"id": citra.user_id},
        )
        assert promoted.rowcount == 0


def test_supabase_public_roles_have_no_access(admin: psycopg.Connection) -> None:
    for role in ("anon", "authenticated"):
        row = admin.execute("SELECT has_schema_privilege(%s, 'app', 'USAGE')", (role,)).fetchone()
        assert row == (False,)
        rows = admin.execute(
            "SELECT relname FROM pg_class WHERE relnamespace = 'app'::regnamespace"
            " AND relkind = 'r' AND has_table_privilege(%s, oid, 'SELECT,INSERT,UPDATE,DELETE')",
            (role,),
        ).fetchall()
        assert rows == []


def test_control_disabled_policy_is_detected(
    database: Database, world: World, admin: psycopg.Connection
) -> None:
    """Without RLS the same query must leak. Otherwise the tests above prove nothing."""
    admin.execute("SET ROLE app_owner")
    admin.execute("ALTER TABLE app.tenants DISABLE ROW LEVEL SECURITY")
    try:
        with database.transaction(world.ani, world.ani_tenant) as connection:
            assert world.budi_tenant in tenant_ids(connection)
    finally:
        admin.execute("ALTER TABLE app.tenants ENABLE ROW LEVEL SECURITY")
    with database.transaction(world.ani, world.ani_tenant) as connection:
        assert tenant_ids(connection) == {world.ani_tenant}


def test_migration_round_trip(urls: Urls, admin: psycopg.Connection) -> None:
    def objects() -> list[tuple[object, ...]]:
        return admin.execute(
            "SELECT 'table', relname::text FROM pg_class WHERE relkind = 'r'"
            " AND relnamespace = 'app'::regnamespace AND relname <> 'alembic_version'"
            " UNION ALL SELECT 'function', proname::text FROM pg_proc"
            " WHERE pronamespace = 'app'::regnamespace"
            " UNION ALL SELECT 'policy', tablename || '.' || policyname FROM pg_policies"
            " WHERE schemaname = 'app' ORDER BY 1, 2"
        ).fetchall()

    before = objects()
    assert before
    alembic(urls, "downgrade", "base")
    assert objects() == []
    alembic(urls, "upgrade", "head")
    assert objects() == before


def test_refused_writes_report_no_change(
    database: Database, service: WorkspaceService, world: World, admin: psycopg.Connection
) -> None:
    """RLS refuses an admin's owner-only update silently; the repository must say so."""
    citra = person("citra")
    invitation = service.invite_member(
        world.ani, world.ani_tenant, MemberInput(email=citra.email, role="ADMIN"), "key-0003"
    )
    service.profile(citra)
    service.accept_invitation(citra, invitation.id)
    work = SqlUnitOfWork(database)
    with work.begin(citra, world.ani_tenant) as repo:
        assert repo.member_role(world.ani_tenant) == "ADMIN"
        assert not repo.update_workspace(world.ani_tenant, "Diubah", "retail", "Asia/Jakarta")
        assert not repo.update_member(world.ani_tenant, world.ani.user_id, "VIEWER", "ACTIVE")
    with work.begin(world.ani, world.ani_tenant) as repo:
        assert not repo.update_member(
            world.ani_tenant, person("nobody").user_id, "VIEWER", "ACTIVE"
        )
        assert repo.update_workspace(world.ani_tenant, "Toko", "retail", "Asia/Jakarta")
    row = admin.execute(
        "SELECT t.name, m.role FROM app.tenants t JOIN app.tenant_members m"
        " ON m.tenant_id = t.id AND m.user_id = %s WHERE t.id = %s",
        (world.ani.user_id, world.ani_tenant),
    ).fetchone()
    assert row == ("Toko", "OWNER")
