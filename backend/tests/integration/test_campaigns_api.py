"""Campaign drafts, preview, confirmation and the usage limit against PostgreSQL.

Sprint 3 slice 3.1 (plan `docs/plans/SPRINT_3_PLAN.md`, D27 to D30). Synthetic contacts
only; the account and template are made through the real API and the MOCK worker, so no
provider is reached. Every response is checked against the contract by the Api helper.
Nothing here launches a campaign: no message, attempt or reservation exists afterwards.
"""

from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import psycopg
import pytest

from app.db.session import Database
from app.integrations.whatsapp.mock import MockAdapter, MockScenario
from app.workers.outbox import OutboxWorker
from tests.integration.campaign_world import (
    BODY,
    MAPPING,
    World,
    _consent,
    confirm,
    create,
    draft,
    validate,
    world_fixture,  # noqa: F401 - offers the `world` fixture
)
from tests.integration.conftest import SUPPRESSION_KEY, Api
from tests.integration.test_templates_api import template_input
from tests.unit.contract import operations

CAMPAIGN_OPERATIONS = (
    "list_campaigns",
    "create_campaign",
    "get_campaign",
    "update_campaign",
    "validate_campaign",
    "render_campaign_message",
    "confirm_campaign",
    "reopen_campaign",
    "get_usage_limit",
    "set_usage_limit",
)


@pytest.fixture
def scenario() -> MockScenario:
    return MockScenario()


@pytest.fixture
def worker(database: Database, scenario: MockScenario) -> Iterator[OutboxWorker]:
    yield OutboxWorker(
        database, MockAdapter(scenario), suppression_key=SUPPRESSION_KEY, jitter=lambda _: 0.0
    )


def test_the_preview_counts_every_reason_and_quotes_the_eligible(
    api: Api, world: World, admin: psycopg.Connection
) -> None:
    campaign = create(api, world)
    assert (campaign["status"], campaign["revision"], campaign["preview_hash"]) == (
        "DRAFT",
        1,
        None,
    )
    response = validate(api, world, campaign)
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["recipient_count"] == 8
    assert preview["duplicate_count"] == 2  # Siti and Budi are in both groups
    assert (preview["eligible_count"], preview["excluded_count"]) == (2, 6)
    assert preview["exclusion_counts"] == {
        "ARCHIVED": 1,
        "INVALID_NUMBER": 1,
        "OPTED_OUT": 1,
        "NO_CONSENT_FOR_PURPOSE": 2,  # Ani has none, Gita only for marketing
        "MISSING_VARIABLE": 1,
        "FREQUENCY_CAP": 0,
    }
    reasons = {item["full_name"]: item["reason"] for item in preview["exclusions"]}
    assert reasons["Dedi Sintetis"] == "OPTED_OUT"
    assert reasons["Hana Sintetis"] == "MISSING_VARIABLE"
    assert sorted(preview["sample_messages"]) == [
        "Halo Budi Sintetis, janji Anda pukul 09.00.",
        "Halo Siti Sintetis, janji Anda pukul 09.00.",
    ]
    # The synthetic MOCK tariff: 30 000 minor units per UTILITY message (D28).
    assert preview["quote"]["estimated_minor"] == 60_000
    assert preview["quote"]["is_mock"] is True
    stored = api.call(
        "get_campaign", "operator", workspace=world.workspace, path={"id": campaign["id"]}
    ).json()
    assert stored["preview_hash"] == preview["preview_hash"]
    # A preview writes nothing that sends.
    assert admin.execute(
        "SELECT count(*) FROM app.messages WHERE campaign_id = %s", (campaign["id"],)
    ).fetchone() == (0,)


def test_render_uses_the_server_renderer_for_one_recipient(api: Api, world: World) -> None:
    campaign = create(api, world)

    def render(contact: str | None) -> Any:
        params = {"contact_id": contact} if contact else None
        return api.call(
            "render_campaign_message",
            "operator",
            workspace=world.workspace,
            path={"id": campaign["id"]},
            params=params,
        )

    first = render(None).json()
    assert first["exclusion_reason"] is None
    assert first["components"] == [
        {
            "type": "body",
            "parameters": [
                {"type": "text", "text": first["body"].split(",")[0].removeprefix("Halo ")},
                {"type": "text", "text": "09.00"},
            ],
        }
    ]
    hana = render(world.contacts["hana"]).json()
    assert hana["missing_variables"] == ["2"]
    assert hana["body"] == "Halo Hana Sintetis, janji Anda pukul {{2}}."
    assert hana["exclusion_reason"] == "MISSING_VARIABLE"
    assert render(world.contacts["dedi"]).json()["exclusion_reason"] == "OPTED_OUT"
    assert render(str(uuid4())).status_code == 404


