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
from app.integrations.whatsapp.base import (
    Account,
    ListResult,
    ProviderTemplate,
    SubmitResult,
    TemplateDraft,
    TemplateListFailed,
    TemplateRefused,
    TemplateUnknown,
)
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


# Submission and sync rules (D20) ----------------------------------------------------

REWORDED = [{"type": "BODY", "text": "Halo, jadwal Anda berubah."}]


class ScriptedAdapter(MockAdapter):
    """MOCK whose next answers can be replaced, and which can act during a submission."""

    answers: list[SubmitResult]
    listing: TemplateListFailed | None = None
    during: Any = None

    def submit_template(self, account: Account, draft: TemplateDraft) -> SubmitResult:
        if self.during is not None:
            self.during()
        taken = super().submit_template(account, draft)
        return self.answers.pop(0) if self.answers else taken

    def list_templates(self, account: Account) -> ListResult:
        return self.listing or super().list_templates(account)


@pytest.fixture
def scripted(scenario: MockScenario) -> ScriptedAdapter:
    adapter = ScriptedAdapter(scenario)
    adapter.answers = []
    return adapter


@pytest.fixture
def scripted_worker(database: Database, scripted: ScriptedAdapter) -> OutboxWorker:
    return OutboxWorker(database, scripted, suppression_key=SUPPRESSION_KEY, jitter=lambda _: 0.0)


def edit(api: Api, workspace: str, template: Any, **changes: Any) -> Any:
    fields = ("account_id", "name", "language", "category", "components")
    return api.call(
        "update_template",
        "owner",
        workspace=workspace,
        path={"id": template["id"]},
        json={field: template[field] for field in fields} | changes,
    )


def read(api: Api, workspace: str, template: Any) -> Any:
    return api.call(
        "get_template", "owner", workspace=workspace, path={"id": template["id"]}
    ).json()


def sync(api: Api, workspace: str, account: str, worker: OutboxWorker) -> str:
    response = api.call(
        "sync_templates",
        "owner",
        workspace=workspace,
        json={"account_id": account},
        key=f"y-{uuid4()}",
    )
    assert response.status_code == 202
    drain(worker)
    job: str = response.json()["id"]
    return job


def provider_has(
    admin: psycopg.Connection, scenario: MockScenario, account: str, *found: ProviderTemplate
) -> None:
    row = admin.execute(
        "SELECT phone_number_id FROM app.whatsapp_accounts WHERE id = %s", (account,)
    ).fetchone()
    assert row is not None
    scenario.provider_templates[row[0]] = list(found)


def reported(template: Any, **changes: Any) -> ProviderTemplate:
    values = {
        "provider_template_id": "prov-1",
        "name": template["name"],
        "language": template["language"],
        "category": template["category"],
        "status": "APPROVED",
        "provider_status_raw": "APPROVED",
        "components": template["components"],
    }
    return ProviderTemplate(**(values | changes))


def job_state(admin: psycopg.Connection, job: str) -> Any:
    return admin.execute(
        "SELECT state, last_error FROM app.outbox_jobs WHERE id = %s", (job,)
    ).fetchone()


def test_a_draft_cannot_change_while_it_is_being_submitted(
    api: Api, workspace: str, scripted: ScriptedAdapter, scripted_worker: OutboxWorker
) -> None:
    template = create(api, workspace, connect_account(api, workspace, scripted_worker))
    first = submit(api, workspace, template["id"])
    codes = [edit(api, workspace, template, components=REWORDED).json()["code"]]
    # A second request with another key is the same job.
    assert submit(api, workspace, template["id"]).json() == first.json()
    scripted.during = lambda: codes.append(
        edit(api, workspace, template, components=REWORDED).json()["code"]
    )
    drain(scripted_worker)
    assert codes == ["SUBMISSION_IN_PROGRESS"] * 2
    stored = read(api, workspace, template)
    assert (stored["status"], stored["components"]) == ("PENDING", BODY)
    assert [draft.components for draft in scripted.submitted] == [BODY]


