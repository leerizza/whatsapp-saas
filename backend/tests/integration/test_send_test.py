"""`make send-test` (D12) against PostgreSQL. Meta is replaced by an httpx MockTransport:
no request leaves the machine, and no real message is sent."""

from typing import Any
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest
from sqlalchemy import text

from app.core.config import Settings
from app.core.suppression import identifier_hash
from app.db.session import Database
from app.integrations.whatsapp.base import MessagingAdapter
from app.integrations.whatsapp.meta_test import MetaTestAdapter, MetaTestConfig
from app.integrations.whatsapp.mock import MockAdapter
from app.workers.outbox import OutboxWorker
from app.workers.send_test import Refused, Request, phrase, record, wait
from tests.integration.conftest import SUPPRESSION_KEY, Urls, World
from tests.integration.test_outbox_worker import drain
from tests.unit.test_settings import BASE, META_TEST

TO = "+6281200000001"  # in META_TEST's allowlist; synthetic


@pytest.fixture
def phone_number_id() -> str:
    return f"pn-test-{uuid4().hex[:8]}"


@pytest.fixture
def settings(urls: Urls, phone_number_id: str) -> Settings:
    return Settings.model_validate(
        {
            **META_TEST,
            "database_url": urls.api,
            "meta_test_phone_number_id": phone_number_id,
            "suppression_hash_key": SUPPRESSION_KEY.decode(),
        }
    )


def connected_account(
    database: Database, world: World, phone_number_id: str, status: str = "CONNECTED"
) -> UUID:
    with database.transaction(world.ani, world.ani_tenant) as connection:
        account_id = connection.execute(
            text(
                "INSERT INTO app.whatsapp_accounts (tenant_id, label, waba_id, phone_number_id,"
                " mode) VALUES (:t, 'Uji', 'waba-test', :p, 'META_TEST') RETURNING id"
            ),
            {"t": world.ani_tenant, "p": phone_number_id},
        ).scalar_one()
        connection.execute(
            text("UPDATE app.whatsapp_accounts SET status = :s WHERE id = :id"),
            {"s": status, "id": account_id},
        )
    return UUID(str(account_id))


AVAILABLE = {"can_send_message": "AVAILABLE"}


def meta_says(settings: Settings, health: Any) -> MetaTestAdapter:
    """The META_TEST adapter in front of a fake Meta that only answers health checks."""

    def answer(call: httpx.Request) -> httpx.Response:
        assert call.method == "GET"
        return httpx.Response(200, json={"health_status": health})

    return MetaTestAdapter(
        MetaTestConfig.from_settings(settings), httpx.Client(transport=httpx.MockTransport(answer))
    )


def approve(request: Request) -> Any:
    prompts: list[str] = []

    def confirm(prompt: str) -> str:
        prompts.append(prompt)
        return phrase(request)

    return confirm, prompts


def messages(admin: psycopg.Connection, tenant: UUID) -> int:
    row = admin.execute(
        "SELECT count(*) FROM app.messages WHERE tenant_id = %s", (tenant,)
    ).fetchone()
    assert row is not None
    return int(row[0])


def refuse(
    database: Database,
    settings: Settings,
    request: Request,
    admin: psycopg.Connection,
    health: Any = AVAILABLE,
) -> str:
    before = messages(admin, request.workspace_id)
    confirm, prompts = approve(request)
    adapter: MessagingAdapter = (
        meta_says(settings, health) if settings.messaging_mode == "META_TEST" else MockAdapter()
    )
    with pytest.raises(Refused) as refused:
        record(database, settings, request, adapter, confirm)
    assert prompts == []  # refused before approval is asked
    assert messages(admin, request.workspace_id) == before
    return str(refused.value)


def test_refused_outside_meta_test(
    database: Database, world: World, urls: Urls, admin: psycopg.Connection
) -> None:
    mock = Settings.model_validate({**BASE, "database_url": urls.api})
    reason = refuse(database, mock, Request(world.ani_tenant, TO), admin)
    assert "MOCK never sends" in reason


