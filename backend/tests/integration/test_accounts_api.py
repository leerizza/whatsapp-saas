"""WhatsApp account endpoints against PostgreSQL (FR-03, contract x-roles, D10, D15).

Every response is checked against docs/API_CONTRACT.yaml by the Api helper.
"""

from typing import Any
from uuid import uuid4

import psycopg

from tests.conftest import SigningKey
from tests.integration.conftest import ROLES, Api, Urls, serve
from tests.unit.contract import operations
from tests.unit.test_settings import META_TEST

ACCOUNT_OPERATIONS = (
    "list_accounts",
    "connect_account",
    "validate_account",
    "disconnect_account",
    "account_status",
)


def account_input(phone: str | None = None) -> dict[str, str]:
    return {
        "waba_id": "waba-sintetis",
        "phone_number_id": phone or f"pn-{uuid4().hex[:12]}",
        "label": "Nomor toko",
    }


def connect(api: Api, workspace: str, data: dict[str, str], key: str | None = None) -> Any:
    return api.call(
        "connect_account", "owner", workspace=workspace, json=data, key=key or f"k-{uuid4()}"
    )


def allowed(operation_id: str) -> list[str]:
    roles: str = operations()[operation_id][2]["x-roles"]
    return roles.split(",")


def accounts(admin: psycopg.Connection, workspace: str) -> list[tuple[Any, ...]]:
    return admin.execute(
        "SELECT id, status, label FROM app.whatsapp_accounts WHERE tenant_id = %s ORDER BY id",
        (workspace,),
    ).fetchall()


def test_connect_is_pending_mock_and_hides_nothing_secret(api: Api, workspace: str) -> None:
    response = connect(api, workspace, account_input())
    assert response.status_code == 201
    body = response.json()
    assert (body["mode"], body["status"], body["last_verified_at"]) == ("MOCK", "PENDING", None)
    assert not {"token", "access_token", "secret"} & body.keys()


def test_role_matrix_for_account_endpoints(
    api: Api, workspace: str, admin: psycopg.Connection
) -> None:
    created = connect(api, workspace, account_input()).json()
    for operation_id in ACCOUNT_OPERATIONS:
        for role in reversed(ROLES):
            before = accounts(admin, workspace)
            arguments: dict[str, Any] = {"workspace": workspace}
            if "{id}" in operations()[operation_id][1]:
                arguments["path"] = {"id": created["id"]}
            if operation_id == "connect_account":
                arguments["json"] = account_input()
            if operation_id in ("connect_account", "validate_account", "disconnect_account"):
                arguments["key"] = f"{operation_id}-{role}"
            status = api.call(operation_id, role.lower(), **arguments).status_code
            if role in allowed(operation_id):
                assert 200 <= status < 300, (operation_id, role, status)
            else:
                assert status == 403, (operation_id, role, status)
                assert accounts(admin, workspace) == before, (operation_id, role)
        # Leave the account usable for the next operation.
        if operation_id == "disconnect_account":
            connect(api, workspace, {**account_input(created["phone_number_id"])})


def test_non_members_and_missing_header(api: Api, workspace: str) -> None:
    created = connect(api, workspace, account_input()).json()
    assert api.call("get_me", "outsider").status_code == 200
    for operation_id in ACCOUNT_OPERATIONS:
        arguments: dict[str, Any] = {"workspace": workspace, "key": f"out-{operation_id}"}
        if "{id}" in operations()[operation_id][1]:
            arguments["path"] = {"id": created["id"]}
        if operation_id == "connect_account":
            arguments["json"] = account_input()
        assert api.call(operation_id, "outsider", **arguments).status_code == 404, operation_id
    assert api.call("list_accounts", "owner").status_code == 422


def test_idempotency_and_duplicates(
    api: Api, workspace: str, urls: Urls, signing_key: SigningKey
) -> None:
    data = account_input()
    first = connect(api, workspace, data, key="connect-0001")
    again = connect(api, workspace, data, key="connect-0001")
    assert (first.status_code, again.status_code) == (201, 201)
    assert again.json() == first.json()
    changed = connect(api, workspace, {**data, "label": "Lain"}, key="connect-0001")
    assert (changed.status_code, changed.json()["code"]) == (409, "IDEMPOTENCY_CONFLICT")
    duplicate = connect(api, workspace, data)
    assert (duplicate.status_code, duplicate.json()["code"]) == (409, "ACCOUNT_IN_USE")

    # Another workspace cannot take the same phone number ID, and learns only that much.
    assert api.call("get_me", "other").status_code == 200
    theirs = api.call("create_workspace", "other", json={**_workspace(), "name": "Lain"})
    response = api.call(
        "connect_account",
        "other",
        workspace=theirs.json()["id"],
        json=data,
        key="connect-0002",
    )
    assert (response.status_code, response.json()["code"]) == (409, "ACCOUNT_IN_USE")
    assert first.json()["id"] not in response.text


def test_disconnect_then_reconnect_keeps_the_account(api: Api, workspace: str) -> None:
    data = account_input()
    account = connect(api, workspace, data).json()
    path = {"id": account["id"]}
    response = api.call(
        "disconnect_account", "owner", workspace=workspace, path=path, key="disconnect-1"
    )
    assert (response.status_code, response.json()) == (
        202,
        {"id": account["id"], "status": "DISCONNECTED"},
    )
    validate = api.call("validate_account", "owner", workspace=workspace, path=path, key="val-0001")
    assert (validate.status_code, validate.json()["code"]) == (409, "ACCOUNT_DISCONNECTED")
    back = connect(api, workspace, {**data, "label": "Kembali"})
    assert (back.status_code, back.json()["id"], back.json()["status"]) == (
        201,
        account["id"],
        "PENDING",
    )


def test_validate_queues_one_job_per_key(
    api: Api, workspace: str, admin: psycopg.Connection
) -> None:
    account = connect(api, workspace, account_input()).json()
    path = {"id": account["id"]}
    first = api.call("validate_account", "owner", workspace=workspace, path=path, key="val-1111")
    again = api.call("validate_account", "owner", workspace=workspace, path=path, key="val-1111")
    assert first.status_code == 202 and first.json()["status"] == "QUEUED"
    assert again.json() == first.json()
    jobs = admin.execute(
        "SELECT id, kind, state FROM app.outbox_jobs WHERE account_id = %s", (account["id"],)
    ).fetchall()
    assert [(str(job[0]), job[1], job[2]) for job in jobs] == [
        (first.json()["id"], "VALIDATE_ACCOUNT", "PENDING")
    ]
    unknown = api.call(
        "validate_account", "owner", workspace=workspace, path={"id": uuid4()}, key="val-2222"
    )
    assert unknown.status_code == 404


def test_meta_test_accepts_only_the_configured_test_account(
    urls: Urls, signing_key: SigningKey
) -> None:
    settings = {key: value for key, value in META_TEST.items() if key.startswith(("meta", "mess"))}
    with serve(urls, signing_key, **settings) as api:
        assert api.call("get_me", "owner").status_code == 200
        workspace = api.call("create_workspace", "owner", json=_workspace()).json()["id"]
        wrong = connect(api, workspace, account_input())
        assert (wrong.status_code, wrong.json()["code"]) == (422, "ACCOUNT_NOT_ALLOWED")
        right = connect(
            api, workspace, {"waba_id": "waba-test", "phone_number_id": "pn-test", "label": "Uji"}
        )
        assert right.status_code == 201
        assert right.json()["mode"] == "META_TEST"


def _workspace() -> dict[str, str]:
    return {"name": "Toko Akun", "category": "retail", "timezone": "Asia/Jakarta"}
