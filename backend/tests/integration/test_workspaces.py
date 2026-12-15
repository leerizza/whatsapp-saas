"""UAT-029, UAT-030 and idempotency against PostgreSQL, including simultaneous requests."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from typing import Any

import psycopg
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.errors import ApiError
from app.core.security import Principal
from app.db.session import Database
from app.schemas.workspaces import MemberInput, MemberUpdate
from app.services.workspaces import WorkspaceService
from tests.integration.conftest import World, person


def together(*calls: Callable[[], Any]) -> list[Any]:
    """Runs the calls at the same moment and returns each result or error."""
    barrier = Barrier(len(calls))

    def run(call: Callable[[], Any]) -> Any:
        barrier.wait()
        try:
            return call()
        except (ApiError, DBAPIError) as exc:
            return exc

    with ThreadPoolExecutor(len(calls)) as pool:
        return list(pool.map(run, calls))


def add_owner(
    service: WorkspaceService, world: World, admin: psycopg.Connection, name: str
) -> Principal:
    """The API cannot create a second owner, so the test promotes one as administrator."""
    owner = person(name)
    invitation = service.invite_member(
        world.ani, world.ani_tenant, MemberInput(email=owner.email, role="ADMIN"), f"key-{name}"
    )
    service.accept_invitation(owner, invitation.id)
    admin.execute(
        "UPDATE app.tenant_members SET role = 'OWNER' WHERE user_id = %s", (owner.user_id,)
    )
    return owner


def active_owners(world: World, admin: psycopg.Connection) -> int:
    row = admin.execute(
        "SELECT count(*) FROM app.tenant_members"
        " WHERE tenant_id = %s AND role = 'OWNER' AND status = 'ACTIVE'",
        (world.ani_tenant,),
    ).fetchone()
    assert row is not None
    return int(row[0])


def test_invitation_flow_is_audited(
    service: WorkspaceService, world: World, admin: psycopg.Connection
) -> None:
    citra, mallory = person("citra"), person("mallory")
    data = MemberInput(email=citra.email, role="OPERATOR")
    invitation = service.invite_member(world.ani, world.ani_tenant, data, "invite-0001")
    assert service.invite_member(world.ani, world.ani_tenant, data, "invite-0001") == invitation
    with pytest.raises(ApiError) as conflict:
        service.invite_member(
            world.ani, world.ani_tenant, MemberInput(email=citra.email, role="ADMIN"), "invite-0001"
        )
    assert conflict.value.code == "IDEMPOTENCY_CONFLICT"

    with pytest.raises(ApiError) as denied:
        service.accept_invitation(mallory, invitation.id)
    assert denied.value.status == 404
    pending = service.list_my_invitations(citra, None, 25).items
    assert [(item.id, item.workspace_name) for item in pending] == [(invitation.id, "Toko")]
    assert service.accept_invitation(citra, invitation.id).role == "OPERATOR"
    assert len(service.list_members(world.ani, world.ani_tenant, None, 25).items) == 2

    actions = admin.execute(
        "SELECT action FROM app.audit_logs WHERE tenant_id = %s ORDER BY occurred_at",
        (world.ani_tenant,),
    ).fetchall()
    assert actions == [("workspace.created",), ("invitation.created",), ("invitation.accepted",)]


def test_revoked_member_loses_access_and_can_return(
    service: WorkspaceService, world: World
) -> None:
    citra = person("citra")
    first = service.invite_member(
        world.ani, world.ani_tenant, MemberInput(email=citra.email, role="ADMIN"), "invite-0002"
    )
    service.accept_invitation(citra, first.id)
    service.update_member(
        world.ani, world.ani_tenant, citra.user_id, MemberUpdate(status="REVOKED")
    )
    with pytest.raises(ApiError) as error:
        service.get_workspace(citra, world.ani_tenant)
    assert error.value.status == 404
    second = service.invite_member(
        world.ani, world.ani_tenant, MemberInput(email=citra.email, role="VIEWER"), "invite-0003"
    )
    assert service.accept_invitation(citra, second.id).role == "VIEWER"


def test_expired_invitation_can_be_replaced(
    service: WorkspaceService, world: World, admin: psycopg.Connection
) -> None:
    citra = person("citra")
    data = MemberInput(email=citra.email, role="VIEWER")
    old = service.invite_member(world.ani, world.ani_tenant, data, "invite-0004")
    admin.execute(
        "UPDATE app.workspace_invitations SET expires_at = now() - interval '1 second'"
        " WHERE id = %s",
        (old.id,),
    )
    with pytest.raises(ApiError) as error:
        service.accept_invitation(citra, old.id)
    assert error.value.status == 404
    new = service.invite_member(world.ani, world.ani_tenant, data, "invite-0005")
    assert service.accept_invitation(citra, new.id).role == "VIEWER"


def test_simultaneous_requests_with_one_key_create_one_invitation(
    service: WorkspaceService, world: World, admin: psycopg.Connection
) -> None:
    data = MemberInput(email=person("citra").email, role="VIEWER")
    first, second = together(
        *[lambda: service.invite_member(world.ani, world.ani_tenant, data, "same-key-1")] * 2
    )
    assert first == second
    row = admin.execute(
        "SELECT count(*) FROM app.workspace_invitations WHERE email = %s", (data.email,)
    ).fetchone()
    assert row == (1,)


def test_owners_demoting_each_other_leave_one(
    service: WorkspaceService, world: World, admin: psycopg.Connection
) -> None:
    other = add_owner(service, world, admin, "other")
    change = MemberUpdate(role="VIEWER")
    results = together(
        lambda: service.update_member(world.ani, world.ani_tenant, other.user_id, change),
        lambda: service.update_member(other, world.ani_tenant, world.ani.user_id, change),
    )
    failures = [result for result in results if isinstance(result, ApiError)]
    assert [failure.status for failure in failures] == [403]
    assert active_owners(world, admin) == 1


def test_database_protects_the_last_owner_without_the_service(
    service: WorkspaceService, database: Database, world: World, admin: psycopg.Connection
) -> None:
    other = add_owner(service, world, admin, "other")

    def resign(principal: Principal) -> None:
        with database.transaction(principal, world.ani_tenant) as connection:
            connection.execute(
                text("UPDATE app.tenant_members SET status = 'REVOKED' WHERE user_id = :id"),
                {"id": principal.user_id},
            )

    results = together(lambda: resign(world.ani), lambda: resign(other))
    errors = [result for result in results if isinstance(result, DBAPIError)]
    assert [getattr(error.orig, "sqlstate", None) for error in errors] == ["AP001"]
    assert active_owners(world, admin) == 1
