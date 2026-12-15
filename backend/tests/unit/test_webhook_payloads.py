"""Webhook signature, splitting and normalization (TDD 8, D13, D14). Synthetic payloads."""

import hashlib
import hmac
import json
from datetime import UTC, datetime
from typing import Any

import pytest

from app.integrations.whatsapp.webhooks import (
    InvalidPayload,
    inbound_message,
    signature_is_valid,
    split_events,
    status_update,
)

SECRET = b"webhook-secret"
NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


def sign(body: bytes, secret: bytes = SECRET) -> str:
    return "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()


def delivery(value: dict[str, Any], field: str = "messages") -> dict[str, Any]:
    return {
        "object": "whatsapp_business_account",
        "entry": [{"id": "waba-1", "changes": [{"field": field, "value": value}]}],
    }


def messages_value(*messages: dict[str, Any], contacts: list[Any] | None = None) -> dict[str, Any]:
    return {
        "messaging_product": "whatsapp",
        "metadata": {"display_phone_number": "620000", "phone_number_id": "pn-1"},
        "contacts": contacts or [],
        "messages": list(messages),
    }


def text_message(body: str, **sender: str) -> dict[str, Any]:
    return {
        "id": "wamid.A",
        "timestamp": "1765800000",
        "type": "text",
        "text": {"body": body},
        **sender,
    }


def test_signature_over_the_raw_body() -> None:
    body = b'{"object": "whatsapp_business_account"}'
    assert signature_is_valid(SECRET, body, sign(body))
    assert signature_is_valid(SECRET, body, sign(body).upper().replace("SHA256", "sha256"))
    assert not signature_is_valid(SECRET, body + b" ", sign(body))
    assert not signature_is_valid(SECRET, body, sign(body, b"other"))
    assert not signature_is_valid(SECRET, body, sign(body).removeprefix("sha256="))
    assert not signature_is_valid(SECRET, body, None)
    assert not signature_is_valid(SECRET, body, "sha1=" + "0" * 40)


def test_one_event_per_message_and_status_with_stable_keys() -> None:
    value = messages_value(text_message("Halo", **{"from": "6281200000001"}))
    value["statuses"] = [{"id": "wamid.B", "status": "delivered", "timestamp": "1765800001"}]
    first = split_events(delivery(value))
    again = split_events(json.loads(json.dumps(delivery(value))))
    assert [event.payload["type"] for event in first] == ["message", "status"]
    assert {event.phone_number_id for event in first} == {"pn-1"}
    assert [event.event_key for event in first] == [event.event_key for event in again]
    assert len({event.event_key for event in first}) == 2
    read = {**value["statuses"][0], "status": "read"}
    later = split_events(delivery({**value, "messages": [], "statuses": [read]}))
    assert later[0].event_key != first[1].event_key


def test_other_fields_are_not_stored_yet() -> None:
    assert split_events(delivery({"event": "ACCOUNT_RESTRICTION"}, field="account_update")) == []


@pytest.mark.parametrize(
    "document",
    [
        [],
        {"object": "page", "entry": []},
        {"object": "whatsapp_business_account"},
        delivery({"messages": [{"id": "x"}]}),  # no metadata
        delivery(messages_value({"type": "text"})),  # message without id
    ],
)
def test_invalid_documents(document: object) -> None:
    with pytest.raises(InvalidPayload):
        split_events(document)


def test_sender_without_phone_number_is_identified_by_bsuid() -> None:
    payload = {
        "type": "message",
        "contacts": [{"user_id": "ID.bsuid-1", "profile": {"name": "Sinta", "username": "@s"}}],
        "message": text_message("Halo", from_user_id="ID.bsuid-1"),
    }
    message = inbound_message(payload, NOW)
    assert (message.sender.phone_e164, message.sender.user_id) == (None, "ID.bsuid-1")
    assert message.sender.name == "Sinta"
    assert message.occurred_at == datetime.fromtimestamp(1765800000, UTC)
    assert not message.is_opt_out


def test_phone_and_bsuid_together() -> None:
    payload = {
        "type": "message",
        "contacts": [{"wa_id": "6281200000001", "user_id": "ID.bsuid-2"}],
        "message": text_message("Halo", **{"from": "6281200000001"}),
    }
    sender = inbound_message(payload, NOW).sender
    assert (sender.phone_e164, sender.user_id) == ("+6281200000001", "ID.bsuid-2")


@pytest.mark.parametrize(
    ("body", "opt_out"),
    [
        ("STOP", True),
        ("  stop \n", True),
        ("Berhenti", True),
        ("BERHENTI ", True),
        ("stop please", False),
        ("STOP!", False),
        ("berhenti dulu", False),
    ],
)
def test_opt_out_words_are_whole_messages(body: str, opt_out: bool) -> None:
    payload = {"type": "message", "contacts": [], "message": text_message(body, from_user_id="u")}
    assert inbound_message(payload, NOW).is_opt_out is opt_out


def test_number_change_system_event() -> None:
    payload = {
        "type": "message",
        "contacts": [],
        "message": {
            "id": "wamid.S",
            "timestamp": "1765800000",
            "type": "system",
            "system": {
                "type": "user_changed_number",
                "previous_user_id": "ID.old",
                "user_id": "ID.new",
                "wa_id": "6281200000009",
            },
        },
    }
    message = inbound_message(payload, NOW)
    assert (message.system_type, message.previous_user_id) == ("user_changed_number", "ID.old")
    assert (message.sender.user_id, message.sender.phone_e164) == ("ID.new", "+6281200000009")
    assert message.text is None


def test_future_or_missing_timestamps_become_now() -> None:
    for moment in (str(int(NOW.timestamp()) + 3600), "kemarin"):
        sent = {**text_message("x", from_user_id="u"), "timestamp": moment}
        payload = {"type": "message", "contacts": [], "message": sent}
        assert inbound_message(payload, NOW).occurred_at == NOW


def test_status_normalization() -> None:
    update = status_update(
        {
            "type": "status",
            "status": {
                "id": "wamid.B",
                "status": "failed",
                "timestamp": "1765800001",
                "biz_opaque_callback_data": "0b8a1f8e-0000-4000-8000-000000000001",
                "errors": [{"code": 131026, "title": "Undeliverable"}],
            },
        },
        NOW,
    )
    assert (update.status, update.error_code) == ("FAILED", "131026")
    assert update.our_message_id == "0b8a1f8e-0000-4000-8000-000000000001"
    unknown = status_update({"status": {"id": "wamid.C", "status": "warning"}}, NOW)
    assert unknown.status is None
