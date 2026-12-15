"""UAT-031 against PostgreSQL: every Sprint 0 endpoint with all four roles, through the real API.

Members join the way a person does (invitation, then acceptance), so roles come from the
database rather than from test set-up. Allowed and denied roles are read from the x-roles
of each operation in docs/API_CONTRACT.yaml, and every response is checked against it.
"""

from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.security import JwksCache, TokenVerifier
from app.main import create_app
from tests.conftest import AUDIENCE, ISSUER, SigningKey
from tests.integration.conftest import Urls
from tests.unit.contract import assert_matches, operations
from tests.unit.test_settings import BASE

ROLES = ("OWNER", "ADMIN", "OPERATOR", "VIEWER")
WORKSPACE = {"name": "Toko Matriks", "category": "retail", "timezone": "Asia/Jakarta"}


class Api:
    """Calls the API as named people, each with a token from the local test key."""

    def __init__(self, client: TestClient, key: SigningKey) -> None:
        self.client = client
        self.key = key
        self.users: dict[str, tuple[str, str]] = {}

    def user(self, name: str) -> tuple[str, str]:
        user_id = uuid4()
        return self.users.setdefault(name, (str(user_id), f"{name}-{user_id.hex[:8]}@example.com"))

    def email(self, name: str) -> str:
        return self.user(name)[1]

    def call(
        self,
        operation_id: str,
        name: str,
        *,
        path: dict[str, Any] | None = None,
        key: str | None = None,
        json: Any = None,
    ) -> httpx.Response:
        method, template, _ = operations()[operation_id]
        path = path or {}
        user_id, email = self.user(name)
        headers = {"Authorization": f"Bearer {self.key.token(user_id, email)}"}
        if "/workspaces/{id}" in template:
            headers["X-Workspace-ID"] = str(path["id"])
        if key:
            headers["Idempotency-Key"] = key
        response: httpx.Response = self.client.request(
            method, template.format(**path), headers=headers, json=json
        )
        assert_matches(operation_id, response)
        return response

    def join(self, workspace_id: str, name: str, role: str) -> None:
        """The owner invites; the person signs in and accepts, as in the app."""
        invite = {"email": self.email(name), "role": role}
        response = self.call(
            "invite_member", "owner", path={"id": workspace_id}, json=invite, key=f"join-{name}"
        )
        assert response.status_code == 201, response.text
        assert self.call("get_me", name).status_code == 200
        mine = self.call("list_my_invitations", name).json()["items"]
        assert len(mine) == 1
        response = self.call("accept_invitation", name, path={"id": mine[0]["id"]})
        assert response.status_code == 200, response.text


@pytest.fixture
def api(urls: Urls, signing_key: SigningKey) -> Iterator[Api]:
    app = create_app(Settings.model_validate({**BASE, "database_url": urls.api}))
    jwks = httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"keys": [signing_key.jwk()]})
        )
    )
    app.state.verifier = TokenVerifier(JwksCache("http://jwks.test", jwks), ISSUER, AUDIENCE)
    with TestClient(app, raise_server_exceptions=False) as client:
        yield Api(client, signing_key)


@pytest.fixture
def workspace(api: Api) -> str:
    assert api.call("get_me", "owner").status_code == 200
    response = api.call("create_workspace", "owner", json=WORKSPACE)
    assert response.status_code == 201, response.text
    workspace_id: str = response.json()["id"]
    for role in ROLES[1:]:
        api.join(workspace_id, role.lower(), role)
    api.join(workspace_id, "target", "VIEWER")
    return workspace_id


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