def test_a_submission_stopped_by_the_account_can_be_repeated(
    api: Api, workspace: str, worker: OutboxWorker, adapter: MockAdapter, admin: psycopg.Connection
) -> None:
    account = connect_account(api, workspace, worker)
    template = create(api, workspace, account)
    set_status = "UPDATE app.whatsapp_accounts SET status = %s WHERE id = %s"
    assert submit(api, workspace, template["id"]).status_code == 202
    admin.execute(set_status, ("RESTRICTED", account))
    drain(worker)
    assert adapter.submitted == []
    admin.execute(set_status, ("CONNECTED", account))
    assert submit(api, workspace, template["id"]).status_code == 202
    drain(worker)
    assert len(adapter.submitted) == 1
    assert read(api, workspace, template)["status"] == "PENDING"


def test_a_refusal_that_is_not_about_the_wording_keeps_the_draft(
    api: Api, workspace: str, scripted: ScriptedAdapter, scripted_worker: OutboxWorker
) -> None:
    template = create(api, workspace, connect_account(api, workspace, scripted_worker))
    scripted.answers = [TemplateRefused("provider refused (401)", False, "190", verdict=False)]
    submit(api, workspace, template["id"])
    drain(scripted_worker)
    assert read(api, workspace, template)["status"] == "DRAFT"
    assert submit(api, workspace, template["id"]).status_code == 202
    drain(scripted_worker)
    assert read(api, workspace, template)["status"] == "PENDING"


@pytest.mark.parametrize("listed", ["same", "other", "absent"])
def test_an_unknown_outcome_is_settled_only_by_a_sync(
    api: Api,
    workspace: str,
    scripted: ScriptedAdapter,
    scripted_worker: OutboxWorker,
    scenario: MockScenario,
    admin: psycopg.Connection,
    listed: str,
) -> None:
    account = connect_account(api, workspace, scripted_worker)
    template = create(api, workspace, account)
    scripted.answers = [TemplateUnknown("no answer after the request was sent")]
    submit(api, workspace, template["id"])
    drain(scripted_worker)
    # Neither a refusal nor a plain draft, and nothing sends it again.
    assert submit(api, workspace, template["id"]).json()["code"] == "SUBMISSION_UNKNOWN"
    changed = edit(api, workspace, template, components=REWORDED)
    assert changed.json()["code"] == "SUBMISSION_UNKNOWN"
    assert len(scripted.submitted) == 1

    # A list that could not be read settles nothing.
    scripted.listing = TemplateListFailed("provider answered 401", retryable=False)
    sync(api, workspace, account, scripted_worker)
    assert submit(api, workspace, template["id"]).json()["code"] == "SUBMISSION_UNKNOWN"
    scripted.listing = None

    sample = [{**BODY[0], "example": {"body_text": [["x"]]}}]
    found = {
        "same": [reported(template, components=sample)],
        "other": [reported(template, components=REWORDED)],
        "absent": [],
    }[listed]
    provider_has(admin, scenario, account, *found)
    sync(api, workspace, account, scripted_worker)
    states = [(row[0], row[1], row[2]) for row in versions(admin, template["id"])]
    if listed == "same":
        assert states == [(1, "APPROVED", "prov-1")]
        return
    expected = [(1, "DRAFT", None)] + ([(2, "APPROVED", "prov-1")] if found else [])
    assert states == expected
    # The draft is shown, not hidden by what the sync found, and can be submitted again.
    assert read(api, workspace, template)["status"] == "DRAFT"
    assert submit(api, workspace, template["id"]).status_code == 202
    drain(scripted_worker)
    assert len(scripted.submitted) == 2