def test_only_owner_and_admin_confirm_and_the_scope_is_frozen(
    api: Api, world: World, admin: psycopg.Connection
) -> None:
    campaign = create(api, world)
    preview = validate(api, world, campaign).json()
    assert confirm(api, world, campaign["id"], preview, role="operator").status_code == 403
    low = confirm(api, world, campaign["id"], preview, budget=59_999)
    assert (low.status_code, low.json()["code"]) == (422, "BUDGET_TOO_LOW")
    forged = {**preview, "preview_hash": "0" * 64}
    assert confirm(api, world, campaign["id"], forged).json()["code"] == "PREVIEW_STALE"

    response = confirm(api, world, campaign["id"], preview, budget=75_000)
    assert response.status_code == 200, response.text
    confirmed = response.json()
    assert (confirmed["status"], confirmed["budget_minor"]) == ("READY", 75_000)
    assert confirmed["approved_at"] is not None
    frozen = admin.execute(
        "SELECT eligibility, count(*) FROM app.campaign_recipients WHERE campaign_id = %s"
        " AND snapshot_revision = 1 GROUP BY eligibility ORDER BY eligibility",
        (campaign["id"],),
    ).fetchall()
    assert frozen == [("ELIGIBLE", 2), ("EXCLUDED", 6)]
    # A confirmed campaign is not edited, validated or confirmed again.
    edit = api.call(
        "update_campaign",
        "operator",
        workspace=world.workspace,
        path={"id": campaign["id"]},
        json=draft(world, name="Ubah"),
    )
    assert edit.json()["code"] == "CAMPAIGN_NOT_EDITABLE"
    assert validate(api, world, confirmed).json()["code"] == "CAMPAIGN_NOT_DRAFT"
    audit = admin.execute(
        "SELECT action FROM app.audit_logs WHERE resource_id = %s ORDER BY occurred_at",
        (campaign["id"],),
    ).fetchall()
    assert [row[0] for row in audit] == ["campaign.created", "campaign.confirmed"]


def test_uat_023_a_change_after_the_preview_needs_a_fresh_one(
    api: Api, world: World, admin: psycopg.Connection
) -> None:
    campaign = create(api, world)
    preview = validate(api, world, campaign).json()
    # The draft changes: the revision moves and the preview is gone.
    changed = api.call(
        "update_campaign",
        "operator",
        workspace=world.workspace,
        path={"id": campaign["id"]},
        json=draft(world, group_ids=[world.groups[1]]),
    ).json()
    assert (changed["revision"], changed["preview_hash"]) == (2, None)
    stale = confirm(api, world, campaign["id"], preview)
    assert (stale.status_code, stale.json()["code"]) == (409, "STALE_REVISION")
    assert confirm(api, world, campaign["id"], preview, revision=2).json()["code"] == (
        "PREVIEW_STALE"
    )

    # The audience moves without an edit: Siti opts out after the preview.
    preview = validate(api, world, changed).json()
    assert preview["eligible_count"] == 2
    _consent(admin, world.workspace, world.contacts["siti"], "ALL", "REVOKED")
    moved = confirm(api, world, campaign["id"], preview)
    assert (moved.status_code, moved.json()["code"]) == (409, "PREVIEW_STALE")
    fresh = validate(api, world, changed).json()
    assert fresh["eligible_count"] == 1
    assert confirm(api, world, campaign["id"], fresh).status_code == 200


