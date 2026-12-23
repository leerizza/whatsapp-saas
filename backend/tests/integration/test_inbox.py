"""The inbox against PostgreSQL (Sprint 4 slice 4.2, D34 to D36, D39; UAT-022).

Contacts are synthetic and the adapter is the in-process MOCK. Conversations are written
as the webhook processor leaves them, except in the one flow that goes through the real
signed webhook. Times are relative to now, a minute away from the window's edge; the
worker's clock is moved forward to let a queued reply outlive its window.
"""

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from sqlalchemy import text as sql
from sqlalchemy.exc import DBAPIError

from app.core.security import Principal
from app.db.session import Database
from app.integrations.whatsapp.mock import MockAdapter, MockScenario
from app.workers.outbox import OutboxWorker
from tests.conftest import SigningKey
from tests.integration.campaign_world import (
    World,
    world_fixture,  # noqa: F401 - offers the `world` fixture
)
from tests.integration.conftest import SUPPRESSION_KEY, WORKSPACE, Api, Urls, serve
from tests.integration.test_campaign_dispatch import set_limit
from tests.integration.test_templates_api import drain
from tests.integration.test_webhooks import SECRET, VERIFY, inbound, post

SERVICE_RATE = 10_000  # the synthetic MOCK SERVICE tariff (migration 0010)
UTILITY_RATE = 30_000


@pytest.fixture
def scenario() -> MockScenario:
    return MockScenario()


@pytest.fixture
def adapter(scenario: MockScenario) -> MockAdapter:
    return MockAdapter(scenario)


@pytest.fixture
def worker(database: Database, adapter: MockAdapter) -> Iterator[OutboxWorker]:
    yield OutboxWorker(database, adapter, suppression_key=SUPPRESSION_KEY, jitter=lambda _: 0.0)


def conversation(
    admin: psycopg.Connection, world: World, contact: str, ago: timedelta, text: str = "Halo"
) -> str:
    """What the webhook processor leaves for an inbound message `ago` before now."""
    at = datetime.now(UTC) - ago
    row = admin.execute(
        "INSERT INTO app.conversations (tenant_id, account_id, contact_id, last_inbound_at)"
        " VALUES (%s, %s, %s, %s) ON CONFLICT (tenant_id, account_id, contact_id)"
        " DO UPDATE SET last_inbound_at = EXCLUDED.last_inbound_at RETURNING id",
        (world.workspace, world.account, world.contacts[contact], at),
    ).fetchone()
    assert row is not None
    admin.execute(
        "INSERT INTO app.messages (tenant_id, account_id, contact_id, conversation_id, direction,"
        " status, provider_message_id, payload, received_at)"
        " VALUES (%s, %s, %s, %s, 'INBOUND', 'RECEIVED', %s, %s::jsonb, %s)",
        (
            world.workspace,
            world.account,
            world.contacts[contact],
            row[0],
            f"wamid.IN.{uuid4().hex}",
            json.dumps({"type": "text", "text": text}),
            at,
        ),
    )
    return str(row[0])


def call(api: Api, world: World, operation: str, role: str = "operator", **kwargs: Any) -> Any:
    return api.call(operation, role, workspace=world.workspace, **kwargs)


def reply(api: Api, world: World, conv: str, body: Any, role: str = "operator") -> Any:
    return call(api, world, "reply_message", role, path={"id": conv}, json=body, key=f"r-{uuid4()}")


def text(words: str = "Baik, kami cek dulu.") -> dict[str, Any]:
    return {"type": "TEXT", "text": words}


def template(world: World, purpose: str = "APPOINTMENT", **variables: str) -> dict[str, Any]:
    values = variables or {"1": "Siti", "2": "09.00"}
    return {
        "type": "TEMPLATE",
        "template_version_id": world.version,
        "variables": values,
        "purpose": purpose,
    }


def refused(response: Any) -> str:
    assert response.status_code == 422, response.text
    return str(response.json()["code"])