def test_an_interrupted_submission_is_not_sent_again(
    api: Api,
    workspace: str,
    scripted: ScriptedAdapter,
    scripted_worker: OutboxWorker,
    admin: psycopg.Connection,
) -> None:
    template = create(api, workspace, connect_account(api, workspace, scripted_worker))
    job = submit(api, workspace, template["id"]).json()["id"]

    def crash() -> None:
        raise RuntimeError("the worker stopped")

    scripted.during = crash
    scripted_worker.run_once()
    scripted.during = None
    admin.execute("UPDATE app.outbox_jobs SET available_at = now() WHERE id = %s", (job,))
    drain(scripted_worker)
    assert scripted.submitted == []
    assert job_state(admin, job) == ("DONE", "outcome unknown after an interruption")
    assert submit(api, workspace, template["id"]).json()["code"] == "SUBMISSION_UNKNOWN"


def test_a_job_that_gives_up_before_sending_leaves_a_draft(
    api: Api,
    workspace: str,
    scripted: ScriptedAdapter,
    scripted_worker: OutboxWorker,
    admin: psycopg.Connection,
) -> None:
    template = create(api, workspace, connect_account(api, workspace, scripted_worker))
    job = submit(api, workspace, template["id"]).json()["id"]
    admin.execute("UPDATE app.outbox_jobs SET attempts = 100 WHERE id = %s", (job,))
    scripted.answers = [TemplateRefused("rate limited", retryable=True, code="429")]
    drain(scripted_worker)
    assert job_state(admin, job) == ("FAILED", "rate limited")
    assert edit(api, workspace, template, components=REWORDED).status_code == 200


def test_a_second_version_edits_the_provider_template(
    api: Api,
    workspace: str,
    worker: OutboxWorker,
    adapter: MockAdapter,
    scenario: MockScenario,
    admin: psycopg.Connection,
) -> None:
    account = connect_account(api, workspace, worker)
    template = create(api, workspace, account)
    submit(api, workspace, template["id"])
    drain(worker)
    provider_id = versions(admin, template["id"])[0][2]
    assert edit(api, workspace, template, components=REWORDED).json()["version"] == 2
    # The provider does not accept an edit during its review.
    locked = submit(api, workspace, template["id"])
    assert (locked.status_code, locked.json()["code"]) == (409, "PROVIDER_VERSION_LOCKED")

    approved = reported(template, provider_template_id=provider_id)
    provider_has(admin, scenario, account, approved)
    sync(api, workspace, account, worker)
    assert submit(api, workspace, template["id"]).status_code == 202
    drain(worker)
    sent = adapter.submitted[-1]
    assert (sent.provider_template_id, sent.category_changed) == (provider_id, False)
    # The edit replaced version 1 at the provider, so only version 2 is in use.
    assert [row[:3] for row in versions(admin, template["id"])] == [
        (1, "ARCHIVED", provider_id),
        (2, "PENDING", provider_id),
    ]
    rejected = reported(
        template,
        provider_template_id=provider_id,
        status="REJECTED",
        provider_status_raw="REJECTED",
        components=REWORDED,
    )
    provider_has(admin, scenario, account, rejected)
    sync(api, workspace, account, worker)
    assert [row[1] for row in versions(admin, template["id"])] == ["ARCHIVED", "REJECTED"]


def test_a_refused_edit_leaves_the_approved_version_in_use(
    api: Api, workspace: str, worker: OutboxWorker, scenario: MockScenario, admin: Any
) -> None:
    template = create(api, workspace, connect_account(api, workspace, worker))
    scenario.template_status[template["name"]] = "APPROVED"
    submit(api, workspace, template["id"])
    drain(worker)
    edit(api, workspace, template, components=REWORDED)
    scenario.refuse_templates[template["name"]] = "wording not allowed"
    submit(api, workspace, template["id"])
    drain(worker)
    assert [row[1] for row in versions(admin, template["id"])] == ["APPROVED", "REJECTED"]


def test_relabelling_an_approved_template_needs_a_new_version(
    api: Api, workspace: str, worker: OutboxWorker, adapter: MockAdapter, scenario: MockScenario
) -> None:
    template = create(api, workspace, connect_account(api, workspace, worker), category="MARKETING")
    scenario.template_status[template["name"]] = "APPROVED"
    submit(api, workspace, template["id"])
    drain(worker)
    changed = edit(api, workspace, template, category="UTILITY").json()
    assert (changed["version"], changed["status"], changed["category"]) == (2, "DRAFT", "UTILITY")
    submit(api, workspace, template["id"])
    drain(worker)
    assert adapter.submitted[-1].category_changed


