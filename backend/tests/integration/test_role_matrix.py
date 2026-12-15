"""UAT-031 against PostgreSQL: every Sprint 0 endpoint with all four roles, through the real API.

Members join the way a person does (invitation, then acceptance), so roles come from the
database rather than from test set-up. Allowed and denied roles are read from the x-roles
of each operation in docs/API_CONTRACT.yaml, and every response is checked against it.
"""

from typing import Any

import psycopg

from tests.integration.conftest import ROLES, WORKSPACE, Api
from tests.unit.contract import operations


def allowed(operation_id: str) -> list[str]:
    roles: str = operations()[operation_id][2]["x-roles"]
    return roles.split(",")


def snapshot(admin: psycopg.Connection, workspace_id: str) -> tuple[Any, ...]:
    """Everything a denied call could have changed in this workspace."""
    return tuple(
        admin.execute(query.encode(), (workspace_id,)).fetchall()
        for query in (
            "SELECT name, category, timezone FROM app.tenants WHERE id = %s",
            "SELECT user_id, role, status FROM app.tenant_members"
            " WHERE tenant_id = %s ORDER BY user_id",
            "SELECT id, email, role, status FROM app.workspace_invitations"
            " WHERE tenant_id = %s ORDER BY id",
        )
    )


def test_every_role_sees_its_workspace(api: Api, workspace: str) -> None:
    for role in ROLES:
        name = role.lower()
        assert allowed("list_workspaces") == list(ROLES)
        listed = api.call("list_workspaces", name).json()["items"]
        assert [(item["id"], item["role"]) for item in listed] == [(workspace, role)]
        response = api.call("get_workspace", name, path={"id": workspace})
        assert (response.status_code, response.json()["role"]) == (200, role)


def test_role_matrix(api: Api, workspace: str, admin: psycopg.Connection) -> None:
    target = {"id": workspace, "user_id": api.user("target")[0]}
    calls: dict[str, dict[str, Any]] = {
        "get_workspace": {"path": {"id": workspace}},
        "update_workspace": {"path": {"id": workspace}, "json": {**WORKSPACE, "name": "Toko Baru"}},
        "list_members": {"path": {"id": workspace}},
        "invite_member": {
            "path": {"id": workspace},
            "json": {"email": api.email("new"), "role": "VIEWER"},
        },
        "update_member": {"path": target, "json": {"role": "OPERATOR"}},
        "list_invitations": {"path": {"id": workspace}},
    }
    for operation_id, arguments in calls.items():
        # Denied roles go first, so the database must be unchanged when the owner's turn comes.
        before = snapshot(admin, workspace)
        for role in reversed(ROLES):
            key = f"{operation_id}-{role}" if operation_id == "invite_member" else None
            status = api.call(operation_id, role.lower(), key=key, **arguments).status_code
            if role in allowed(operation_id):
                assert 200 <= status < 300, (operation_id, role, status)
            else:
                assert status == 403, (operation_id, role, status)
                assert snapshot(admin, workspace) == before, (operation_id, role)

    state = snapshot(admin, workspace)
    assert state[0] == [("Toko Baru", "retail", "Asia/Jakarta")]
    roles = {str(user_id): role for user_id, role, _ in state[1]}
    assert roles[target["user_id"]] == "OPERATOR"

    pending = [row for row in state[2] if row[3] == "PENDING"]
    assert [row[1] for row in pending] == [api.email("new")]
    path = {"id": workspace, "invitation_id": str(pending[0][0])}
    before = snapshot(admin, workspace)
    for role in reversed(ROLES):
        status = api.call("cancel_invitation", role.lower(), path=path).status_code
        if role in allowed("cancel_invitation"):
            assert status == 200, (role, status)
        else:
            assert status == 403, (role, status)
            assert snapshot(admin, workspace) == before, role


def test_outsider_sees_nothing(api: Api, workspace: str, admin: psycopg.Connection) -> None:
    """A signed-in person with no membership gets 404, never 403, so the workspace stays hidden."""
    target = {"id": workspace, "user_id": api.user("target")[0]}
    path = {"id": workspace}
    calls: dict[str, dict[str, Any]] = {
        "get_workspace": {"path": path},
        "update_workspace": {"path": path, "json": {**WORKSPACE, "name": "Diambil alih"}},
        "list_members": {"path": path},
        "invite_member": {
            "path": path,
            "json": {"email": api.email("outsider"), "role": "ADMIN"},
            "key": "outsider-key",
        },
        "update_member": {"path": target, "json": {"role": "ADMIN"}},
        "list_invitations": {"path": path},
    }
    before = snapshot(admin, workspace)
    assert api.call("get_me", "outsider").status_code == 200
    assert api.call("list_workspaces", "outsider").json()["items"] == []
    for operation_id, arguments in calls.items():
        status = api.call(operation_id, "outsider", **arguments).status_code
        assert status == 404, (operation_id, status)
    assert snapshot(admin, workspace) == before