def test_refused_for_unlisted_recipients_and_unready_accounts(
    database: Database,
    world: World,
    settings: Settings,
    phone_number_id: str,
    admin: psycopg.Connection,
) -> None:
    unlisted = refuse(database, settings, Request(world.ani_tenant, "+6281299999999"), admin)
    assert "ALLOWLIST" in unlisted
    assert "not connected" in refuse(database, settings, Request(world.ani_tenant, TO), admin)
    connected_account(database, world, phone_number_id, status="PENDING")
    assert "PENDING" in refuse(database, settings, Request(world.ani_tenant, TO), admin)
    # Another workspace cannot use this workspace's account.
    assert "not connected" in refuse(database, settings, Request(world.budi_tenant, TO), admin)


def test_refused_without_typed_approval(
    database: Database,
    world: World,
    settings: Settings,
    phone_number_id: str,
    admin: psycopg.Connection,
) -> None:
    connected_account(database, world, phone_number_id)
    request = Request(world.ani_tenant, TO)
    prompts: list[str] = []
    for answer in ("", "ya", f"kirim {TO}", "KIRIM +6281200000002"):

        def confirm(prompt: str, given: str = answer) -> str:
            prompts.append(prompt)
            return given

        with pytest.raises(Refused, match="Not approved"):
            record(database, settings, request, meta_says(settings, AVAILABLE), confirm)
    assert messages(admin, world.ani_tenant) == 0
    assert "REAL WhatsApp message" in prompts[0] and TO in prompts[0]


def test_an_opt_out_is_never_overridden(
    database: Database,
    world: World,
    settings: Settings,
    phone_number_id: str,
    admin: psycopg.Connection,
) -> None:
    connected_account(database, world, phone_number_id)
    admin.execute(
        "INSERT INTO app.suppressions (tenant_id, identifier_hash, reason, occurred_at)"
        " VALUES (%s, %s, 'OPT_OUT', now())",
        (world.ani_tenant, identifier_hash(SUPPRESSION_KEY, "PHONE", TO)),
    )
    assert "opted out" in refuse(database, settings, Request(world.ani_tenant, TO), admin)


def test_approved_send_goes_through_the_worker_once(
    database: Database,
    world: World,
    settings: Settings,
    phone_number_id: str,
    admin: psycopg.Connection,
) -> None:
    connected_account(database, world, phone_number_id)
    request = Request(world.ani_tenant, TO)
    confirm, prompts = approve(request)
    message_id = record(database, settings, request, meta_says(settings, AVAILABLE), confirm)
    assert len(prompts) == 1

    calls: list[httpx.Request] = []
    open_attempts: list[int] = []

    def meta(call: httpx.Request) -> httpx.Response:
        calls.append(call)
        row = admin.execute(
            "SELECT count(*) FROM app.message_attempts WHERE message_id = %s AND outcome IS NULL",
            (message_id,),
        ).fetchone()
        assert row is not None
        open_attempts.append(int(row[0]))
        return httpx.Response(200, json={"messages": [{"id": "wamid.TEST.1"}]})

    adapter = MetaTestAdapter(
        MetaTestConfig.from_settings(settings), httpx.Client(transport=httpx.MockTransport(meta))
    )
    drain(OutboxWorker(database, adapter, suppression_key=SUPPRESSION_KEY, jitter=lambda _: 0.0))
    drain(OutboxWorker(database, adapter, suppression_key=SUPPRESSION_KEY, jitter=lambda _: 0.0))

    mine = [call for call in calls if str(message_id) in call.content.decode()]
    assert len(mine) == 1
    assert mine[0].url == f"https://graph.facebook.com/v99.0/{phone_number_id}/messages"
    body = httpx.Response(200, content=mine[0].content).json()
    assert (body["to"], body["template"]["name"]) == ("6281200000001", "hello_world")
    assert open_attempts[calls.index(mine[0])] == 1  # committed before the call (D8)
    assert wait(database, request, message_id, timeout=0) == ("ACCEPTED", None)
    consent = admin.execute(
        "SELECT action, source FROM app.contact_consents c JOIN app.messages m"
        " ON m.contact_id = c.contact_id WHERE m.id = %s",
        (message_id,),
    ).fetchall()
    assert consent == [("GRANTED", "OWNER_TEST_APPROVAL")]