def outbound(admin: psycopg.Connection, world: World, contact: str) -> list[tuple[Any, ...]]:
    return admin.execute(
        "SELECT status, last_error_code, attempt_count FROM app.messages"
        " WHERE contact_id = %s AND direction = 'OUTBOUND' AND campaign_id IS NULL"
        " ORDER BY created_at",
        (world.contacts[contact],),
    ).fetchall()


def reserved(admin: psycopg.Connection, world: World) -> int:
    row = admin.execute(
        "SELECT coalesce(sum(reserved_minor), 0) FROM app.workspace_limits WHERE tenant_id = %s",
        (world.workspace,),
    ).fetchone()
    assert row is not None
    return int(row[0])


EDGE = timedelta(hours=23, minutes=59)
PAST = timedelta(hours=24, minutes=1)


def test_uat_022_free_text_only_inside_the_window(
    api: Api, world: World, worker: OutboxWorker, admin: psycopg.Connection
) -> None:
    set_limit(api, world)
    # Ani never gave consent: free text in the window answers her, as she wrote first.
    inside = conversation(admin, world, "ani", EDGE)
    response = reply(api, world, inside, text())
    assert response.status_code == 202, response.text
    assert response.json()["status"] == "PENDING"  # recorded and queued, not sent
    drain(worker)
    assert outbound(admin, world, "ani") == [("ACCEPTED", None, 1)]
    assert reserved(admin, world) == SERVICE_RATE

    outside = conversation(admin, world, "budi", PAST)
    assert refused(reply(api, world, outside, text())) == "WINDOW_CLOSED"
    assert outbound(admin, world, "budi") == []


def test_uat_022_templates_outside_the_window_need_consent_for_their_purpose(
    api: Api, world: World, worker: OutboxWorker, admin: psycopg.Connection
) -> None:
    set_limit(api, world)
    old = timedelta(days=3)
    siti = conversation(admin, world, "siti", old)
    response = reply(api, world, siti, template(world))
    assert response.status_code == 202, response.text
    assert response.json()["body"] == "Halo Siti, janji Anda pukul 09.00."
    drain(worker)
    assert outbound(admin, world, "siti") == [("ACCEPTED", None, 1)]

    ani = conversation(admin, world, "ani", old)
    assert refused(reply(api, world, ani, template(world))) == "NO_CONSENT_FOR_PURPOSE"
    # The purpose decides the category (D29): a UTILITY template is not marketing.
    gita = conversation(admin, world, "gita", old)
    response = reply(api, world, gita, template(world, "CONSENTED_MARKETING"))
    assert refused(response) == "PURPOSE_CATEGORY_MISMATCH"
    assert refused(reply(api, world, siti, template(world, **{"1": "Siti"}))) == "MISSING_VARIABLE"
    # Dedi opted out: nothing reaches him, not a template and not text in the window.
    dedi = conversation(admin, world, "dedi", timedelta(minutes=5))
    assert refused(reply(api, world, dedi, template(world))) == "CONTACT_SUPPRESSED"
    assert refused(reply(api, world, dedi, text())) == "CONTACT_SUPPRESSED"
    for contact in ("ani", "gita", "dedi"):
        assert outbound(admin, world, contact) == []


def test_uat_022_a_reply_that_waited_past_the_window_is_not_sent(
    api: Api,
    world: World,
    database: Database,
    adapter: MockAdapter,
    admin: psycopg.Connection,
) -> None:
    set_limit(api, world)
    conv = conversation(admin, world, "ani", timedelta(hours=23))
    assert reply(api, world, conv, text()).status_code == 202
    later = OutboxWorker(
        database,
        adapter,
        suppression_key=SUPPRESSION_KEY,
        jitter=lambda _: 0.0,
        clock=lambda: datetime.now(UTC) + timedelta(hours=2),
    )
    drain(later)
    # Skipped before any attempt, and nothing stays reserved for it.
    assert outbound(admin, world, "ani") == [("SKIPPED", "WINDOW_CLOSED", 0)]
    assert reserved(admin, world) == 0


