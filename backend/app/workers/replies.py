"""The checks an inbox reply needs at dispatch, on fresh rows (D35, D36, UAT-022).

The API checked the same things when the reply was recorded, but the job may wait: the
window can close, the contact can opt out or withdraw consent, the template can lose its
approval and the month's money can run out. A reply that can no longer be sent ends
SKIPPED with the reason and keeps nothing reserved; it is never sent late.

Unlike a campaign message, a reply is not deferred by quiet hours and not counted by the
frequency cap: it answers a person who wrote (D39 keeps those rules for campaigns).
"""

import math
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, text

from app.core import campaigns as rules
from app.core.consent import latest_first
from app.core.inbox import window_open
from app.workers.campaigns import Go, Skip, _reservation, _row, has_purpose_consent


def is_reply(payload: dict[str, Any]) -> bool:
    return isinstance(payload.get("reply"), dict)


def check(
    connection: Connection,
    tenant_id: UUID,
    message: dict[str, Any],
    mode: str,
    now: datetime,
) -> Go | Skip:
    payload = message["payload"]
    reply = payload["reply"]
    latest_all = connection.execute(
        text(
            "SELECT k.action FROM app.contact_consents k"  # noqa: S608 - constant order
            f" WHERE k.contact_id = :id AND k.scope = 'ALL' ORDER BY {latest_first('k')} LIMIT 1"
        ),
        {"id": message["contact_id"]},
    ).scalar()
    if latest_all == "REVOKED":
        return Skip("CONTACT_SUPPRESSED")
    if payload.get("type") == "text":
        last_inbound = connection.execute(
            text("SELECT last_inbound_at FROM app.conversations WHERE id = :id"),
            {"id": message["conversation_id"]},
        ).scalar()
        if not window_open(last_inbound, now):
            return Skip("WINDOW_CLOSED")
    else:
        template = _row(
            connection,
            "SELECT v.status, t.archived_at FROM app.template_versions v"
            " JOIN app.templates t ON t.tenant_id = v.tenant_id AND t.id = v.template_id"
            " WHERE v.id = :id",
            id=payload.get("template_version_id"),
        )
        if template is None or template["status"] != "APPROVED" or template["archived_at"]:
            return Skip("TEMPLATE_NOT_APPROVED")
        if not has_purpose_consent(connection, message["contact_id"], str(payload["purpose"])):
            return Skip("NO_CONSENT_FOR_PURPOSE")
    if _reservation(connection, message["id"]) is not None:
        return Go()  # reserved by an earlier attempt that was refused and is retried
    return _reserve(connection, tenant_id, message, reply, mode, now)


def _reserve(
    connection: Connection,
    tenant_id: UUID,
    message: dict[str, Any],
    reply: dict[str, Any],
    mode: str,
    now: datetime,
) -> Go | Skip:
    limit = _row(
        connection,
        "SELECT id, limit_minor, reserved_minor, settled_minor FROM app.workspace_limits"
        " WHERE period_start <= :now AND period_end > :now AND currency = :currency FOR UPDATE",
        now=now,
        currency=reply["currency"],
    )
    if limit is None:
        return Skip("BUDGET_LIMIT_MISSING")
    rate = _row(
        connection,
        "SELECT id, amount FROM app.pricing_rates"
        " WHERE mode = :mode AND category = :category AND currency = :currency"
        " AND country IN (:country, '*') AND effective_from <= :now"
        " AND (effective_to IS NULL OR effective_to > :now)"
        " ORDER BY (country = '*') LIMIT 1",
        mode="MOCK" if mode == "MOCK" else "META",
        category=reply["category"],
        currency=reply["currency"],
        country=rules.country_of(message["phone_e164"]) or "",
        now=now,
    )
    if rate is None:
        return Skip("RATE_MISSING")  # D36: no verified rate, no live send
    cost = math.ceil(rate["amount"])
    if limit["reserved_minor"] + limit["settled_minor"] + cost > limit["limit_minor"]:
        return Skip("BUDGET_EXCEEDED")
    connection.execute(
        text(
            "INSERT INTO app.usage_records (tenant_id, message_id, kind, amount_minor, currency,"
            " pricing_rate_id, limit_id, event_key) VALUES (:tenant_id, :message_id, 'RESERVE',"
            " :amount, :currency, :rate, :limit, :key)"
        ),
        {
            "tenant_id": tenant_id,
            "message_id": message["id"],
            "key": f"reserve:{message['id']}",
            "amount": cost,
            "currency": reply["currency"],
            "rate": rate["id"],
            "limit": limit["id"],
        },
    )
    connection.execute(
        text(
            "UPDATE app.workspace_limits SET reserved_minor = reserved_minor + :amount,"
            " updated_at = now() WHERE id = :id"
        ),
        {"amount": cost, "id": limit["id"]},
    )
    return Go()
