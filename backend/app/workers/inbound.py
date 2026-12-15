"""Processing of stored webhook events inside the worker's tenant transaction (TDD 8).

- The sender is found by any known identifier; the phone number may be absent (D6).
- Number and user-ID change events link the new BSUID to the contact that held the old
  one (D14). A conflicting identity is left alone for manual merging.
- An opt-out word records the revocation and suppressions before anything else (D13).
- Status events only move a message forward; FAILED, SKIPPED and CANCELLED are final.
"""

import json
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, text

from app.core.suppression import IdentifierKind, identifier_hash
from app.integrations.whatsapp.webhooks import (
    InboundMessage,
    Sender,
    inbound_message,
    status_update,
)

LINKING_EVENTS = frozenset({"user_changed_number", "user_changed_user_id"})
_RANK = {
    "PENDING": 0,
    "QUEUED": 0,
    "UNKNOWN": 0,
    "ACCEPTED": 1,
    "SENT": 2,
    "DELIVERED": 3,
    "READ": 4,
}
DEFAULT_NAME = "Kontak WhatsApp"


class StatusNotMatched(Exception):
    """A status for a message we cannot find yet (the send may still be recording)."""


def _identities(sender: Sender) -> list[tuple[IdentifierKind, str]]:
    found: list[tuple[IdentifierKind, str]] = []
    if sender.user_id:
        found.append(("PROVIDER_USER_ID", sender.user_id))
    if sender.phone_e164:
        found.append(("PHONE", sender.phone_e164))
    return found