def test_reopen_returns_a_confirmed_campaign_to_a_draft(api: Api, world: World) -> None:
    campaign = create(api, world)
    preview = validate(api, world, campaign).json()
    confirmed = confirm(api, world, campaign["id"], preview).json()

    def reopen(revision: int) -> Any:
        return api.call(
            "reopen_campaign",
            "operator",
            workspace=world.workspace,
            path={"id": campaign["id"]},
            json={"revision": revision},
            key=f"r-{uuid4()}",
        )

    assert reopen(confirmed["revision"] + 1).json()["code"] == "STALE_REVISION"
    response = reopen(confirmed["revision"])
    assert response.status_code == 202, response.text
    reopened = response.json()
    assert (reopened["status"], reopened["revision"]) == ("DRAFT", 2)
    assert (reopened["approved_at"], reopened["preview_hash"]) == (None, None)
    assert reopen(2).json()["code"] == "CAMPAIGN_NOT_REOPENABLE"


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"purpose": "CONSENTED_MARKETING"}, "PURPOSE_CATEGORY_MISMATCH"),
        ({"variable_mapping": {"1": "full_name"}}, "VARIABLE_UNMAPPED"),
        ({"variable_mapping": {**MAPPING, "3": "email"}}, "VARIABLE_UNMAPPED"),
        ({"group_ids": []}, "NO_AUDIENCE"),
    ],
)
def test_validation_refuses_a_draft_that_cannot_be_sent(
    api: Api, world: World, changes: dict[str, Any], code: str
) -> None:
    campaign = create(api, world, **changes)
    response = validate(api, world, campaign)
    assert (response.status_code, response.json()["code"]) == (422, code)


def test_an_unapproved_template_cannot_be_validated(
    api: Api, world: World, worker: OutboxWorker
) -> None:
    draft_template = api.call(
        "create_template",
        "owner",
        workspace=world.workspace,
        json=template_input(world.account, components=BODY),
        key=f"t-{uuid4()}",
    ).json()
    campaign = create(api, world, template_version_id=draft_template["version_id"])
    assert validate(api, world, campaign).json()["code"] == "TEMPLATE_NOT_APPROVED"


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"group_ids": [str(uuid4())]}, "UNKNOWN_GROUP"),
        ({"account_id": str(uuid4())}, "UNKNOWN_ACCOUNT"),
        ({"template_version_id": str(uuid4())}, "UNKNOWN_TEMPLATE"),
        ({"variable_mapping": {"1": "phone_e164", "2": "attr:jam"}}, "VARIABLE_SOURCE_INVALID"),
        ({"audience_filter": {"tag": "vip"}}, "FILTER_UNSUPPORTED"),
    ],
)
def test_a_draft_only_refers_to_this_workspace(
    api: Api, world: World, changes: dict[str, Any], code: str
) -> None:
    response = api.call(
        "create_campaign",
        "operator",
        workspace=world.workspace,
        json=draft(world, **changes),
        key=f"c-{uuid4()}",
    )
    assert (response.status_code, response.json()["code"]) == (422, code)


def test_the_frequency_cap_comes_from_the_owners_limit(
    api: Api, world: World, admin: psycopg.Connection
) -> None:
    default = api.call("get_usage_limit", "operator", workspace=world.workspace).json()
    assert (default["configured"], default["limit_minor"], default["frequency_cap"]) == (
        False,
        0,
        1,
    )
    assert default["quiet_hours"] == {"start": "21:00", "end": "08:00"}
    # Siti's message of another campaign reached its first attempt an hour ago.
    earlier = create(api, world, name="Kampanye lain")
    sent = admin.execute(
        "INSERT INTO app.messages (tenant_id, account_id, contact_id, direction, status,"
        " campaign_id, created_at) VALUES (%s, %s, %s, 'OUTBOUND', 'ACCEPTED', %s,"
        " now() - interval '1 hour') RETURNING id",
        (world.workspace, world.account, world.contacts["siti"], earlier["id"]),
    ).fetchone()
    assert sent is not None
    admin.execute(
        "INSERT INTO app.message_attempts (tenant_id, message_id, attempt_no, started_at,"
        " finished_at, outcome) VALUES (%s, %s, 1, now() - interval '1 hour',"
        " now() - interval '1 hour', 'ACCEPTED')",
        (world.workspace, sent[0]),
    )
    campaign = create(api, world)
    capped = validate(api, world, campaign).json()
    assert capped["exclusion_counts"]["FREQUENCY_CAP"] == 1
    assert capped["eligible_count"] == 1

    limit = {
        "limit_minor": 1_000_000,
        "currency": "IDR",
        "frequency_cap": 2,
        "quiet_hours": {"start": "22:00", "end": "07:30"},
    }
    denied = api.call(
        "set_usage_limit", "admin", workspace=world.workspace, json=limit, key=f"l-{uuid4()}"
    )
    assert denied.status_code == 403
    response = api.call(
        "set_usage_limit", "owner", workspace=world.workspace, json=limit, key=f"l-{uuid4()}"
    )
    assert response.status_code == 200, response.text
    saved = response.json()
    assert (saved["configured"], saved["limit_minor"], saved["frequency_cap"]) == (
        True,
        1_000_000,
        2,
    )
    assert saved["quiet_hours"] == {"start": "22:00", "end": "07:30"}
    assert validate(api, world, campaign).json()["eligible_count"] == 2


