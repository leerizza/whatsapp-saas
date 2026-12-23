"""Aggregate metrics against PostgreSQL (Sprint 4 slice 4.1, D37, D40; UAT-026, UAT-018 in part).

Contacts are synthetic and the adapter is the in-process MOCK. Delivery, read and reply
facts are written as the webhook processor writes them, because this file tests what the
metrics count, not how status events arrive (that is UAT-017 in test_campaign_dispatch).
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from sqlalchemy import text

from app.db.session import Database
from app.integrations.whatsapp.mock import MockAdapter, MockScenario
from app.workers.outbox import OutboxWorker
from tests.integration.campaign_world import (
    World,
    _consent,
    _contact,
    _group,
    world_fixture,  # noqa: F401 - offers the `world` fixture
)
from tests.integration.conftest import SUPPRESSION_KEY, WORKSPACE, Api, person
from tests.integration.test_campaign_dispatch import control, fetch, ready, set_limit
from tests.integration.test_templates_api import drain

RATE = 30_000  # the synthetic MOCK tariff per UTILITY message (D28)


@pytest.fixture
def scenario() -> MockScenario:
    return MockScenario()


@pytest.fixture
def adapter(scenario: MockScenario) -> MockAdapter:
    return MockAdapter(scenario)


@pytest.fixture
def worker(database: Database, adapter: MockAdapter) -> Iterator[OutboxWorker]:
    yield OutboxWorker(database, adapter, suppression_key=SUPPRESSION_KEY, jitter=lambda _: 0.0)


def overview(api: Api, world: World, role: str = "viewer", **params: Any) -> Any:
    return api.call("overview_metrics", role, workspace=world.workspace, params=params)


def campaign_metrics(api: Api, world: World, role: str = "viewer", **params: Any) -> Any:
    return api.call("campaign_metrics", role, workspace=world.workspace, params=params)


def deliver(admin: psycopg.Connection, message_id: Any, status: str, at: datetime) -> None:
    """What the webhook processor leaves behind for a status event (see UAT-017)."""
    admin.execute("UPDATE app.messages SET status = %s WHERE id = %s", (status, message_id))
    admin.execute(
        "INSERT INTO app.message_events (tenant_id, message_id, event_key, type, occurred_at)"
        " SELECT tenant_id, id, %s, %s, %s FROM app.messages WHERE id = %s",
        (f"test:{uuid4()}", status, at, message_id),
    )


def reply(admin: psycopg.Connection, message_id: Any, at: datetime) -> None:
    admin.execute(
        "INSERT INTO app.messages (tenant_id, account_id, contact_id, direction, status,"
        " provider_message_id, payload, received_at)"
        " SELECT tenant_id, account_id, contact_id, 'INBOUND', 'RECEIVED', %s, '{}', %s"
        " FROM app.messages WHERE id = %s",
        (f"wamid.IN.{uuid4().hex}", at, message_id),
    )


@pytest.fixture
def finished(
    api: Api,
    world: World,
    worker: OutboxWorker,
    scenario: MockScenario,
    admin: psycopg.Connection,
) -> tuple[Any, dict[str, Any]]:
    """Five consenting contacts: three accepted, one refused, one timed out (UNKNOWN). Then
    one is read and one delivered; one replies in time, the other a day too late."""
    names = ["satu", "dua", "tiga", "empat", "lima"]
    people = {
        name: _contact(admin, world.workspace, f"Uji {name}", f"+62813000001{index}")
        for index, name in enumerate(names)
    }
    for contact in people.values():
        _consent(admin, world.workspace, contact, "APPOINTMENT", "GRANTED")
    scenario.outcomes["+628130000013"] = "REJECT"
    scenario.outcomes["+628130000014"] = "TIMEOUT"
    group = _group(admin, world.workspace, f"Analitik {uuid4().hex[:6]}", list(people.values()))
    set_limit(api, world)
    campaign = ready(api, world, group_ids=[group])
    assert control(api, world, "start", campaign).status_code == 202
    drain(worker)
    messages = {
        name: admin.execute(
            "SELECT id FROM app.messages WHERE campaign_id = %s AND contact_id = %s",
            (campaign["id"], contact),
        ).fetchone()[0]  # type: ignore[index]
        for name, contact in people.items()
    }
    delivered = datetime.now(UTC) - timedelta(hours=30)
    deliver(admin, messages["satu"], "DELIVERED", delivered)
    deliver(admin, messages["satu"], "READ", delivered + timedelta(minutes=5))
    deliver(admin, messages["dua"], "DELIVERED", delivered)
    # A duplicate of an old event, under another key: still one delivered message.
    deliver(admin, messages["dua"], "DELIVERED", delivered)
    reply(admin, messages["satu"], delivered + timedelta(hours=1))
    reply(admin, messages["dua"], delivered + timedelta(hours=25))
    return campaign, messages


def test_uat_026_nothing_sent_gives_unknown_rates_not_zero(api: Api, world: World) -> None:
    response = overview(api, world)
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["accepted"], body["delivered"], body["attempted"]) == (0, 0, 0)
    for name in ("delivery_rate", "read_rate", "reply_rate", "failure_rate"):
        assert body[name] is None, name
    assert body["estimated_minor"] == 0
    assert body["actual_minor"] is None
    assert body["attribution_rule"] == "REPLY_WITHIN_24H_OF_DELIVERY"
    # Seven active contacts in the world; four of them reachable with a standing grant.
    assert (body["contacts"], body["eligible"]) == (7, 4)


def test_uat_026_mixed_outcomes_count_unique_messages(
    api: Api, world: World, finished: tuple[Any, dict[str, Any]]
) -> None:
    campaign, _ = finished
    body = campaign_metrics(api, world, campaign_id=campaign["id"]).json()
    assert {
        key: body[key]
        for key in (
            "queued",
            "accepted",
            "sent",
            "delivered",
            "read",
            "failed",
            "skipped",
            "unknown",
            "attempted",
            "delivered_recipients",
            "unique_replies",
        )
    } == {
        "queued": 0,
        "accepted": 3,
        "sent": 2,
        "delivered": 2,
        "read": 1,
        "failed": 1,
        "skipped": 0,
        "unknown": 1,
        "attempted": 5,
        "delivered_recipients": 2,
        "unique_replies": 1,  # the reply 25 hours after delivery is outside the window
    }
    assert body["delivery_rate"] == pytest.approx(2 / 3)
    assert body["read_rate"] == pytest.approx(1 / 2)
    assert body["reply_rate"] == pytest.approx(1 / 2)
    assert body["failure_rate"] == pytest.approx(1 / 5)
    # Estimates stay distinct from actual charges: accepted and UNKNOWN keep their
    # reservation, the refused one gave it back, and MOCK reports no charge.
    assert body["estimated_minor"] == 4 * RATE
    assert body["actual_minor"] is None
    assert body["currency"] == "IDR"
    assert fetch(api, world, campaign)["status"] == "COMPLETED_WITH_ERRORS"


def test_overview_covers_the_period_and_refuses_a_bad_one(
    api: Api, world: World, finished: tuple[Any, dict[str, Any]]
) -> None:
    body = overview(api, world).json()
    assert (body["accepted"], body["active_campaigns"]) == (3, 0)
    assert body["contacts"] == 12  # seven from the world, five added
    earlier = overview(
        api,
        world,
        period_start="2026-01-01T00:00:00+07:00",
        period_end="2026-02-01T00:00:00+07:00",
    ).json()
    assert (earlier["accepted"], earlier["delivery_rate"]) == (0, None)
    backwards = overview(
        api,
        world,
        period_start="2026-02-01T00:00:00+07:00",
        period_end="2026-01-01T00:00:00+07:00",
    )
    assert backwards.status_code == 422
    assert backwards.json()["code"] == "PERIOD_INVALID"


def test_uat_018_viewers_read_aggregates_and_never_rows(
    api: Api, world: World, finished: tuple[Any, dict[str, Any]]
) -> None:
    campaign, _ = finished
    for role in ("owner", "admin", "operator", "viewer"):
        assert overview(api, world, role).status_code == 200, role
        assert campaign_metrics(api, world, role, campaign_id=campaign["id"]).status_code == 200
        usage = api.call("usage_metrics", role, workspace=world.workspace)
        assert usage.status_code == 200, role
        assert usage.json()["configured"] is True
        assert usage.json()["reserved_minor"] == 4 * RATE
    # The rows behind the numbers stay closed to a viewer.
    results = api.call(
        "campaign_results", "viewer", workspace=world.workspace, path={"id": campaign["id"]}
    )
    assert results.status_code == 403


def test_metrics_never_cross_workspaces(
    api: Api, world: World, finished: tuple[Any, dict[str, Any]]
) -> None:
    campaign, _ = finished
    # A stranger to the workspace learns nothing, not even that it exists.
    assert overview(api, world, "stranger").status_code == 404
    other = api.call("create_workspace", "stranger", json=WORKSPACE)
    assert other.status_code == 201, other.text
    # Naming this workspace's campaign from another workspace counts nothing.
    foreign = api.call(
        "campaign_metrics",
        "stranger",
        workspace=other.json()["id"],
        params={"campaign_id": campaign["id"]},
    ).json()
    assert (foreign["accepted"], foreign["contacts"], foreign["estimated_minor"]) == (0, 0, 0)


def test_the_functions_answer_members_only_even_if_called_directly(
    database: Database, world: World, finished: tuple[Any, dict[str, Any]]
) -> None:
    """Defence in depth (D40): with the workspace context set but no membership, the
    functions return no row at all, so a bug in the API check would still leak nothing."""
    stranger = person("stranger-direct")
    start, end = datetime.now(UTC) - timedelta(days=60), datetime.now(UTC) + timedelta(days=1)
    with database.transaction(stranger, UUID(world.workspace)) as connection:
        metrics = connection.execute(
            text("SELECT * FROM app.workspace_metrics(:s, :e, NULL)"), {"s": start, "e": end}
        ).all()
        usage = connection.execute(
            text("SELECT * FROM app.workspace_usage(:at)"), {"at": datetime.now(UTC)}
        ).all()
    assert metrics == []
    assert usage == []
