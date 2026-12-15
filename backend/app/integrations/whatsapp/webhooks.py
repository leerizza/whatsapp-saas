"""WhatsApp webhook payloads: signature check, splitting and normalization (TDD 8).

Pure functions, no I/O. The endpoint verifies the signature on the raw body, then splits a
delivery into one event per message or status, each with a stable key for deduplication.
The worker later normalizes each stored event.

Field names follow Meta's webhook reference and the business-scoped user ID update (D14):
`messages[].from` and `contacts[].wa_id` carry the phone number and may be absent;
`messages[].from_user_id` and `contacts[].user_id` carry the BSUID.
"""

import hashlib
import hmac
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

OPT_OUT_WORDS = frozenset({"stop", "berhenti"})  # D13, provisional list
_DIGITS = re.compile(r"^[1-9][0-9]{6,14}$")
_SIGNATURE = re.compile(r"^sha256=([0-9a-f]{64})$")


class InvalidPayload(ValueError):
    """Signed, but not a WhatsApp webhook object we can store."""


def signature_is_valid(secret: bytes, body: bytes, header: str | None) -> bool:
    """X-Hub-Signature-256 over the exact raw body, compared in constant time."""
    match = _SIGNATURE.match((header or "").strip().lower())
    if match is None:
        return False
    expected = hmac.new(secret, body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, match.group(1))


@dataclass(frozen=True)
class RoutedEvent:
    phone_number_id: str
    event_key: str
    payload: dict[str, Any]


def _key(*parts: object) -> str:
    return hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()


def _text(value: object, limit: int = 256) -> str | None:
    return value if isinstance(value, str) and 0 < len(value) <= limit else None


def _list(value: object) -> list[Any]:
    return value if isinstance(value, list) else []


def split_events(document: object) -> list[RoutedEvent]:
    """One event per message and per status. Other change fields are not stored yet."""
    if not isinstance(document, dict) or document.get("object") != "whatsapp_business_account":
        raise InvalidPayload("not a WhatsApp Business Account webhook")
    if not isinstance(document.get("entry"), list):
        raise InvalidPayload("entry is missing")
    events: list[RoutedEvent] = []
    for entry in document["entry"]:
        if not isinstance(entry, dict):
            raise InvalidPayload("entry is not an object")
        for change in _list(entry.get("changes")):
            if not isinstance(change, dict) or change.get("field") != "messages":
                continue
            value = change.get("value")
            if not isinstance(value, dict):
                raise InvalidPayload("change value is not an object")
            metadata = value.get("metadata")
            phone_number_id = (
                _text(metadata.get("phone_number_id"), 64) if isinstance(metadata, dict) else None
            )
            if phone_number_id is None:
                raise InvalidPayload("metadata.phone_number_id is missing")
            contacts = _list(value.get("contacts"))
            for message in _list(value.get("messages")):
                message_id = _text(message.get("id")) if isinstance(message, dict) else None
                if message_id is None:
                    raise InvalidPayload("message without id")
                events.append(
                    RoutedEvent(
                        phone_number_id,
                        _key("message", message_id),
                        {"type": "message", "contacts": contacts, "message": message},
                    )
                )
            for status in _list(value.get("statuses")):
                status_id = _text(status.get("id")) if isinstance(status, dict) else None
                if status_id is None:
                    raise InvalidPayload("status without id")
                events.append(
                    RoutedEvent(
                        phone_number_id,
                        _key("status", status_id, status.get("status"), status.get("timestamp")),
                        {"type": "status", "contacts": contacts, "status": status},
                    )
                )
    return events


# Normalization, used by the worker on stored events -------------------------------------


def phone_from_wa_id(value: object) -> str | None:
    """Meta sends digits without '+'. Anything else is treated as absent."""
    return f"+{value}" if isinstance(value, str) and _DIGITS.match(value) else None


def timestamp(value: object, now: datetime) -> datetime:
    """Unix seconds as sent by Meta; missing, invalid or future values become now."""
    try:
        moment = datetime.fromtimestamp(int(str(value)), UTC)
    except TypeError, ValueError, OverflowError, OSError:
        return now
    return min(moment, now)


@dataclass(frozen=True)
class Sender:
    phone_e164: str | None
    user_id: str | None
    name: str | None


@dataclass(frozen=True)
class InboundMessage:
    provider_message_id: str
    sender: Sender
    occurred_at: datetime
    kind: str
    text: str | None
    # System events (D14): the identity this person had before.
    system_type: str | None = None
    previous_user_id: str | None = None

    @property
    def is_opt_out(self) -> bool:
        return self.text is not None and self.text.strip().casefold() in OPT_OUT_WORDS


StatusType = Literal["SENT", "DELIVERED", "READ", "FAILED"]
_STATUSES: dict[str, StatusType] = {
    "sent": "SENT",
    "delivered": "DELIVERED",
    "read": "READ",
    "failed": "FAILED",
}


@dataclass(frozen=True)
class StatusUpdate:
    provider_message_id: str
    status: StatusType | None
    occurred_at: datetime
    our_message_id: str | None
    error_code: str | None


def _contact_for(contacts: list[Any], phone: str | None, user_id: str | None) -> dict[str, Any]:
    for contact in contacts:
        if not isinstance(contact, dict):
            continue
        if (user_id and contact.get("user_id") == user_id) or (
            phone and phone_from_wa_id(contact.get("wa_id")) == phone
        ):
            return contact
    first = contacts[0] if len(contacts) == 1 else None
    return first if isinstance(first, dict) else {}


def inbound_message(payload: dict[str, Any], now: datetime) -> InboundMessage:
    message = payload["message"]
    contacts = _list(payload.get("contacts"))
    phone = phone_from_wa_id(message.get("from"))
    user_id = _text(message.get("from_user_id"), 160)
    contact = _contact_for(contacts, phone, user_id)
    phone = phone or phone_from_wa_id(contact.get("wa_id"))
    user_id = user_id or _text(contact.get("user_id"), 160)
    profile = contact.get("profile")
    name = _text(profile.get("name"), 200) if isinstance(profile, dict) else None
    kind = _text(message.get("type"), 32) or "unknown"
    body = message.get("text")
    text = _text(body.get("body"), 4096) if isinstance(body, dict) and kind == "text" else None
    system = message.get("system") if kind == "system" else None
    system_type = previous = None
    if isinstance(system, dict):
        system_type = _text(system.get("type"), 64)
        previous = _text(system.get("previous_user_id"), 160)
        user_id = _text(system.get("user_id"), 160) or user_id
        phone = phone_from_wa_id(system.get("wa_id")) or phone
    return InboundMessage(
        provider_message_id=str(message["id"]),
        sender=Sender(phone, user_id, name),
        occurred_at=timestamp(message.get("timestamp"), now),
        kind=kind,
        text=text,
        system_type=system_type,
        previous_user_id=previous,
    )


def status_update(payload: dict[str, Any], now: datetime) -> StatusUpdate:
    status = payload["status"]
    errors = _list(status.get("errors"))
    code = errors[0].get("code") if errors and isinstance(errors[0], dict) else None
    return StatusUpdate(
        provider_message_id=str(status["id"]),
        status=_STATUSES.get(str(status.get("status"))),
        occurred_at=timestamp(status.get("timestamp"), now),
        our_message_id=_text(status.get("biz_opaque_callback_data"), 64),
        error_code=None if code is None else str(code)[:64],
    )