def test_sync_follows_a_category_the_provider_changed(
    api: Api, workspace: str, worker: OutboxWorker, scenario: MockScenario, admin: Any
) -> None:
    account = connect_account(api, workspace, worker)
    template = create(api, workspace, account)
    submit(api, workspace, template["id"])
    drain(worker)
    provider_id = versions(admin, template["id"])[0][2]
    moved = reported(template, provider_template_id=provider_id, category="MARKETING")
    provider_has(admin, scenario, account, moved)
    sync(api, workspace, account, worker)
    stored = read(api, workspace, template)
    assert (stored["category"], stored["status"]) == ("MARKETING", "APPROVED")
    # An unknown category does not hold back the status.
    paused = reported(
        template, provider_template_id=provider_id, category="NEW_KIND", status="PAUSED"
    )
    provider_has(admin, scenario, account, paused)
    sync(api, workspace, account, worker)
    stored = read(api, workspace, template)
    assert (stored["category"], stored["status"]) == ("MARKETING", "PAUSED")


def test_one_unusable_template_does_not_stop_a_sync(
    api: Api, workspace: str, worker: OutboxWorker, scenario: MockScenario, admin: Any
) -> None:
    account = connect_account(api, workspace, worker)
    good = template_input(account)
    provider_has(
        admin,
        scenario,
        account,
        reported(template_input(account), provider_template_id="a", category="TRANSACTIONAL"),
        reported(template_input(account), provider_template_id="b", components=[{"x": "\x00"}]),
        reported(good, provider_template_id="c"),
    )
    job = sync(api, workspace, account, worker)
    assert job_state(admin, job) == ("DONE", "3 templates read, 2 skipped")
    listed = api.call("list_templates", "owner", workspace=workspace).json()["items"]
    assert [item["name"] for item in listed] == [good["name"]]


def test_a_failed_sync_is_not_reported_as_done(
    api: Api, workspace: str, scripted: ScriptedAdapter, scripted_worker: OutboxWorker, admin: Any
) -> None:
    account = connect_account(api, workspace, scripted_worker)
    scripted.listing = TemplateListFailed("provider answered 401", retryable=False)
    job = sync(api, workspace, account, scripted_worker)
    assert job_state(admin, job) == ("FAILED", "provider answered 401")
    scripted.listing = TemplateListFailed("provider unreachable", retryable=True)
    job = api.call(
        "sync_templates",
        "owner",
        workspace=workspace,
        json={"account_id": account},
        key=f"y-{uuid4()}",
    ).json()["id"]
    scripted_worker.run_once()
    assert job_state(admin, job) == ("PENDING", "provider unreachable")


def test_an_account_of_another_mode_is_refused(
    api: Api, workspace: str, worker: OutboxWorker, adapter: MockAdapter, admin: psycopg.Connection
) -> None:
    account = connect_account(api, workspace, worker)
    queued, waiting = create(api, workspace, account), create(api, workspace, account)
    assert submit(api, workspace, queued["id"]).status_code == 202
    admin.execute("UPDATE app.whatsapp_accounts SET mode = 'META_TEST' WHERE id = %s", (account,))
    drain(worker)
    # The worker refused what was already queued, and the draft is free again.
    assert adapter.submitted == []
    assert read(api, workspace, queued)["status"] == "DRAFT"
    answers = [
        submit(api, workspace, waiting["id"]),
        api.call(
            "sync_templates",
            "owner",
            workspace=workspace,
            json={"account_id": account},
            key=f"y-{uuid4()}",
        ),
        api.call(
            "validate_account",
            "owner",
            workspace=workspace,
            path={"id": account},
            key=f"v-{uuid4()}",
        ),
    ]
    assert [(answer.status_code, answer.json()["code"]) for answer in answers] == [
        (409, "ACCOUNT_MODE_MISMATCH")
    ] * 3