def test_a_provider_block_is_found_by_validation_and_explained(
    database: Database,
    world: World,
    settings: Settings,
    phone_number_id: str,
    admin: psycopg.Connection,
) -> None:
    """D17: validation stores RESTRICTED with its reason, and the command shows it."""
    account_id = connected_account(database, world, phone_number_id)
    with database.worker_transaction(world.ani_tenant) as connection:
        connection.execute(
            text(
                "INSERT INTO app.outbox_jobs (tenant_id, kind, account_id, dedup_key)"
                " VALUES (:t, 'VALIDATE_ACCOUNT', :a, :d)"
            ),
            {"t": world.ani_tenant, "a": account_id, "d": f"validate:{account_id}"},
        )
    blocked = {
        "can_send_message": "BLOCKED",
        "entities": [
            {
                "entity_type": "WABA",
                "can_send_message": "BLOCKED",
                "errors": [{"error_code": 141006}],
            }
        ],
    }
    http = httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"health_status": blocked})
        )
    )
    adapter = MetaTestAdapter(MetaTestConfig.from_settings(settings), http)
    drain(OutboxWorker(database, adapter, suppression_key=SUPPRESSION_KEY, jitter=lambda _: 0.0))
    reason = refuse(database, settings, Request(world.ani_tenant, TO), admin)
    assert "RESTRICTED" in reason
    assert "WABA 141006" in reason and "payment method" in reason


def test_a_stale_connected_status_does_not_allow_a_send(
    database: Database,
    world: World,
    settings: Settings,
    phone_number_id: str,
    admin: psycopg.Connection,
) -> None:
    """Meta is asked right before approval, and its answer replaces the stored status."""
    account_id = connected_account(database, world, phone_number_id)
    blocked = {
        "can_send_message": "BLOCKED",
        "entities": [
            {
                "entity_type": "BUSINESS",
                "can_send_message": "BLOCKED",
                "errors": [{"error_code": 141010}],
            }
        ],
    }
    reason = refuse(database, settings, Request(world.ani_tenant, TO), admin, blocked)
    assert "BUSINESS 141010" in reason and "business verification" in reason
    stored = admin.execute(
        "SELECT status FROM app.whatsapp_accounts WHERE id = %s", (account_id,)
    ).fetchone()
    assert stored == ("RESTRICTED",)


def test_the_mock_worker_never_answers_for_a_real_account(
    database: Database,
    world: World,
    settings: Settings,
    phone_number_id: str,
    admin: psycopg.Connection,
) -> None:
    """In MOCK, a META_TEST account is neither validated, synced nor sent from."""
    account_id = connected_account(database, world, phone_number_id)
    request = Request(world.ani_tenant, TO)
    confirm, _ = approve(request)
    message_id = record(database, settings, request, meta_says(settings, AVAILABLE), confirm)
    admin.execute(
        "UPDATE app.whatsapp_accounts SET status = 'RESTRICTED' WHERE id = %s", (account_id,)
    )
    for kind in ("VALIDATE_ACCOUNT", "SYNC_TEMPLATES"):
        admin.execute(
            "INSERT INTO app.outbox_jobs (tenant_id, kind, account_id, dedup_key)"
            " VALUES (%s, %s, %s, %s)",
            (world.ani_tenant, kind, account_id, f"{kind}:{account_id}"),
        )
    mock = MockAdapter()
    drain(OutboxWorker(database, mock, suppression_key=SUPPRESSION_KEY, jitter=lambda _: 0.0))
    assert str(message_id) not in [sent.message_id for sent in mock.sent]
    assert wait(database, request, message_id, timeout=0) == ("SKIPPED", "ACCOUNT_MODE")
    stored = admin.execute(
        "SELECT status FROM app.whatsapp_accounts WHERE id = %s", (account_id,)
    ).fetchone()
    assert stored == ("RESTRICTED",)
    jobs = admin.execute(
        "SELECT state, last_error FROM app.outbox_jobs WHERE account_id = %s", (account_id,)
    ).fetchall()
    assert jobs == [("FAILED", "ACCOUNT_MODE")] * 2


# Kapso sandbox (D25) ------------------------------------------------------------------


