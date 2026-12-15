"""Webhook endpoint and processing against PostgreSQL (UAT-011, UAT-012, UAT-034, D13, D14).

Signed synthetic deliveries go through the real app; the worker processes them with the
MOCK adapter. Nothing reaches Meta.
"""

import hashlib
import hmac
import json
from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.suppression import identifier_hash
from app.db.session import Database
from app.services.webhooks import MAX_BODY_BYTES, WebhookReceiver
from app.workers.outbox import OutboxWorker
from tests.conftest import SigningKey
from tests.integration.conftest import SUPPRESSION_KEY, Urls, World, serve
from tests.integration.test_outbox_worker import (
    CountingAdapter,
    account,
    drain,
    message,
    state,
)
from tests.unit.contract import operations

SECRET = "webhook-secret-for-tests"
VERIFY = "verify-token-for-tests"
PATH = "/webhooks/whatsapp"


@pytest.fixture
def client(urls: Urls, signing_key: SigningKey) -> Iterator[TestClient]:
    with serve(urls, signing_key, meta_app_secret=SECRET, meta_webhook_verify_token=VERIFY) as api:
        yield api.client


@pytest.fixture
def worker(database: Database) -> OutboxWorker:
    return OutboxWorker(
        database, CountingAdapter(), suppression_key=SUPPRESSION_KEY, jitter=lambda _: 0.0
    )


def documented(operation_id: str, status: int) -> None:
    assert str(status) in operations()[operation_id][2]["responses"], status


def post(client: TestClient, document: Any, secret: str = SECRET) -> int:
    body = json.dumps(document).encode()
    signature = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    response = client.post(
        PATH,
        content=body,
        headers={"X-Hub-Signature-256": signature, "Content-Type": "application/json"},
    )
    status: int = response.status_code
    documented("receive_webhook", status)
    return status


def delivery(phone_number_id: str, **value: Any) -> dict[str, Any]:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "waba-1",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {"phone_number_id": phone_number_id},
                            **value,
                        },
                    }
                ],
            }
        ],
    }


def inbound(phone_number_id: str, body: str, user_id: str, phone: str | None = None) -> Any:
    contact: dict[str, Any] = {"user_id": user_id, "profile": {"name": "Sinta Sintetis"}}
    text_message: dict[str, Any] = {
        "id": f"wamid.IN.{uuid4().hex}",
        "timestamp": "1765800000",
        "type": "text",
        "text": {"body": body},
        "from_user_id": user_id,
    }
    if phone:
        contact["wa_id"] = text_message["from"] = phone.removeprefix("+")
    return delivery(phone_number_id, contacts=[contact], messages=[text_message])


def phone_of(admin: psycopg.Connection, account_id: UUID) -> str:
    row = admin.execute(
        "SELECT phone_number_id FROM app.whatsapp_accounts WHERE id = %s", (account_id,)
    ).fetchone()
    assert row is not None
    return str(row[0])


def counts(admin: psycopg.Connection) -> tuple[Any, ...]:
    row = admin.execute(
        "SELECT (SELECT count(*) FROM app.webhook_events),"
        " (SELECT count(*) FROM app.webhook_quarantine),"
        " (SELECT count(*) FROM app.outbox_jobs WHERE kind = 'PROCESS_WEBHOOK')"
    ).fetchone()
    assert row is not None
    return tuple(row)


