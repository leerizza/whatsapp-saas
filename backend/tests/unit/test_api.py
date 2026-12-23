"""API and service rules against an in-memory repository, checked against the contract.

Covers the API half of UAT-001, 002, 029, 030 and 031. Database isolation is covered by
tests/integration and cannot be proven here.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.core.security import JwksCache, TokenVerifier
from app.main import create_app
from app.services.workspaces import WorkspaceService
from tests.conftest import AUDIENCE, ISSUER, SigningKey
from tests.unit.contract import assert_matches, operations
from tests.unit.fakes import FakeStore, FakeUnitOfWork
from tests.unit.test_settings import BASE

ROLES = ("OWNER", "ADMIN", "OPERATOR", "VIEWER")
WORKSPACE = {"name": "Bersih Jaya", "category": "cleaning", "timezone": "Asia/Jakarta"}


class Api:
    def __init__(self, client: TestClient, key: SigningKey, store: FakeStore) -> None:
        self.client = client
        self.key = key
        self.store = store
        self.users: dict[str, UUID] = {}

    def user(self, name: str) -> UUID:
        return self.users.setdefault(name, uuid4())

    def call(
        self,
        operation_id: str,
        name: str | None,
        *,
        path: dict[str, Any] | None = None,
        header: Any = "same",
        key: str | None = None,
        json: Any = None,
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        method, template, _ = operations()[operation_id]
        path = path or {}
        headers: dict[str, str] = {}
        if name:
            token = self.key.token(self.user(name), f"{name}@example.com")
            headers["Authorization"] = f"Bearer {token}"
        if "/workspaces/{id}" in template and header is not None:
            headers["X-Workspace-ID"] = str(path["id"] if header == "same" else header)
        if key:
            headers["Idempotency-Key"] = key
        response: httpx.Response = self.client.request(
            method, template.format(**path), headers=headers, json=json, params=params
        )
        assert_matches(operation_id, response)
        assert response.headers["x-correlation-id"]
        return response

    def workspace(self, owner: str) -> str:
        response = self.call("create_workspace", owner, json=WORKSPACE)
        assert response.status_code == 201
        workspace_id: str = response.json()["id"]
        return workspace_id

    def join(self, workspace_id: str, name: str, role: str) -> None:
        assert self.call("get_me", name).status_code == 200
        self.store.add_member(UUID(workspace_id), self.user(name), role)


@pytest.fixture
def api(signing_key: SigningKey) -> Iterator[Api]:
    app = create_app(Settings.model_validate(BASE))
    store = FakeStore()
    jwks = httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"keys": [signing_key.jwk()]})
        )
    )
    app.state.workspaces = WorkspaceService(FakeUnitOfWork(store))
    app.state.verifier = TokenVerifier(JwksCache("http://jwks.test", jwks), ISSUER, AUDIENCE)
    with TestClient(app, raise_server_exceptions=False) as client:
        yield Api(client, signing_key, store)


def test_implemented_routes_match_the_contract(api: Api) -> None:
    generated = api.client.get("/openapi.json").json()
    documented = operations()
    implemented = {
        operation["operationId"]: (method, path, operation)
        for path, item in generated["paths"].items()
        for method, operation in item.items()
    }
    # Sprint 0 and 1, Sprint 2 (contacts, groups, consent, templates, imports), and Sprint 3
    # slices 3.1 and 3.2: campaign drafts, preview, confirmation, launch controls, results
    # and the usage limit. Sprint 4 slice 4.1: overview, campaign and usage metrics;
    # slice 4.2: the seven inbox operations (conversations, history, replies, notes).
    assert len(implemented) == 73
    for operation_id, (method, path, operation) in implemented.items():
        assert documented[operation_id][:2] == (method, path)
        success = {code for code in operation["responses"] if code.startswith("2")}
        assert success <= documented[operation_id][2]["responses"].keys()


def test_health(api: Api) -> None:
    assert api.call("health_live", None).status_code == 200
    api.client.app.state.ping = lambda: None  # type: ignore[attr-defined]
    assert api.call("health_ready", None).status_code == 200

    def broken() -> None:
        raise OperationalError("SELECT 1", {}, Exception("down"))

    api.client.app.state.ping = broken  # type: ignore[attr-defined]
    assert api.call("health_ready", None).status_code == 503


def test_authentication_is_required(api: Api) -> None:
    for operation_id in ("get_me", "list_my_invitations", "list_workspaces"):
        assert api.call(operation_id, None).status_code == 401
    response = api.call("get_workspace", None, path={"id": uuid4()})
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_me(api: Api) -> None:
    body = api.call("get_me", "ani").json()
    assert body["email"] == "ani@example.com"
    assert body["messaging_mode"] == "MOCK"


def test_workspace_lifecycle_and_paging(api: Api) -> None:
    created = [api.workspace("ani") for _ in range(5)]
    assert api.call("create_workspace", "ani", json=WORKSPACE).status_code == 429
    api.workspace("budi")
    seen: list[str] = []
    cursor = None
    while True:
        params = {"limit": 2, **({"cursor": cursor} if cursor else {})}
        page = api.call("list_workspaces", "ani", params=params).json()
        seen += [item["id"] for item in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert seen == created
    changed = {**WORKSPACE, "name": "Baru"}
    response = api.call("update_workspace", "ani", path={"id": created[0]}, json=changed)
    assert response.json()["name"] == "Baru"


def test_invalid_input(api: Api) -> None:
    for bad in (
        {**WORKSPACE, "timezone": "Mars/Base"},
        {**WORKSPACE, "name": "  "},
        {**WORKSPACE, "role": "OWNER"},
    ):
        response = api.call("create_workspace", "ani", json=bad)
        assert response.status_code == 422
        assert "Mars/Base" not in response.text, "submitted values must not be echoed"
    for cursor in ("%%%", "bm90LWpzb24=", "e30="):
        response = api.call("list_workspaces", "ani", params={"cursor": cursor})
        assert response.status_code == 400
    assert api.call("list_workspaces", "ani", params={"limit": 101}).status_code == 422


def test_other_tenants_are_not_found(api: Api) -> None:
    mine, theirs = api.workspace("ani"), api.workspace("budi")
    before = dict(api.store.tenants[UUID(theirs)])
    body = {**WORKSPACE, "name": "Diambil alih"}
    for header, expected in (("same", 404), (mine, 400)):
        response = api.call(
            "update_workspace", "ani", path={"id": theirs}, header=header, json=body
        )
        assert response.status_code == expected
        response = api.call("get_workspace", "ani", path={"id": theirs}, header=header)
        assert response.status_code == expected
    assert api.call("get_workspace", "ani", path={"id": mine}, header=theirs).status_code == 400
    assert api.call("get_workspace", "ani", path={"id": mine}, header=None).status_code == 422
    assert api.store.tenants[UUID(theirs)] == before


def test_role_matrix(api: Api) -> None:
    workspace_id = api.workspace("owner")
    for role in ROLES[1:]:
        api.join(workspace_id, role.lower(), role)
    api.join(workspace_id, "target", "VIEWER")
    target = {"id": workspace_id, "user_id": api.user("target")}
    calls: dict[str, dict[str, Any]] = {
        "get_workspace": {"path": {"id": workspace_id}},
        "update_workspace": {"path": {"id": workspace_id}, "json": WORKSPACE},
        "list_members": {"path": {"id": workspace_id}},
        "invite_member": {
            "path": {"id": workspace_id},
            "json": {"email": "new@example.com", "role": "VIEWER"},
            "key": "matrix-key",
        },
        "update_member": {"path": target, "json": {"role": "ADMIN"}},
        "list_invitations": {"path": {"id": workspace_id}},
    }
    for operation_id, arguments in calls.items():
        allowed = operations()[operation_id][2]["x-roles"].split(",")
        for role in ROLES:
            status = api.call(operation_id, role.lower(), **arguments).status_code
            assert (status < 300) == (role in allowed), (operation_id, role, status)
            assert status < 300 or status == 403
    invitation = next(iter(api.store.invitations))
    path = {"id": workspace_id, "invitation_id": invitation}
    for role in reversed(ROLES):
        status = api.call("cancel_invitation", role.lower(), path=path).status_code
        assert status == (200 if role == "OWNER" else 403)


def test_revoked_member_is_denied_with_the_same_token(api: Api) -> None:
    workspace_id = api.workspace("owner")
    api.join(workspace_id, "budi", "ADMIN")
    path = {"id": workspace_id}
    assert api.call("get_workspace", "budi", path=path).status_code == 200
    target = {"id": workspace_id, "user_id": api.user("budi")}
    response = api.call("update_member", "owner", path=target, json={"status": "REVOKED"})
    assert response.json()["status"] == "REVOKED"
    assert api.call("get_workspace", "budi", path=path).status_code == 404
    assert api.call("list_workspaces", "budi").json()["items"] == []


def test_last_owner_is_protected(api: Api) -> None:
    workspace_id = api.workspace("owner")
    path = {"id": workspace_id, "user_id": api.user("owner")}
    for change in ({"role": "ADMIN"}, {"status": "REVOKED"}):
        response = api.call("update_member", "owner", path=path, json=change)
        assert (response.status_code, response.json()["code"]) == (409, "LAST_OWNER")
    api.join(workspace_id, "second", "OWNER")
    assert api.call("update_member", "owner", path=path, json={"role": "ADMIN"}).status_code == 200
    unknown = {"id": workspace_id, "user_id": uuid4()}
    response = api.call("update_member", "second", path=unknown, json={"role": "ADMIN"})
    assert response.status_code == 404
    response = api.call("update_member", "second", path=path, json={"role": "OWNER"})
    assert response.status_code == 422


def test_invitations(api: Api) -> None:
    workspace_id = api.workspace("owner")
    path = {"id": workspace_id}

    def invite(email: str, key: str, role: str = "OPERATOR") -> httpx.Response:
        body = {"email": email, "role": role}
        return api.call("invite_member", "owner", path=path, json=body, key=key)

    first = invite("Budi@Example.com", "invite-0001")
    assert first.status_code == 201
    assert first.json()["email"] == "budi@example.com"
    assert invite("budi@example.com", "invite-0001").json() == first.json()
    assert invite("budi@example.com", "invite-0001", "ADMIN").json()["code"] == (
        "IDEMPOTENCY_CONFLICT"
    )
    assert invite("budi@example.com", "invite-0002").json()["code"] == "ALREADY_INVITED"
    assert invite("owner@example.com", "invite-0003").json()["code"] == "ALREADY_MEMBER"
    assert invite("x@example.com", "short").status_code == 422
    assert len(api.store.invitations) == 1

    accept = {"id": first.json()["id"]}
    assert api.call("accept_invitation", "mallory", path=accept).status_code == 404
    assert api.call("list_my_invitations", "mallory").json()["items"] == []
    assert len(api.call("list_my_invitations", "budi").json()["items"]) == 1
    joined = api.call("accept_invitation", "budi", path=accept).json()
    assert (joined["id"], joined["role"]) == (workspace_id, "OPERATOR")
    assert api.call("accept_invitation", "budi", path=accept).status_code == 404

    cancelled = invite("citra@example.com", "invite-0004").json()["id"]
    cancel = {"id": workspace_id, "invitation_id": cancelled}
    assert api.call("cancel_invitation", "owner", path=cancel).json()["status"] == "CANCELLED"
    assert api.call("cancel_invitation", "owner", path=cancel).status_code == 409
    assert api.call("accept_invitation", "citra", path={"id": cancelled}).status_code == 404

    expired = invite("dewi@example.com", "invite-0005").json()["id"]
    api.store.invitations[UUID(expired)]["expires_at"] = datetime.now(UTC) - timedelta(seconds=1)
    assert api.call("accept_invitation", "dewi", path={"id": expired}).status_code == 404
    assert api.call("list_invitations", "owner", path=path).json()["items"] == []


def test_unexpected_errors_reveal_nothing(
    api: Api, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*_: object) -> None:
        raise RuntimeError("secret detail")

    monkeypatch.setattr(WorkspaceService, "profile", broken)
    token = api.key.token(uuid4(), "a@example.com")
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5173"}
    response = api.client.get("/api/v1/me", headers=headers)
    assert response.status_code == 500
    assert response.json()["code"] == "INTERNAL_ERROR"
    assert "secret detail" not in response.text
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    other = api.client.get("/health/live", headers={"Origin": "https://attacker.test"})
    assert "access-control-allow-origin" not in other.headers


def test_refused_write_is_not_reported_as_success(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If the role check in the service were bypassed, the database refusal must surface as 404."""
    workspace_id = api.workspace("owner")
    api.join(workspace_id, "admin", "ADMIN")
    api.join(workspace_id, "target", "VIEWER")
    tenant = UUID(workspace_id)
    before = (dict(api.store.tenants[tenant]), len(api.store.audit))
    monkeypatch.setattr("app.services.workspaces.OWNER_ONLY", frozenset({"OWNER", "ADMIN"}))

    body = {**WORKSPACE, "name": "Diubah admin"}
    response = api.call("update_workspace", "admin", path={"id": workspace_id}, json=body)
    assert response.status_code == 404
    target = {"id": workspace_id, "user_id": api.user("target")}
    response = api.call("update_member", "admin", path=target, json={"role": "ADMIN"})
    assert response.status_code == 404

    assert (dict(api.store.tenants[tenant]), len(api.store.audit)) == before
    assert api.store.members[tenant, api.user("target")]["role"] == "VIEWER"