@pytest.fixture
def kapso(settings: Settings) -> Settings:
    return settings.model_copy(update={"meta_test_provider": "KAPSO"})


def test_text_and_provider_must_match(
    database: Database,
    world: World,
    settings: Settings,
    kapso: Settings,
    phone_number_id: str,
    admin: psycopg.Connection,
) -> None:
    connected_account(database, world, phone_number_id)
    text_to_meta = Request(world.ani_tenant, TO, text="Pesan uji")
    assert "only for the Kapso sandbox" in refuse(database, settings, text_to_meta, admin)
    template_to_kapso = Request(world.ani_tenant, TO)
    assert "only for the Kapso sandbox" in refuse(database, kapso, template_to_kapso, admin)
    too_long = Request(world.ani_tenant, TO, text="x" * 4097)
    assert "1 to 4096" in refuse(database, kapso, too_long, admin)


def test_kapso_text_send_goes_through_the_worker_once(
    database: Database,
    world: World,
    kapso: Settings,
    phone_number_id: str,
    admin: psycopg.Connection,
) -> None:
    connected_account(database, world, phone_number_id)
    request = Request(world.ani_tenant, TO, text="Pesan uji sistem, abaikan.")
    confirm, prompts = approve(request)
    message_id = record(database, kapso, request, meta_says(kapso, AVAILABLE), confirm)
    assert "Kapso sandbox" in prompts[0] and "Pesan uji sistem, abaikan." in prompts[0]

    calls: list[httpx.Request] = []
    open_attempts: list[int] = []

    def provider(call: httpx.Request) -> httpx.Response:
        calls.append(call)
        row = admin.execute(
            "SELECT count(*) FROM app.message_attempts WHERE message_id = %s AND outcome IS NULL",
            (message_id,),
        ).fetchone()
        assert row is not None
        open_attempts.append(int(row[0]))
        return httpx.Response(200, json={"messages": [{"id": "wamid.KAPSO.1"}]})

    adapter = MetaTestAdapter(
        MetaTestConfig.from_settings(kapso), httpx.Client(transport=httpx.MockTransport(provider))
    )
    drain(OutboxWorker(database, adapter, suppression_key=SUPPRESSION_KEY, jitter=lambda _: 0.0))
    drain(OutboxWorker(database, adapter, suppression_key=SUPPRESSION_KEY, jitter=lambda _: 0.0))

    mine = [call for call in calls if str(message_id) in call.content.decode()]
    assert len(mine) == 1
    assert mine[0].url == (f"https://api.kapso.ai/meta/whatsapp/v99.0/{phone_number_id}/messages")
    assert "authorization" not in mine[0].headers
    body = httpx.Response(200, content=mine[0].content).json()
    assert (body["type"], body["text"]["body"]) == ("text", "Pesan uji sistem, abaikan.")
    assert open_attempts[calls.index(mine[0])] == 1  # committed before the call (D8)
    assert wait(database, request, message_id, timeout=0) == ("ACCEPTED", None)


def test_kapso_text_after_a_timeout_is_unknown_and_never_resent(
    database: Database,
    world: World,
    kapso: Settings,
    phone_number_id: str,
    admin: psycopg.Connection,
) -> None:
    connected_account(database, world, phone_number_id)
    request = Request(world.ani_tenant, TO, text="Pesan uji sistem, abaikan.")
    confirm, _ = approve(request)
    message_id = record(database, kapso, request, meta_says(kapso, AVAILABLE), confirm)
    calls: list[httpx.Request] = []

    def slow(call: httpx.Request) -> httpx.Response:
        calls.append(call)
        raise httpx.ReadTimeout("no answer")

    adapter = MetaTestAdapter(
        MetaTestConfig.from_settings(kapso), httpx.Client(transport=httpx.MockTransport(slow))
    )
    for _ in range(3):
        drain(
            OutboxWorker(database, adapter, suppression_key=SUPPRESSION_KEY, jitter=lambda _: 0.0)
        )
    assert len([c for c in calls if str(message_id) in c.content.decode()]) == 1
    assert wait(database, request, message_id, timeout=0)[0] == "UNKNOWN"