def test_a_limit_cannot_drop_below_what_is_reserved(
    api: Api, world: World, admin: psycopg.Connection
) -> None:
    limit = {"limit_minor": 100_000, "currency": "IDR", "frequency_cap": 1}
    assert (
        api.call(
            "set_usage_limit", "owner", workspace=world.workspace, json=limit, key=f"l-{uuid4()}"
        ).status_code
        == 200
    )
    admin.execute(
        "UPDATE app.workspace_limits SET reserved_minor = 60000 WHERE tenant_id = %s",
        (world.workspace,),
    )
    lower = api.call(
        "set_usage_limit",
        "owner",
        workspace=world.workspace,
        json={**limit, "limit_minor": 50_000},
        key=f"l-{uuid4()}",
    )
    assert (lower.status_code, lower.json()["code"]) == (422, "LIMIT_BELOW_RESERVED")


def test_list_filters_by_status_and_name(api: Api, world: World) -> None:
    first = create(api, world, name="Pengingat 100% hadir")
    create(api, world, name="Status pesanan")
    preview = validate(api, world, first).json()
    confirm(api, world, first["id"], preview)

    def names(**params: str) -> list[str]:
        response = api.call("list_campaigns", "operator", workspace=world.workspace, params=params)
        return [item["name"] for item in response.json()["items"]]

    assert names(status="READY") == ["Pengingat 100% hadir"]
    assert names(q="100%") == ["Pengingat 100% hadir"]
    assert names(q="_") == []  # a literal underscore, not a wildcard
    assert names() == ["Status pesanan", "Pengingat 100% hadir"]


def test_role_matrix_for_campaign_operations(api: Api, world: World) -> None:
    campaign = create(api, world)
    for operation_id in CAMPAIGN_OPERATIONS:
        roles = operations()[operation_id][2]["x-roles"].split(",")
        assert "VIEWER" not in roles, operation_id
    paths: dict[str, dict[str, Any] | None] = {
        "list_campaigns": None,
        "get_campaign": {"id": campaign["id"]},
        "render_campaign_message": {"id": campaign["id"]},
        "get_usage_limit": None,
    }
    for operation_id, path in paths.items():
        for role, status in (("viewer", 403), ("operator", 200)):
            response = api.call(operation_id, role, workspace=world.workspace, path=path)
            assert response.status_code == status, (operation_id, role)
    viewer = api.call(
        "create_campaign",
        "viewer",
        workspace=world.workspace,
        json=draft(world),
        key=f"c-{uuid4()}",
    )
    assert viewer.status_code == 403
    # Someone outside the workspace learns nothing.
    assert (
        api.call(
            "get_campaign", "stranger", workspace=world.workspace, path={"id": campaign["id"]}
        ).status_code
        == 404
    )


def test_another_workspace_cannot_reach_a_campaign(api: Api, world: World) -> None:
    campaign = create(api, world)
    assert api.call("get_me", "outsider").status_code == 200
    other = api.call(
        "create_workspace",
        "outsider",
        json={"name": "Toko Lain", "category": "retail", "timezone": "Asia/Jakarta"},
    ).json()["id"]
    for operation_id in ("get_campaign", "render_campaign_message"):
        response = api.call(operation_id, "outsider", workspace=other, path={"id": campaign["id"]})
        assert response.status_code == 404, operation_id
    listed = api.call("list_campaigns", "outsider", workspace=other).json()["items"]
    assert listed == []
