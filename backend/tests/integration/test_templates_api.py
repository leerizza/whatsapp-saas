"""Template endpoints and their outbox jobs against PostgreSQL (FR-07, contract x-roles).

Every response is checked against docs/API_CONTRACT.yaml by the Api helper. Submission and
sync run through the real worker with the MOCK adapter, so no provider is reached: UAT-007
is covered here for everything except a live provider answer, which stays BLOCKED while the
test WABA is blocked (UAT-021).
"""

from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import psycopg
import pytest

from app.db.session import Database
from app.integrations.whatsapp.base import ProviderTemplate
from app.integrations.whatsapp.mock import MockAdapter, MockScenario
from app.workers.outbox import OutboxWorker
from tests.integration.conftest import ROLES, SUPPRESSION_KEY, Api
from tests.unit.contract import operations

TEMPLATE_OPERATIONS = (
    "list_templates",
    "create_template",
    "get_template",
    "update_template",
    "submit_template",
    "archive_template",
    "sync_templates",
)
BODY = [{"type": "BODY", "text": "Halo, janji Anda besok."}]


def template_input(account_id: str, **overrides: Any) -> dict[str, Any]:
    return {
        "account_id": account_id,
        "name": f"pengingat_{uuid4().hex[:8]}",
        "language": "id",
        "category": "UTILITY",
        "components": BODY,
        **overrides,
    }


def allowed(operation_id: str) -> list[str]:
    roles: str = operations()[operation_id][2]["x-roles"]
    return roles.split(",")


@pytest.fixture
def scenario() -> MockScenario:
    return MockScenario()


@pytest.fixture
def adapter(scenario: MockScenario) -> MockAdapter:
    return MockAdapter(scenario)


@pytest.fixture
def worker(database: Database, adapter: MockAdapter) -> Iterator[OutboxWorker]:
    yield OutboxWorker(database, adapter, suppression_key=SUPPRESSION_KEY, jitter=lambda _: 0.0)


def drain(worker: OutboxWorker) -> None:
    while worker.run_once():
        pass


def connect_account(api: Api, workspace: str, worker: OutboxWorker) -> str:
    """Connects an account and lets the worker validate it, as the application does."""
    response = api.call(
        "connect_account",
        "owner",
        workspace=workspace,
        json={
            "waba_id": "waba-sintetis",
            "phone_number_id": f"pn-{uuid4().hex[:12]}",
            "label": "Nomor toko",
        },
        key=f"a-{uuid4()}",
    )
    assert response.status_code == 201, response.text
    account_id: str = response.json()["id"]
    assert (
        api.call(
            "validate_account",
            "owner",
            workspace=workspace,
            path={"id": account_id},
            key=f"v-{uuid4()}",
        ).status_code
        == 202
    )
    drain(worker)
    assert (
        api.call("account_status", "owner", workspace=workspace, path={"id": account_id}).json()[
            "status"
        ]
        == "CONNECTED"
    )
    return account_id


def create(api: Api, workspace: str, account_id: str, **overrides: Any) -> Any:
    response = api.call(
        "create_template",
        "owner",
        workspace=workspace,
        json=template_input(account_id, **overrides),
        key=f"t-{uuid4()}",
    )
    assert response.status_code == 201, response.text
    return response.json()


def versions(admin: psycopg.Connection, template_id: str) -> list[tuple[Any, ...]]:
    return admin.execute(
        "SELECT version, status, provider_template_id, provider_status_raw"
        " FROM app.template_versions WHERE template_id = %s ORDER BY version",
        (template_id,),
    ).fetchall()


def submit(api: Api, workspace: str, template_id: str) -> Any:
    return api.call(
        "submit_template",
        "owner",
        workspace=workspace,
        path={"id": template_id},
        key=f"s-{uuid4()}",
    )