def test_uat_022_a_withdrawn_consent_stops_a_queued_template(
    api: Api, world: World, worker: OutboxWorker, admin: psycopg.Connection
) -> None:
    set_limit(api, world)
    conv = conversation(admin, world, "siti", timedelta(days=2))
    assert reply(api, world, conv, template(world)).status_code == 202
    admin.execute(
        "INSERT INTO app.contact_consents (tenant_id, contact_id, channel, scope, action, source,"
        " occurred_at) VALUES (%s, %s, 'WHATSAPP', 'ALL', 'REVOKED', 'uji sintetis',"
        " clock_timestamp())",
        (world.workspace, world.contacts["siti"]),
    )
    drain(worker)
    assert outbound(admin, world, "siti") == [("SKIPPED", "CONTACT_SUPPRESSED", 0)]


def test_uat_022_outbound_messages_never_open_the_window(
    api: Api, world: World, worker: OutboxWorker, admin: psycopg.Connection
) -> None:
    set_limit(api, world)
    conv = conversation(admin, world, "siti", timedelta(days=2))
    before = call(api, world, "get_conversation", path={"id": conv}).json()
    assert reply(api, world, conv, template(world)).status_code == 202
    drain(worker)
    admin.execute(
        "UPDATE app.messages SET status = 'DELIVERED' WHERE contact_id = %s"
        " AND direction = 'OUTBOUND'",
        (world.contacts["siti"],),
    )
    after = call(api, world, "get_conversation", path={"id": conv}).json()
    assert after["window_open"] is False
    assert after["last_inbound_at"] == before["last_inbound_at"]
    assert refused(reply(api, world, conv, text())) == "WINDOW_CLOSED"