def test_verification_handshake(client: TestClient, urls: Urls, signing_key: SigningKey) -> None:
    query = {"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "1158201444"}
    ok = client.get(PATH, params=query)
    assert (ok.status_code, ok.text, ok.headers["content-type"].split(";")[0]) == (
        200,
        "1158201444",
        "text/plain",
    )
    for wrong in ({"hub.verify_token": "nope"}, {"hub.mode": "unsubscribe"}):
        response = client.get(PATH, params={**query, **wrong})
        documented("verify_webhook", response.status_code)
        assert response.status_code == 403
    assert client.get(PATH, params={"hub.mode": "subscribe"}).status_code == 403
    # Without a configured token, nothing verifies (fail closed).
    with serve(urls, signing_key) as unconfigured:
        assert unconfigured.client.get(PATH, params=query).status_code == 403


def test_bad_signatures_store_nothing(
    client: TestClient, database: Database, world: World, admin: psycopg.Connection
) -> None:
    """UAT-012."""
    phone = phone_of(admin, account(database, world.ani, world.ani_tenant))
    document = inbound(phone, "Halo", "ID.uat012")
    before = counts(admin)
    assert post(client, document, secret="wrong-secret") == 401
    body = json.dumps(document).encode()
    for headers in ({}, {"X-Hub-Signature-256": "sha256=" + "0" * 64}):
        response = client.post(PATH, content=body, headers=headers)
        assert response.status_code == 401
    assert counts(admin) == before


def test_unconfigured_secret_refuses_every_delivery(
    urls: Urls, signing_key: SigningKey, admin: psycopg.Connection
) -> None:
    before = counts(admin)
    with serve(urls, signing_key) as api:
        assert post(api.client, delivery("pn-any"), secret="") == 401
    assert counts(admin) == before


def test_size_limit_and_invalid_documents(client: TestClient, admin: psycopg.Connection) -> None:
    before = counts(admin)
    large = {"object": "whatsapp_business_account", "entry": [], "pad": "x" * MAX_BODY_BYTES}
    assert post(client, large) == 413
    assert post(client, {"object": "page", "entry": []}) == 400
    assert counts(admin) == before


def test_duplicate_delivery_is_stored_and_processed_once(
    client: TestClient,
    database: Database,
    world: World,
    worker: OutboxWorker,
    admin: psycopg.Connection,
) -> None:
    """UAT-011."""
    account_id = account(database, world.ani, world.ani_tenant)
    document = inbound(phone_of(admin, account_id), "Halo", "ID.uat011", "+6281299990011")
    assert post(client, document) == 200
    assert post(client, document) == 200
    events = admin.execute(
        "SELECT count(*) FROM app.webhook_events WHERE account_id = %s", (account_id,)
    ).fetchone()
    assert events == (1,)
    drain(worker)
    assert post(client, document) == 200
    drain(worker)
    rows = admin.execute(
        "SELECT m.direction, m.status, c.phone_e164, c.full_name FROM app.messages m"
        " JOIN app.contacts c ON c.id = m.contact_id WHERE m.account_id = %s",
        (account_id,),
    ).fetchall()
    assert rows == [("INBOUND", "RECEIVED", "+6281299990011", "Sinta Sintetis")]
    conversation = admin.execute(
        "SELECT status, last_inbound_at IS NOT NULL FROM app.conversations WHERE account_id = %s",
        (account_id,),
    ).fetchall()
    assert conversation == [("OPEN", True)]


def test_unknown_account_is_quarantined_without_tenant_data(
    client: TestClient, admin: psycopg.Connection
) -> None:
    before = counts(admin)
    assert post(client, inbound(f"pn-unknown-{uuid4().hex[:8]}", "Halo", "ID.q")) == 200
    after = counts(admin)
    assert (after[0], after[1], after[2]) == (before[0], before[1] + 1, before[2])


def test_database_failure_asks_for_redelivery(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(self: WebhookReceiver, events: Any) -> None:
        raise OperationalError("SELECT 1", {}, Exception("database is down"))

    monkeypatch.setattr(WebhookReceiver, "store", fail)
    assert post(client, delivery("pn-any")) == 503


def test_person_without_phone_then_opt_out(
    client: TestClient,
    database: Database,
    world: World,
    worker: OutboxWorker,
    admin: psycopg.Connection,
) -> None:
    """UAT-034: stored once, identified by BSUID, opt-out recorded and enforced."""
    account_id = account(database, world.ani, world.ani_tenant)
    phone = phone_of(admin, account_id)
    user_id = f"ID.{uuid4().hex}"
    first = inbound(phone, "Halo, mau tanya", user_id)
    assert post(client, first) == 200
    assert post(client, first) == 200
    drain(worker)
    contact = admin.execute(
        "SELECT c.id, c.phone_e164 FROM app.contact_identities i JOIN app.contacts c"
        " ON c.id = i.contact_id WHERE i.account_id = %s AND i.kind = 'PROVIDER_USER_ID'"
        " AND i.value = %s",
        (account_id, user_id),
    ).fetchall()
    assert len(contact) == 1 and contact[0][1] is None
    contact_id = contact[0][0]

    assert post(client, inbound(phone, "  stop ", user_id)) == 200
    drain(worker)
    ledger = admin.execute(
        "SELECT action, scope, source FROM app.contact_consents WHERE contact_id = %s",
        (contact_id,),
    ).fetchall()
    assert ledger == [("REVOKED", "ALL", "INBOUND_OPT_OUT")]
    suppressed = admin.execute(
        "SELECT reason FROM app.suppressions WHERE tenant_id = %s AND identifier_hash = %s",
        (world.ani_tenant, identifier_hash(SUPPRESSION_KEY, "PROVIDER_USER_ID", user_id)),
    ).fetchall()
    assert suppressed == [("OPT_OUT",)]
    inbound_count = admin.execute(
        "SELECT count(*) FROM app.messages WHERE contact_id = %s AND direction = 'INBOUND'",
        (contact_id,),
    ).fetchone()
    assert inbound_count == (2,)

    # A later grant does not lift the suppression: dispatch still refuses.
    admin.execute(
        "INSERT INTO app.contact_consents (tenant_id, contact_id, channel, scope, action,"
        " source, occurred_at) VALUES (%s, %s, 'WHATSAPP', 'ALL', 'GRANTED', 'test', now())",
        (world.ani_tenant, contact_id),
    )
    held = message(database, world.ani_tenant, account_id, consent=None)
    admin.execute("UPDATE app.messages SET contact_id = %s WHERE id = %s", (contact_id, held))
    drain(worker)
    assert state(admin, held)[:3] == ("SKIPPED", False, "SUPPRESSED")


def test_number_change_links_the_new_bsuid(
    client: TestClient,
    database: Database,
    world: World,
    worker: OutboxWorker,
    admin: psycopg.Connection,
) -> None:
    """D14: the system event moves the person to a new BSUID without a new contact."""
    account_id = account(database, world.ani, world.ani_tenant)
    phone = phone_of(admin, account_id)
    old, new = f"ID.old.{uuid4().hex}", f"ID.new.{uuid4().hex}"
    assert post(client, inbound(phone, "Halo", old, "+6281277770001")) == 200
    drain(worker)
    change = delivery(
        phone,
        messages=[
            {
                "id": f"wamid.SYS.{uuid4().hex}",
                "timestamp": "1765800100",
                "type": "system",
                "system": {
                    "type": "user_changed_number",
                    "previous_user_id": old,
                    "user_id": new,
                    "wa_id": "6281277770002",
                },
            }
        ],
    )
    assert post(client, change) == 200
    drain(worker)
    assert post(client, inbound(phone, "Nomor baru saya", new)) == 200
    drain(worker)
    contacts = admin.execute(
        "SELECT DISTINCT c.id, c.phone_e164 FROM app.contact_identities i"
        " JOIN app.contacts c ON c.id = i.contact_id WHERE i.account_id = %s",
        (account_id,),
    ).fetchall()
    assert len(contacts) == 1
    assert contacts[0][1] == "+6281277770002"
    kinds = admin.execute(
        "SELECT kind, value FROM app.contact_identities WHERE account_id = %s ORDER BY value",
        (account_id,),
    ).fetchall()
    assert {value for _, value in kinds} >= {old, new, "+6281277770001", "+6281277770002"}
    received = admin.execute(
        "SELECT count(*) FROM app.messages WHERE account_id = %s AND direction = 'INBOUND'",
        (account_id,),
    ).fetchone()
    assert received == (2,)  # the system event is not a conversation message


def statuses(phone: str, *items: dict[str, Any]) -> Any:
    return delivery(phone, statuses=list(items))


def test_status_events_move_forward_only(
    client: TestClient,
    database: Database,
    world: World,
    worker: OutboxWorker,
    admin: psycopg.Connection,
) -> None:
    account_id = account(database, world.ani, world.ani_tenant)
    phone = phone_of(admin, account_id)
    sent = message(database, world.ani_tenant, account_id)
    drain(worker)
    provider = admin.execute(
        "SELECT provider_message_id FROM app.messages WHERE id = %s", (sent,)
    ).fetchone()
    assert provider is not None
    for status, at in (("delivered", "1765800200"), ("sent", "1765800100")):
        item = {"id": provider[0], "status": status, "timestamp": at}
        assert post(client, statuses(phone, item)) == 200
    drain(worker)
    assert state(admin, sent)[0] == "DELIVERED"
    events = admin.execute(
        "SELECT type FROM app.message_events WHERE message_id = %s ORDER BY occurred_at", (sent,)
    ).fetchall()
    assert events == [("SENT",), ("DELIVERED",)]
    late_failure = {"id": provider[0], "status": "failed", "timestamp": "1765800300"}
    assert post(client, statuses(phone, late_failure)) == 200
    drain(worker)
    assert state(admin, sent)[0] == "DELIVERED"


def test_status_resolves_unknown_through_our_message_id(
    client: TestClient,
    database: Database,
    world: World,
    worker: OutboxWorker,
    admin: psycopg.Connection,
) -> None:
    account_id = account(database, world.ani, world.ani_tenant)
    phone = phone_of(admin, account_id)
    target = message(database, world.ani_tenant, account_id)
    admin.execute("UPDATE app.messages SET status = 'UNKNOWN' WHERE id = %s", (target,))
    admin.execute("UPDATE app.outbox_jobs SET state = 'DONE' WHERE message_id = %s", (target,))
    item = {
        "id": f"wamid.LATE.{uuid4().hex}",
        "status": "sent",
        "timestamp": "1765800100",
        "biz_opaque_callback_data": str(target),
    }
    assert post(client, statuses(phone, item)) == 200
    drain(worker)
    row = admin.execute(
        "SELECT status, provider_message_id FROM app.messages WHERE id = %s", (target,)
    ).fetchone()
    assert row == ("SENT", item["id"])


def test_status_for_an_unrecorded_message_is_retried(
    client: TestClient,
    database: Database,
    world: World,
    worker: OutboxWorker,
    admin: psycopg.Connection,
) -> None:
    account_id = account(database, world.ani, world.ani_tenant)
    phone = phone_of(admin, account_id)
    item = {"id": f"wamid.NONE.{uuid4().hex}", "status": "sent", "timestamp": "1765800100"}
    assert post(client, statuses(phone, item)) == 200
    drain(worker)
    row = admin.execute(
        "SELECT j.state, j.last_error, e.processing_state FROM app.outbox_jobs j"
        " JOIN app.webhook_events e ON e.id = j.webhook_event_id WHERE e.account_id = %s",
        (account_id,),
    ).fetchone()
    assert row == ("PENDING", "status for a message not recorded yet", "RECEIVED")
