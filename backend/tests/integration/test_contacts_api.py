"""Contact, group and consent endpoints against PostgreSQL (FR-04, contract x-roles, D18).

Every response is checked against docs/API_CONTRACT.yaml by the Api helper. Covers
UAT-004 (duplicates and a repeated commit key), UAT-035 (a future grant is refused and an
older grant does not lift an opt-out) and the Sprint 2 part of UAT-002 and UAT-031.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import psycopg
import pytest

from app.core.suppression import identifier_hash
from tests.conftest import SigningKey
from tests.integration.conftest import ROLES, SUPPRESSION_KEY, Api, Urls, serve
from tests.unit.contract import operations

CONTACT_OPERATIONS = (
    "list_contacts",
    "create_contact",
    "get_contact",
    "update_contact",
    "archive_contact",
    "list_consent",
    "grant_consent",
    "revoke_consent",
    "list_groups",
    "create_group",
    "update_group",
    "delete_group",
    "list_group_members",
    "replace_group_members",
)


def phone() -> str:
    return f"+6281{uuid4().int % 10**9:09d}"


def contact_input(**overrides: Any) -> dict[str, Any]:
    return {"full_name": "Siti Sintetis", "phone_number": phone(), **overrides}


def consent_input(**overrides: Any) -> dict[str, Any]:
    return {
        "scope": "APPOINTMENT",
        "source": "formulir-pendaftaran",
        "occurred_at": datetime.now(UTC).isoformat(),
        "evidence_ref": "berkas-sintetis-1",
        **overrides,
    }


def opt_out_input(**overrides: Any) -> dict[str, Any]:
    return {"source": "telepon", "occurred_at": datetime.now(UTC).isoformat(), **overrides}


def allowed(operation_id: str) -> list[str]:
    roles: str = operations()[operation_id][2]["x-roles"]
    return roles.split(",")


def create(api: Api, workspace: str, name: str = "owner", **overrides: Any) -> Any:
    response = api.call(
        "create_contact",
        name,
        workspace=workspace,
        json=contact_input(**overrides),
        key=f"c-{uuid4()}",
    )
    assert response.status_code == 201, response.text
    return response.json()


def make_group(api: Api, workspace: str, name: str | None = None) -> Any:
    response = api.call(
        "create_group",
        "owner",
        workspace=workspace,
        json={"name": name or f"Grup {uuid4().hex[:8]}"},
        key=f"g-{uuid4()}",
    )
    assert response.status_code == 201, response.text
    return response.json()


def read(api: Api, workspace: str, contact_id: str, name: str = "owner") -> tuple[Any, str]:
    response = api.call("get_contact", name, workspace=workspace, path={"id": contact_id})
    assert response.status_code == 200, response.text
    return response.json(), response.headers["ETag"]


def rows(admin: psycopg.Connection, table: str, workspace: str) -> list[tuple[Any, ...]]:
    return admin.execute(
        f"SELECT * FROM app.{table} WHERE tenant_id = %s",  # noqa: S608 - fixed table names
        (workspace,),
    ).fetchall()


def test_create_read_update_and_archive(api: Api, workspace: str) -> None:
    created = create(api, workspace, full_name="Budi Sintetis", tags=["langganan"])
    assert (created["consent_status"], created["status"]) == ("UNKNOWN", "ACTIVE")

    body, revision = read(api, workspace, created["id"])
    assert body == created

    changed = api.call(
        "update_contact",
        "owner",
        workspace=workspace,
        path={"id": created["id"]},
        json={"full_name": "Budi Sintetis Jr", "tags": ["langganan", "vip"]},
        extra={"If-Match": revision},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["full_name"] == "Budi Sintetis Jr"
    assert changed.headers["ETag"] != revision

    archived = api.call("archive_contact", "owner", workspace=workspace, path={"id": created["id"]})
    assert archived.status_code == 200
    assert archived.json() == {"id": created["id"], "status": "ARCHIVED"}

    listed = api.call("list_contacts", "owner", workspace=workspace).json()
    assert created["id"] not in [item["id"] for item in listed["items"]]
    only_archived = api.call(
        "list_contacts", "owner", workspace=workspace, params={"status": "ARCHIVED"}
    ).json()
    assert [item["id"] for item in only_archived["items"]] == [created["id"]]


def test_an_edit_needs_the_revision_it_read(api: Api, workspace: str) -> None:
    created = create(api, workspace)
    _, revision = read(api, workspace, created["id"])
    first = api.call(
        "update_contact",
        "owner",
        workspace=workspace,
        path={"id": created["id"]},
        json={"full_name": "Nama Baru"},
        extra={"If-Match": revision},
    )
    assert first.status_code == 200
    stale = api.call(
        "update_contact",
        "owner",
        workspace=workspace,
        path={"id": created["id"]},
        json={"full_name": "Nama Lain"},
        extra={"If-Match": revision},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "STALE_REVISION"
    assert read(api, workspace, created["id"])[0]["full_name"] == "Nama Baru"

    wildcard = api.call(
        "update_contact",
        "owner",
        workspace=workspace,
        path={"id": created["id"]},
        json={"full_name": "Nama Lain"},
        extra={"If-Match": "*"},
    )
    assert wildcard.status_code == 422


def test_duplicates_and_a_repeated_key(api: Api, workspace: str) -> None:
    number = phone()
    body = contact_input(phone_number=number)
    key = f"c-{uuid4()}"
    first = api.call("create_contact", "owner", workspace=workspace, json=body, key=key)
    assert first.status_code == 201

    again = api.call("create_contact", "owner", workspace=workspace, json=body, key=key)
    assert again.status_code == 201
    assert again.json() == first.json()

    other_payload = api.call(
        "create_contact", "owner", workspace=workspace, json=contact_input(), key=key
    )
    assert other_payload.status_code == 409
    assert other_payload.json()["code"] == "IDEMPOTENCY_CONFLICT"

    duplicate = api.call(
        "create_contact", "owner", workspace=workspace, json=body, key=f"c-{uuid4()}"
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "CONTACT_EXISTS"


def test_consent_grant_opt_out_and_history(
    api: Api, workspace: str, admin: psycopg.Connection
) -> None:
    created = create(api, workspace)
    number = created["phone_number"]

    future = api.call(
        "grant_consent",
        "owner",
        workspace=workspace,
        path={"id": created["id"]},
        json=consent_input(occurred_at=(datetime.now(UTC) + timedelta(days=2)).isoformat()),
        key=f"k-{uuid4()}",
    )
    assert future.status_code == 422
    assert not rows(admin, "contact_consents", workspace)

    granted = api.call(
        "grant_consent",
        "owner",
        workspace=workspace,
        path={"id": created["id"]},
        json=consent_input(),
        key=f"k-{uuid4()}",
    )
    assert granted.status_code == 201
    assert read(api, workspace, created["id"])[0]["consent_status"] == "GRANTED"

    revoked = api.call(
        "revoke_consent",
        "owner",
        workspace=workspace,
        path={"id": created["id"]},
        json=opt_out_input(),
        key=f"k-{uuid4()}",
    )
    assert revoked.status_code == 201
    assert read(api, workspace, created["id"])[0]["consent_status"] == "REVOKED"

    stored = admin.execute(
        "SELECT identifier_hash, reason FROM app.suppressions WHERE tenant_id = %s", (workspace,)
    ).fetchall()
    assert stored == [(identifier_hash(SUPPRESSION_KEY, "PHONE", number), "OPT_OUT")]

    # Opting out again keeps the first suppression and still answers.
    repeated = api.call(
        "revoke_consent",
        "owner",
        workspace=workspace,
        path={"id": created["id"]},
        json=opt_out_input(),
        key=f"k-{uuid4()}",
    )
    assert repeated.status_code == 201
    assert len(rows(admin, "suppressions", workspace)) == 1

    # UAT-035: a grant dated before the opt-out does not bring consent back.
    older = api.call(
        "grant_consent",
        "owner",
        workspace=workspace,
        path={"id": created["id"]},
        json=consent_input(occurred_at=(datetime.now(UTC) - timedelta(days=3)).isoformat()),
        key=f"k-{uuid4()}",
    )
    assert older.status_code == 201
    assert read(api, workspace, created["id"])[0]["consent_status"] == "REVOKED"

    history = api.call(
        "list_consent", "owner", workspace=workspace, path={"id": created["id"]}
    ).json()
    # Newest first: the back-dated grant, the repeated opt-out, the first one, the grant.
    assert [item["action"] for item in history["items"]] == [
        "GRANTED",
        "REVOKED",
        "REVOKED",
        "GRANTED",
    ]
    assert {item["scope"] for item in history["items"]} == {"ALL", "APPOINTMENT"}

    # The revocation is stored as ALL and belongs to every purpose's history.
    for purpose in ("APPOINTMENT", "CUSTOMER_CARE"):
        filtered = api.call(
            "list_consent",
            "owner",
            workspace=workspace,
            path={"id": created["id"]},
            params={"scope": purpose},
        ).json()
        assert "REVOKED" in [item["action"] for item in filtered["items"]], purpose


def test_an_operator_records_an_opt_out_and_nothing_else(api: Api, workspace: str) -> None:
    created = create(api, workspace)
    assert (
        api.call(
            "revoke_consent",
            "operator",
            workspace=workspace,
            path={"id": created["id"]},
            json=opt_out_input(),
            key=f"k-{uuid4()}",
        ).status_code
        == 201
    )
    denied: tuple[tuple[str, dict[str, Any]], ...] = (
        ("grant_consent", {"json": consent_input(), "key": f"k-{uuid4()}"}),
        ("list_consent", {}),
    )
    for operation_id, arguments in denied:
        response = api.call(
            operation_id, "operator", workspace=workspace, path={"id": created["id"]}, **arguments
        )
        assert response.status_code == 403, operation_id


def test_an_opt_out_without_the_server_key_changes_nothing(
    urls: Urls, signing_key: SigningKey, admin: psycopg.Connection
) -> None:
    with serve(urls, signing_key, suppression_hash_key=None) as api:
        assert api.call("get_me", "owner").status_code == 200
        created_workspace = api.call(
            "create_workspace",
            "owner",
            json={"name": "Toko Sunyi", "category": "retail", "timezone": "Asia/Jakarta"},
        ).json()["id"]
        created = create(api, created_workspace)
        response = api.call(
            "revoke_consent",
            "owner",
            workspace=created_workspace,
            path={"id": created["id"]},
            json=opt_out_input(),
            key=f"k-{uuid4()}",
        )
        assert response.status_code == 503
        assert response.json()["code"] == "SUPPRESSION_UNAVAILABLE"
        assert not rows(admin, "contact_consents", created_workspace)
        assert not rows(admin, "suppressions", created_workspace)


def test_groups_membership_and_deletion(api: Api, workspace: str) -> None:
    group = make_group(api, workspace, "Pelanggan Tetap")
    assert (
        api.call(
            "create_group",
            "owner",
            workspace=workspace,
            json={"name": "Pelanggan Tetap"},
            key=f"g-{uuid4()}",
        ).json()["code"]
        == "GROUP_EXISTS"
    )

    renamed = api.call(
        "update_group",
        "owner",
        workspace=workspace,
        path={"id": group["id"]},
        json={"name": "Pelanggan Setia", "description": "Sintetis"},
    )
    assert renamed.status_code == 200
    assert renamed.json()["description"] == "Sintetis"

    first, second = create(api, workspace), create(api, workspace)
    key = f"m-{uuid4()}"
    members = {"contact_ids": [first["id"], second["id"]]}
    assert (
        api.call(
            "replace_group_members",
            "owner",
            workspace=workspace,
            path={"id": group["id"]},
            json=members,
            key=key,
        ).status_code
        == 200
    )
    # The same key and payload answers the same way without changing anything.
    assert (
        api.call(
            "replace_group_members",
            "owner",
            workspace=workspace,
            path={"id": group["id"]},
            json=members,
            key=key,
        ).status_code
        == 200
    )
    listed = api.call(
        "list_group_members", "owner", workspace=workspace, path={"id": group["id"]}
    ).json()
    assert {item["id"] for item in listed["items"]} == {first["id"], second["id"]}

    # Replacing with one id removes the other; the contact itself stays.
    api.call(
        "replace_group_members",
        "owner",
        workspace=workspace,
        path={"id": group["id"]},
        json={"contact_ids": [first["id"]]},
        key=f"m-{uuid4()}",
    )
    listed = api.call(
        "list_group_members", "owner", workspace=workspace, path={"id": group["id"]}
    ).json()
    assert [item["id"] for item in listed["items"]] == [first["id"]]

    deleted = api.call("delete_group", "owner", workspace=workspace, path={"id": group["id"]})
    assert deleted.status_code == 200
    assert api.call("list_groups", "owner", workspace=workspace).json()["items"] == []
    assert read(api, workspace, second["id"])[0]["id"] == second["id"]


def test_membership_refuses_a_contact_from_another_workspace(api: Api, workspace: str) -> None:
    group = make_group(api, workspace)
    other = api.call(
        "create_workspace",
        "owner",
        json={"name": "Toko Lain", "category": "retail", "timezone": "Asia/Jakarta"},
    ).json()["id"]
    stranger = create(api, other)
    response = api.call(
        "replace_group_members",
        "owner",
        workspace=workspace,
        path={"id": group["id"]},
        json={"contact_ids": [stranger["id"]]},
        key=f"m-{uuid4()}",
    )
    assert response.status_code == 422
    assert response.json()["code"] == "UNKNOWN_CONTACT"


def test_filters_narrow_the_list(api: Api, workspace: str) -> None:
    plain = create(api, workspace, full_name="Ani Tanpa Tag")
    tagged = create(api, workspace, full_name="Ani Bertag", tags=["vip"])
    group = make_group(api, workspace)
    api.call(
        "replace_group_members",
        "owner",
        workspace=workspace,
        path={"id": group["id"]},
        json={"contact_ids": [tagged["id"]]},
        key=f"m-{uuid4()}",
    )
    api.call(
        "grant_consent",
        "owner",
        workspace=workspace,
        path={"id": plain["id"]},
        json=consent_input(),
        key=f"k-{uuid4()}",
    )

    def ids(**params: Any) -> set[str]:
        body = api.call("list_contacts", "owner", workspace=workspace, params=params).json()
        return {item["id"] for item in body["items"]}

    assert ids() == {plain["id"], tagged["id"]}
    assert ids(tag="vip") == {tagged["id"]}
    assert ids(group_id=group["id"]) == {tagged["id"]}
    assert ids(consent="GRANTED") == {plain["id"]}
    assert ids(consent="UNKNOWN") == {tagged["id"]}
    assert ids(q="Bertag") == {tagged["id"]}
    assert ids(q=tagged["phone_number"]) == {tagged["id"]}
    # A wildcard in the term is literal, not a match-everything.
    assert ids(q="%") == set()


def test_another_workspace_cannot_reach_these_contacts(api: Api, workspace: str) -> None:
    created = create(api, workspace)
    other = api.call(
        "create_workspace",
        "owner",
        json={"name": "Toko Terpisah", "category": "retail", "timezone": "Asia/Jakarta"},
    ).json()["id"]
    for operation_id, arguments in (
        ("get_contact", {}),
        ("archive_contact", {}),
        ("update_contact", {"json": {"full_name": "x"}, "extra": {"If-Match": '"nonsense"'}}),
        ("grant_consent", {"json": consent_input(), "key": f"k-{uuid4()}"}),
        ("revoke_consent", {"json": opt_out_input(), "key": f"k-{uuid4()}"}),
        ("list_consent", {}),
    ):
        response = api.call(
            operation_id, "owner", workspace=other, path={"id": created["id"]}, **arguments
        )
        assert response.status_code == 404, operation_id


@pytest.mark.parametrize("operation_id", CONTACT_OPERATIONS)
def test_role_matrix_for_contact_endpoints(
    api: Api, workspace: str, admin: psycopg.Connection, operation_id: str
) -> None:
    """Each role gets its own contact and group, so a successful delete by one role
    cannot turn the next role's 403 into a 404."""
    _, template, operation = operations()[operation_id]
    needs_key = any(
        parameter.get("$ref", "").endswith("Idempotency")
        for parameter in operation.get("parameters", [])
    )
    for role in reversed(ROLES):
        contact = create(api, workspace)
        group = make_group(api, workspace)
        arguments: dict[str, Any] = {"workspace": workspace}
        if "{id}" in template:
            on_group = "contact-groups" in template
            arguments["path"] = {"id": group["id"] if on_group else contact["id"]}
        if needs_key:
            arguments["key"] = f"r-{uuid4()}"
        if operation_id == "create_contact":
            arguments["json"] = contact_input()
        elif operation_id == "update_contact":
            arguments["json"] = {"full_name": "Uji Peran"}
            arguments["extra"] = {"If-Match": read(api, workspace, contact["id"])[1]}
        elif operation_id in ("create_group", "update_group"):
            arguments["json"] = {"name": f"Grup {uuid4().hex[:8]}"}
        elif operation_id == "replace_group_members":
            arguments["json"] = {"contact_ids": [contact["id"]]}
        elif operation_id == "grant_consent":
            arguments["json"] = consent_input()
        elif operation_id == "revoke_consent":
            arguments["json"] = opt_out_input()

        before = rows(admin, "contacts", workspace), rows(admin, "contact_groups", workspace)
        response = api.call(operation_id, role.lower(), **arguments)
        if role in allowed(operation_id):
            assert response.status_code < 400, (operation_id, role, response.text)
        else:
            assert response.status_code == 403, (operation_id, role, response.text)
            after = rows(admin, "contacts", workspace), rows(admin, "contact_groups", workspace)
            assert after == before, (operation_id, role)


def test_a_clock_slightly_ahead_does_not_stop_an_opt_out(
    api: Api, workspace: str, admin: psycopg.Connection
) -> None:
    created = create(api, workspace)

    def opt_out(ahead: timedelta) -> int:
        return api.call(
            "revoke_consent",
            "owner",
            workspace=workspace,
            path={"id": created["id"]},
            json={**opt_out_input(), "occurred_at": (datetime.now(UTC) + ahead).isoformat()},
            key=f"k-{uuid4()}",
        ).status_code

    assert opt_out(timedelta(minutes=2)) == 422
    assert opt_out(timedelta(seconds=30)) == 201
    # Stored as the server's own time. The API and the database may differ by a moment.
    stored = admin.execute(
        "SELECT occurred_at < now() + interval '10 seconds' FROM app.contact_consents"
        " WHERE contact_id = %s",
        (created["id"],),
    ).fetchall()
    assert stored == [(True,)]