class WebhookProcessor:
    def __init__(self, suppression_key: bytes) -> None:
        self._key = suppression_key

    def apply(
        self,
        connection: Connection,
        tenant_id: UUID,
        account_id: UUID,
        event_key: str,
        payload: dict[str, Any],
        now: datetime,
    ) -> None:
        if payload.get("type") == "message":
            self._message(connection, tenant_id, account_id, inbound_message(payload, now))
        elif payload.get("type") == "status":
            self._status(connection, tenant_id, account_id, event_key, payload, now)
        else:
            raise ValueError("unknown stored event type")

    # Inbound messages ---------------------------------------------------------------

    def _message(
        self, connection: Connection, tenant_id: UUID, account_id: UUID, message: InboundMessage
    ) -> None:
        identities = _identities(message.sender)
        if not identities:
            raise ValueError("inbound message without any sender identifier")
        contact_id = self._contact(connection, tenant_id, account_id, message, identities)
        if message.is_opt_out:
            self._opt_out(connection, tenant_id, contact_id, message, identities)
        if message.kind == "system":
            return
        conversation_id = connection.execute(
            text(
                "INSERT INTO app.conversations (tenant_id, account_id, contact_id, last_inbound_at)"
                " VALUES (:t, :a, :c, :at)"
                " ON CONFLICT (tenant_id, account_id, contact_id) DO UPDATE SET status = 'OPEN',"
                " last_inbound_at = greatest(app.conversations.last_inbound_at,"
                " EXCLUDED.last_inbound_at), updated_at = now() RETURNING id"
            ),
            {"t": tenant_id, "a": account_id, "c": contact_id, "at": message.occurred_at},
        ).scalar_one()
        connection.execute(
            text(
                "INSERT INTO app.messages (tenant_id, account_id, contact_id, conversation_id,"
                " direction, status, provider_message_id, payload, received_at)"
                " VALUES (:t, :a, :c, :conv, 'INBOUND', 'RECEIVED', :p,"
                " CAST(:payload AS jsonb), :at)"
                " ON CONFLICT (account_id, provider_message_id)"
                " WHERE provider_message_id IS NOT NULL DO NOTHING"
            ),
            {
                "t": tenant_id,
                "a": account_id,
                "c": contact_id,
                "conv": conversation_id,
                "p": message.provider_message_id,
                "payload": _json({"type": message.kind, "text": message.text}),
                "at": message.occurred_at,
            },
        )
        connection.execute(
            text(
                "UPDATE app.contacts SET last_interaction_at ="
                " greatest(last_interaction_at, :at), updated_at = now() WHERE id = :c"
            ),
            {"at": message.occurred_at, "c": contact_id},
        )

    def _contact(
        self,
        connection: Connection,
        tenant_id: UUID,
        account_id: UUID,
        message: InboundMessage,
        identities: list[tuple[IdentifierKind, str]],
    ) -> UUID:
        # Serialize work on the same person, so parallel events do not create two contacts.
        for kind, value in identities:
            connection.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                {"k": f"{tenant_id}:{account_id}:{kind}:{value}"},
            )
        contact_id: UUID | None = None
        if message.system_type in LINKING_EVENTS and message.previous_user_id:
            contact_id = self._find_identity(
                connection, account_id, "PROVIDER_USER_ID", message.previous_user_id
            )
        for kind, value in identities:
            contact_id = contact_id or self._find_identity(connection, account_id, kind, value)
        phone = message.sender.phone_e164
        if contact_id is None and phone:
            contact_id = connection.execute(
                text("SELECT id FROM app.contacts WHERE phone_e164 = :p"), {"p": phone}
            ).scalar()
        if contact_id is None:
            contact_id = connection.execute(
                text(
                    "INSERT INTO app.contacts (tenant_id, full_name, phone_e164)"
                    " VALUES (:t, :n, :p) RETURNING id"
                ),
                {"t": tenant_id, "n": message.sender.name or DEFAULT_NAME, "p": phone},
            ).scalar_one()
        elif phone:
            # Record a newly learned or changed number, unless another contact holds it.
            connection.execute(
                text(
                    "UPDATE app.contacts SET phone_e164 = :p, updated_at = now()"
                    " WHERE id = :c AND phone_e164 IS DISTINCT FROM :p"
                    " AND (phone_e164 IS NULL OR :changed)"
                    " AND NOT EXISTS (SELECT 1 FROM app.contacts o WHERE o.phone_e164 = :p)"
                ),
                {
                    "p": phone,
                    "c": contact_id,
                    "changed": message.system_type == "user_changed_number",
                },
            )
        for kind, value in identities:
            connection.execute(
                text(
                    "INSERT INTO app.contact_identities"
                    " (tenant_id, contact_id, account_id, kind, value, first_seen_at, last_seen_at)"
                    " VALUES (:t, :c, :a, :k, :v, :at, :at)"
                    " ON CONFLICT (tenant_id, account_id, kind, value) DO UPDATE SET"
                    " last_seen_at = greatest(app.contact_identities.last_seen_at,"
                    " EXCLUDED.last_seen_at), updated_at = now()"
                ),
                {
                    "t": tenant_id,
                    "c": contact_id,
                    "a": account_id,
                    "k": kind,
                    "v": value,
                    "at": message.occurred_at,
                },
            )
        return UUID(str(contact_id))

    @staticmethod
    def _find_identity(
        connection: Connection, account_id: UUID, kind: str, value: str
    ) -> UUID | None:
        found = connection.execute(
            text(
                "SELECT contact_id FROM app.contact_identities"
                " WHERE account_id = :a AND kind = :k AND value = :v"
            ),
            {"a": account_id, "k": kind, "v": value},
        ).scalar()
        return None if found is None else UUID(str(found))

    def _opt_out(
        self,
        connection: Connection,
        tenant_id: UUID,
        contact_id: UUID,
        message: InboundMessage,
        identities: list[tuple[IdentifierKind, str]],
    ) -> None:
        connection.execute(
            text(
                "INSERT INTO app.contact_consents (tenant_id, contact_id, channel, scope,"
                " action, source, evidence_ref, occurred_at)"
                " VALUES (:t, :c, 'WHATSAPP', 'ALL', 'REVOKED', 'INBOUND_OPT_OUT', :e, :at)"
            ),
            {
                "t": tenant_id,
                "c": contact_id,
                "e": f"whatsapp:{message.provider_message_id}"[:256],
                "at": message.occurred_at,
            },
        )
        for kind, value in identities:
            connection.execute(
                text(
                    "INSERT INTO app.suppressions (tenant_id, identifier_hash, reason, occurred_at)"
                    " VALUES (:t, :h, 'OPT_OUT', :at) ON CONFLICT (tenant_id, identifier_hash)"
                    " DO NOTHING"
                ),
                {
                    "t": tenant_id,
                    "h": identifier_hash(self._key, kind, value),
                    "at": message.occurred_at,
                },
            )

    def is_suppressed(self, connection: Connection, phone: str | None, user_id: str | None) -> bool:
        hashes = [identifier_hash(self._key, "PHONE", phone)] if phone else []
        if user_id:
            hashes.append(identifier_hash(self._key, "PROVIDER_USER_ID", user_id))
        if not hashes:
            return False
        found = connection.execute(
            text("SELECT 1 FROM app.suppressions WHERE identifier_hash = ANY(:h) LIMIT 1"),
            {"h": hashes},
        ).scalar()
        return found is not None

    # Status events ------------------------------------------------------------------

    def _status(
        self,
        connection: Connection,
        tenant_id: UUID,
        account_id: UUID,
        event_key: str,
        payload: dict[str, Any],
        now: datetime,
    ) -> None:
        update = status_update(payload, now)
        if update.status is None:
            return
        row = connection.execute(
            text(
                "SELECT id, status FROM app.messages WHERE account_id = :a"
                " AND direction = 'OUTBOUND' AND provider_message_id = :p FOR UPDATE"
            ),
            {"a": account_id, "p": update.provider_message_id},
        ).first()
        if row is None and update.our_message_id and _is_uuid(update.our_message_id):
            # Our ID travels with the send, so a status can resolve UNKNOWN (TDD 6.4).
            row = connection.execute(
                text(
                    "SELECT id, status FROM app.messages WHERE account_id = :a"
                    " AND direction = 'OUTBOUND' AND id = :m FOR UPDATE"
                ),
                {"a": account_id, "m": update.our_message_id},
            ).first()
        if row is None:
            raise StatusNotMatched(update.provider_message_id)
        message_id, current = row
        connection.execute(
            text(
                "INSERT INTO app.message_events"
                " (tenant_id, message_id, event_key, type, occurred_at, details)"
                " VALUES (:t, :m, :k, :type, :at, CAST(:d AS jsonb))"
                " ON CONFLICT (tenant_id, event_key) DO NOTHING"
            ),
            {
                "t": tenant_id,
                "m": message_id,
                "k": event_key,
                "type": update.status,
                "at": update.occurred_at,
                "d": _json({"error_code": update.error_code}),
            },
        )
        if current not in _RANK:
            return  # FAILED, SKIPPED and CANCELLED are final
        if update.status == "FAILED":
            if _RANK[current] >= _RANK["DELIVERED"]:
                return
        elif _RANK[update.status] <= _RANK[current]:
            return
        connection.execute(
            text(
                "UPDATE app.messages SET status = :s,"
                " provider_message_id = coalesce(provider_message_id, :p),"
                " sent_at = CASE WHEN :s IN ('SENT', 'DELIVERED', 'READ')"
                " THEN coalesce(sent_at, :at) ELSE sent_at END,"
                " last_error_code = CASE WHEN :s = 'FAILED' THEN :code ELSE last_error_code END,"
                " updated_at = now() WHERE id = :m"
            ),
            {
                "s": update.status,
                "p": update.provider_message_id,
                "at": update.occurred_at,
                "code": update.error_code or "PROVIDER",
                "m": message_id,
            },
        )


def _is_uuid(value: str) -> bool:
    try:
        UUID(value)
    except ValueError:
        return False
    return True


def _json(value: dict[str, Any]) -> str:
    return json.dumps(value)