def test_replies_need_a_limit_and_stop_when_it_is_spent(
    api: Api, world: World, worker: OutboxWorker, admin: psycopg.Connection
) -> None:
    conv = conversation(admin, world, "ani", timedelta(minutes=10))
    assert refused(reply(api, world, conv, text())) == "BUDGET_LIMIT_MISSING"
    # Room for one service message: a second recorded before dispatch is checked again.
    set_limit(api, world, limit_minor=SERVICE_RATE + SERVICE_RATE // 2)
    assert reply(api, world, conv, text("satu")).status_code == 202
    assert reply(api, world, conv, text("dua")).status_code == 202
    drain(worker)
    # Whichever the worker takes first is sent; the other no longer fits.
    assert sorted(outbound(admin, world, "ani")) == [
        ("ACCEPTED", None, 1),
        ("SKIPPED", "BUDGET_EXCEEDED", 0),
    ]
    assert reserved(admin, world) == SERVICE_RATE
    assert refused(reply(api, world, conv, text("tiga"))) == "BUDGET_EXCEEDED"


def test_a_repeated_reply_is_recorded_once(
    api: Api, world: World, admin: psycopg.Connection
) -> None:
    set_limit(api, world)
    conv = conversation(admin, world, "ani", timedelta(minutes=10))
    key = f"r-{uuid4()}"
    first = call(api, world, "reply_message", path={"id": conv}, json=text(), key=key)
    again = call(api, world, "reply_message", path={"id": conv}, json=text(), key=key)
    assert first.status_code == again.status_code == 202
    assert first.json()["id"] == again.json()["id"]
    assert len(outbound(admin, world, "ani")) == 1
    other = call(api, world, "reply_message", path={"id": conv}, json=text("lain"), key=key)
    assert other.status_code == 409


def test_the_list_shows_names_unread_counts_and_filters(
    api: Api, world: World, admin: psycopg.Connection
) -> None:
    siti = conversation(admin, world, "siti", timedelta(minutes=30), "Jam berapa?")
    conversation(admin, world, "siti", timedelta(minutes=20), "Halo?")
    budi = conversation(admin, world, "budi", timedelta(hours=30))
    page = call(api, world, "list_conversations").json()
    assert [item["id"] for item in page["items"]] == [siti, budi]  # latest inbound first
    first = page["items"][0]
    assert (first["contact_name"], first["unread_count"], first["window_open"]) == (
        "Siti Sintetis",
        2,
        True,
    )
    assert page["items"][1]["window_open"] is False
    assert "+6281" not in json.dumps(page)  # never the number (D34)

    response = call(api, world, "update_conversation", path={"id": siti}, json={"read": True})
    assert response.json()["unread_count"] == 0
    # Read state is shared: the admin sees it read too (D39).
    assert (
        call(api, world, "get_conversation", "admin", path={"id": siti}).json()["unread_count"] == 0
    )
    unread = call(api, world, "list_conversations", params={"unread": True}).json()["items"]
    assert [item["id"] for item in unread] == [budi]

    operator = api.user("operator")[0]
    changed = call(
        api,
        world,
        "update_conversation",
        path={"id": budi},
        json={"assigned_user_id": operator, "tags": ["janji", "janji", "baru"]},
    ).json()
    assert (changed["assigned_user_id"], changed["tags"]) == (operator, ["janji", "baru"])
    mine = call(api, world, "list_conversations", params={"assigned": "me"}).json()["items"]
    assert [item["id"] for item in mine] == [budi]
    nobody = call(api, world, "list_conversations", params={"assigned": "none"}).json()["items"]
    assert [item["id"] for item in nobody] == [siti]
    found = call(api, world, "list_conversations", params={"q": "budi"}).json()["items"]
    assert [item["id"] for item in found] == [budi]
    # A viewer cannot work in the inbox, so cannot be given a conversation.
    viewer = api.user("viewer")[0]
    response = call(
        api, world, "update_conversation", path={"id": budi}, json={"assigned_user_id": viewer}
    )
    assert refused(response) == "UNKNOWN_MEMBER"
    call(api, world, "update_conversation", path={"id": siti}, json={"status": "RESOLVED"})
    resolved = call(api, world, "list_conversations", params={"status": "RESOLVED"}).json()
    assert [item["id"] for item in resolved["items"]] == [siti]


def test_history_and_notes(api: Api, world: World, admin: psycopg.Connection) -> None:
    set_limit(api, world)
    conv = conversation(admin, world, "ani", timedelta(minutes=10), "Apakah buka hari ini?")
    reply(api, world, conv, text("Buka sampai jam lima."))
    history = call(api, world, "list_messages", path={"id": conv}).json()["items"]
    assert [(m["direction"], m["status"], m["body"]) for m in history] == [
        ("OUTBOUND", "PENDING", "Buka sampai jam lima."),
        ("INBOUND", "RECEIVED", "Apakah buka hari ini?"),
    ]
    key = f"n-{uuid4()}"
    note = {"body": "Pelanggan lama, minta jadwal pagi."}
    created = call(api, world, "create_note", path={"id": conv}, json=note, key=key)
    again = call(api, world, "create_note", path={"id": conv}, json=note, key=key)
    assert created.status_code == again.status_code == 201
    assert created.json()["id"] == again.json()["id"]
    notes = call(api, world, "list_notes", "admin", path={"id": conv}).json()["items"]
    assert [(n["body"], n["author_user_id"]) for n in notes] == [
        (note["body"], api.user("operator")[0])
    ]


def test_viewers_and_strangers_are_kept_out(
    api: Api, world: World, admin: psycopg.Connection
) -> None:
    set_limit(api, world)
    conv = conversation(admin, world, "ani", timedelta(minutes=10))
    calls: list[tuple[str, dict[str, Any]]] = [
        ("list_conversations", {}),
        ("get_conversation", {"path": {"id": conv}}),
        ("update_conversation", {"path": {"id": conv}, "json": {"read": True}}),
        ("list_messages", {"path": {"id": conv}}),
        ("reply_message", {"path": {"id": conv}, "json": text(), "key": f"v-{uuid4()}"}),
        ("list_notes", {"path": {"id": conv}}),
        ("create_note", {"path": {"id": conv}, "json": {"body": "x"}, "key": f"v-{uuid4()}"}),
    ]
    for operation, kwargs in calls:
        assert call(api, world, operation, "viewer", **kwargs).status_code == 403, operation
        assert call(api, world, operation, "stranger", **kwargs).status_code == 404, operation
    # From another workspace the conversation does not exist.
    other = api.call("create_workspace", "stranger", json=WORKSPACE).json()["id"]
    for operation, kwargs in calls[1:]:
        response = api.call(operation, "stranger", workspace=other, **kwargs)
        assert response.status_code == 404, operation
    assert outbound(admin, world, "ani") == []


def test_an_inbound_webhook_opens_an_unread_conversation_that_can_be_answered(
    api: Api,
    world: World,
    worker: OutboxWorker,
    admin: psycopg.Connection,
    urls: Urls,
    signing_key: SigningKey,
) -> None:
    set_limit(api, world)
    row = admin.execute(
        "SELECT phone_number_id FROM app.whatsapp_accounts WHERE id = %s", (world.account,)
    ).fetchone()
    assert row is not None
    document = inbound(str(row[0]), "Saya mau ganti jadwal.", "ID.siti", "+628120000001")
    message = document["entry"][0]["changes"][0]["value"]["messages"][0]
    message["timestamp"] = str(int(datetime.now(UTC).timestamp()) - 60)
    with serve(urls, signing_key, meta_app_secret=SECRET, meta_webhook_verify_token=VERIFY) as hook:
        assert post(hook.client, document) == 200
    drain(worker)
    items = call(api, world, "list_conversations", params={"unread": True}).json()["items"]
    assert [(item["contact_name"], item["unread_count"]) for item in items] == [
        ("Siti Sintetis", 1)
    ]
    conv = items[0]["id"]
    assert reply(api, world, conv, text("Bisa, jam berapa?")).status_code == 202
    drain(worker)
    history = call(api, world, "list_messages", path={"id": conv}).json()["items"]
    assert [(m["direction"], m["status"]) for m in history] == [
        ("OUTBOUND", "ACCEPTED"),
        ("INBOUND", "RECEIVED"),
    ]


def test_the_policies_allow_only_the_shape_of_a_reply(
    api: Api, world: World, database: Database, admin: psycopg.Connection
) -> None:
    """Defence in depth (migration 0010): even an operator's own transaction cannot write
    a sent-looking message, a campaign message or a second job for a reply."""
    conv = conversation(admin, world, "ani", timedelta(minutes=10))
    user_id, email = api.user("operator")
    operator = Principal(UUID(user_id), email)
    values = {
        "t": world.workspace,
        "a": world.account,
        "c": world.contacts["ani"],
        "v": conv,
    }
    insert = (
        "INSERT INTO app.messages (tenant_id, account_id, contact_id, conversation_id,"
        " direction, status) VALUES (:t, :a, :c, :v, 'OUTBOUND', :status) RETURNING id"
    )
    for status in ("ACCEPTED", "DELIVERED"):
        with pytest.raises(DBAPIError), database.transaction(operator, UUID(world.workspace)) as c:
            c.execute(sql(insert), values | {"status": status})
    with database.transaction(operator, UUID(world.workspace)) as connection:
        message = connection.execute(sql(insert), values | {"status": "PENDING"}).scalar_one()
    job = (
        "INSERT INTO app.outbox_jobs (tenant_id, kind, message_id, dedup_key)"
        " VALUES (:t, 'SEND_MESSAGE', :m, :d)"
    )
    with pytest.raises(DBAPIError), database.transaction(operator, UUID(world.workspace)) as c:
        c.execute(sql(job), {"t": world.workspace, "m": message, "d": "another-key"})
    viewer_id, viewer_email = api.user("viewer")
    viewer = Principal(UUID(viewer_id), viewer_email)
    with pytest.raises(DBAPIError), database.transaction(viewer, UUID(world.workspace)) as c:
        c.execute(sql(insert), values | {"status": "PENDING"})