def test_a_new_template_starts_as_a_draft_version(
    api: Api, workspace: str, worker: OutboxWorker, admin: psycopg.Connection
) -> None:
    account = connect_account(api, workspace, worker)
    created = create(api, workspace, account)
    assert (created["version"], created["status"]) == (1, "DRAFT")
    assert created["components"] == BODY
    assert versions(admin, created["id"]) == [(1, "DRAFT", None, None)]

    read = api.call("get_template", "owner", workspace=workspace, path={"id": created["id"]})
    assert read.status_code == 200
    assert read.json() == created
    listed = api.call("list_templates", "owner", workspace=workspace).json()
    assert [item["id"] for item in listed["items"]] == [created["id"]]


def test_duplicate_name_and_a_repeated_key(api: Api, workspace: str, worker: OutboxWorker) -> None:
    account = connect_account(api, workspace, worker)
    body = template_input(account)
    key = f"t-{uuid4()}"
    first = api.call("create_template", "owner", workspace=workspace, json=body, key=key)
    assert first.status_code == 201

    again = api.call("create_template", "owner", workspace=workspace, json=body, key=key)
    assert again.status_code == 201
    assert again.json() == first.json()

    duplicate = api.call(
        "create_template", "owner", workspace=workspace, json=body, key=f"t-{uuid4()}"
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "TEMPLATE_EXISTS"


def test_an_unknown_account_cannot_hold_a_template(api: Api, workspace: str) -> None:
    response = api.call(
        "create_template",
        "owner",
        workspace=workspace,
        json=template_input(str(uuid4())),
        key=f"t-{uuid4()}",
    )
    assert response.status_code == 422
    assert response.json()["code"] == "UNKNOWN_ACCOUNT"


def test_identity_is_fixed_while_wording_and_category_can_change(
    api: Api, workspace: str, worker: OutboxWorker, admin: psycopg.Connection
) -> None:
    account = connect_account(api, workspace, worker)
    created = create(api, workspace, account)

    renamed = api.call(
        "update_template",
        "owner",
        workspace=workspace,
        path={"id": created["id"]},
        json={**template_input(account), "components": BODY},
    )
    assert renamed.status_code == 422
    assert renamed.json()["code"] == "TEMPLATE_IDENTITY_FIXED"

    reworded = [{"type": "BODY", "text": "Halo, janji Anda lusa."}]
    changed = api.call(
        "update_template",
        "owner",
        workspace=workspace,
        path={"id": created["id"]},
        json={
            "account_id": account,
            "name": created["name"],
            "language": created["language"],
            "category": "MARKETING",
            "components": reworded,
        },
    )
    assert changed.status_code == 200
    body = changed.json()
    # The draft was rewritten in place: still version 1, new wording and category.
    assert (body["version"], body["category"], body["components"]) == (1, "MARKETING", reworded)
    assert versions(admin, created["id"]) == [(1, "DRAFT", None, None)]


def test_a_submitted_version_is_never_edited_but_gets_a_successor(
    api: Api, workspace: str, worker: OutboxWorker, admin: psycopg.Connection
) -> None:
    account = connect_account(api, workspace, worker)
    created = create(api, workspace, account)
    assert submit(api, workspace, created["id"]).status_code == 202
    drain(worker)
    stored = versions(admin, created["id"])
    assert len(stored) == 1
    version, status, provider_id, raw = stored[0]
    assert (version, status, raw) == (1, "PENDING", "MOCK_PENDING")
    assert provider_id.startswith("mock-tpl-")

    reworded = [{"type": "BODY", "text": "Halo, jadwal Anda berubah."}]
    changed = api.call(
        "update_template",
        "owner",
        workspace=workspace,
        path={"id": created["id"]},
        json={
            "account_id": account,
            "name": created["name"],
            "language": created["language"],
            "category": created["category"],
            "components": reworded,
        },
    )
    assert changed.status_code == 200
    assert changed.json()["version"] == 2
    assert [(row[0], row[1]) for row in versions(admin, created["id"])] == [
        (1, "PENDING"),
        (2, "DRAFT"),
    ]


def test_submitting_needs_a_connected_account_and_a_draft(
    api: Api, workspace: str, worker: OutboxWorker
) -> None:
    pending = api.call(
        "connect_account",
        "owner",
        workspace=workspace,
        json={
            "waba_id": "waba-sintetis",
            "phone_number_id": f"pn-{uuid4().hex[:12]}",
            "label": "Belum divalidasi",
        },
        key=f"a-{uuid4()}",
    ).json()["id"]
    created = create(api, workspace, pending)
    refused = submit(api, workspace, created["id"])
    assert refused.status_code == 409
    assert refused.json()["code"] == "ACCOUNT_NOT_CONNECTED"

    account = connect_account(api, workspace, worker)
    other = create(api, workspace, account)
    assert submit(api, workspace, other["id"]).status_code == 202
    drain(worker)
    again = submit(api, workspace, other["id"])
    assert again.status_code == 409
    assert again.json()["code"] == "VERSION_NOT_DRAFT"


def test_the_worker_records_a_refusal_on_the_version(
    api: Api,
    workspace: str,
    worker: OutboxWorker,
    scenario: MockScenario,
    admin: psycopg.Connection,
) -> None:
    account = connect_account(api, workspace, worker)
    created = create(api, workspace, account)
    scenario.refuse_templates[created["name"]] = "wording not allowed"
    assert submit(api, workspace, created["id"]).status_code == 202
    drain(worker)
    stored = versions(admin, created["id"])
    assert (stored[0][0], stored[0][1]) == (1, "REJECTED")
    assert "wording not allowed" in stored[0][3]
    read = api.call("get_template", "owner", workspace=workspace, path={"id": created["id"]})
    assert read.json()["status"] == "REJECTED"


def test_sync_records_what_the_provider_reports_without_duplicating(
    api: Api,
    workspace: str,
    worker: OutboxWorker,
    scenario: MockScenario,
    admin: psycopg.Connection,
) -> None:
    account = connect_account(api, workspace, worker)
    phone_number_id = api.call(
        "account_status", "owner", workspace=workspace, path={"id": account}
    ).json()["phone_number_id"]
    mine = create(api, workspace, account)
    scenario.provider_templates[phone_number_id] = [
        ProviderTemplate(
            provider_template_id="prov-1",
            name=mine["name"],
            language=mine["language"],
            category="UTILITY",
            status="APPROVED",
            provider_status_raw="APPROVED",
        ),
        ProviderTemplate(
            provider_template_id="prov-2",
            name="dibuat_di_meta",
            language="id",
            category="MARKETING",
            status="DISABLED",
            provider_status_raw="SOMETHING_NEW",
            components=[{"type": "BODY", "text": "Dari provider"}],
        ),
    ]
    response = api.call(
        "sync_templates",
        "owner",
        workspace=workspace,
        json={"account_id": account},
        key=f"y-{uuid4()}",
    )
    assert response.status_code == 202
    drain(worker)

    # The known template gained a version carrying the provider's ID and status.
    assert [(row[0], row[1], row[2]) for row in versions(admin, mine["id"])] == [
        (1, "DRAFT", None),
        (2, "APPROVED", "prov-1"),
    ]
    listed = api.call("list_templates", "owner", workspace=workspace).json()["items"]
    discovered = [item for item in listed if item["name"] == "dibuat_di_meta"]
    assert len(discovered) == 1
    assert discovered[0]["status"] == "DISABLED"
    assert discovered[0]["components"] == [{"type": "BODY", "text": "Dari provider"}]

    # Syncing again updates the same rows rather than adding more.
    scenario.provider_templates[phone_number_id][1] = ProviderTemplate(
        provider_template_id="prov-2",
        name="dibuat_di_meta",
        language="id",
        category="MARKETING",
        status="APPROVED",
        provider_status_raw="APPROVED",
    )
    assert (
        api.call(
            "sync_templates",
            "owner",
            workspace=workspace,
            json={"account_id": account},
            key=f"y-{uuid4()}",
        ).status_code
        == 202
    )
    drain(worker)
    assert len(versions(admin, mine["id"])) == 2
    listed = api.call("list_templates", "owner", workspace=workspace).json()["items"]
    discovered = [item for item in listed if item["name"] == "dibuat_di_meta"]
    assert (len(discovered), discovered[0]["status"]) == (1, "APPROVED")


def test_archiving_hides_the_template_and_stops_changes(
    api: Api, workspace: str, worker: OutboxWorker
) -> None:
    account = connect_account(api, workspace, worker)
    created = create(api, workspace, account)
    archived = api.call(
        "archive_template",
        "owner",
        workspace=workspace,
        path={"id": created["id"]},
        key=f"r-{uuid4()}",
    )
    assert archived.status_code == 200
    assert archived.json() == {"id": created["id"], "status": "ARCHIVED"}
    assert api.call("list_templates", "owner", workspace=workspace).json()["items"] == []

    read = api.call("get_template", "owner", workspace=workspace, path={"id": created["id"]})
    assert read.json()["status"] == "ARCHIVED"
    assert submit(api, workspace, created["id"]).json()["code"] == "TEMPLATE_ARCHIVED"
    changed = api.call(
        "update_template",
        "owner",
        workspace=workspace,
        path={"id": created["id"]},
        json={
            "account_id": account,
            "name": created["name"],
            "language": created["language"],
            "category": created["category"],
            "components": BODY,
        },
    )
    assert changed.json()["code"] == "TEMPLATE_ARCHIVED"


def test_another_workspace_cannot_reach_these_templates(
    api: Api, workspace: str, worker: OutboxWorker
) -> None:
    account = connect_account(api, workspace, worker)
    created = create(api, workspace, account)
    other = api.call(
        "create_workspace",
        "owner",
        json={"name": "Toko Terpisah", "category": "retail", "timezone": "Asia/Jakarta"},
    ).json()["id"]
    elsewhere: tuple[tuple[str, dict[str, Any]], ...] = (
        ("get_template", {}),
        ("submit_template", {"key": f"s-{uuid4()}"}),
        ("archive_template", {"key": f"r-{uuid4()}"}),
    )
    for operation_id, arguments in elsewhere:
        response = api.call(
            operation_id, "owner", workspace=other, path={"id": created["id"]}, **arguments
        )
        assert response.status_code == 404, operation_id


@pytest.mark.parametrize("operation_id", TEMPLATE_OPERATIONS)
def test_role_matrix_for_template_endpoints(
    api: Api, workspace: str, worker: OutboxWorker, admin: psycopg.Connection, operation_id: str
) -> None:
    account = connect_account(api, workspace, worker)
    _, template, operation = operations()[operation_id]
    needs_key = any(
        parameter.get("$ref", "").endswith("Idempotency")
        for parameter in operation.get("parameters", [])
    )
    for role in reversed(ROLES):
        # Each role acts on its own template, so one role's archive cannot turn the
        # next role's 403 into a 404.
        created = create(api, workspace, account)
        arguments: dict[str, Any] = {"workspace": workspace}
        if "{id}" in template:
            arguments["path"] = {"id": created["id"]}
        if needs_key:
            arguments["key"] = f"m-{uuid4()}"
        if operation_id == "create_template":
            arguments["json"] = template_input(account)
        elif operation_id == "update_template":
            arguments["json"] = {
                "account_id": account,
                "name": created["name"],
                "language": created["language"],
                "category": "UTILITY",
                "components": BODY,
            }
        elif operation_id == "sync_templates":
            arguments["json"] = {"account_id": account}

        before = admin.execute(
            "SELECT count(*) FROM app.templates WHERE tenant_id = %s", (workspace,)
        ).fetchone()
        response = api.call(operation_id, role.lower(), **arguments)
        if role in allowed(operation_id):
            assert response.status_code < 400, (operation_id, role, response.text)
        else:
            assert response.status_code == 403, (operation_id, role, response.text)
            after = admin.execute(
                "SELECT count(*) FROM app.templates WHERE tenant_id = %s", (workspace,)
            ).fetchone()
            assert after == before, (operation_id, role)
