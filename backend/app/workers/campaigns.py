"""Campaign launch and per-message dispatch checks for the outbox worker (slice 3.2, D32).

Every function runs inside the worker's tenant transaction. Locks are always taken in one
order: the campaign row, then the contact's advisory lock, then the message, then the
workspace limit row. Pause and cancel lock the campaign too, so once either commits no new
attempt can start for that campaign.

- A launch writes one message per eligible recipient of the frozen snapshot, then one
  SEND_MESSAGE job per pending message that has none. Resume runs the same job, which only
  hands back the pending messages; cancel runs it to cancel them.
- Before each attempt: campaign still RUNNING; account CONNECTED; template version still
  APPROVED; consent for the campaign's purpose (D29); contact not archived; frequency cap
  (D27); quiet hours, which defer the send; then the budget, reserved atomically against
  the campaign's budget and the workspace's monthly limit under the limit row's lock
  (D28, UAT-015). A check about the campaign as a whole pauses it with a reason; a check
  about one contact skips that message with a reason.
- A reservation stays with an accepted or UNKNOWN message (it may be billed) and is given
  back when the message ends without reaching the provider: FAILED, SKIPPED, CANCELLED.
"""

import json
import math
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, text

from app.core import campaigns as rules
from app.core.consent import latest_first

FINAL_UNSENT = ("FAILED", "SKIPPED", "CANCELLED")


def _row(connection: Connection, sql: str, **params: Any) -> dict[str, Any] | None:
    row = connection.execute(text(sql), params).mappings().first()
    return None if row is None else dict(row)


def lock_campaign(connection: Connection, campaign_id: UUID) -> dict[str, Any] | None:
    return _row(
        connection,
        "SELECT c.id, c.status, c.revision, c.account_id, c.purpose, c.currency,"
        " c.budget_minor, c.launched_at, c.schedule_at, c.template_version_id,"
        " v.status AS template_status, v.category, v.components, t.name AS template_name,"
        " t.language, t.archived_at AS template_archived_at"
        " FROM app.campaigns c"
        " JOIN app.template_versions v"
        "   ON v.tenant_id = c.tenant_id AND v.id = c.template_version_id"
        " JOIN app.templates t ON t.tenant_id = v.tenant_id AND t.id = v.template_id"
        " WHERE c.id = :id FOR UPDATE OF c",
        id=campaign_id,
    )


def pause(connection: Connection, campaign_id: UUID, reason: str) -> None:
    connection.execute(
        text(
            "UPDATE app.campaigns SET status = 'PAUSED', status_reason = :reason,"
            " updated_at = now() WHERE id = :id AND status = 'RUNNING'"
        ),
        {"reason": reason, "id": campaign_id},
    )


# Launch, hand back and cancel --------------------------------------------------------


def run_campaign(
    connection: Connection, tenant_id: UUID, campaign_id: UUID, job_id: UUID, now: datetime
) -> None:
    campaign = lock_campaign(connection, campaign_id)
    if campaign is None:
        return
    status = campaign["status"]
    if status == "CANCELLED":
        cancel_pending(connection, campaign_id)
        return
    if status == "SCHEDULED":
        if not rules.is_due(campaign["schedule_at"], now):
            return  # an older job; the current schedule has its own
        connection.execute(
            text("UPDATE app.campaigns SET status = 'RUNNING', updated_at = now() WHERE id = :id"),
            {"id": campaign_id},
        )
    elif status != "RUNNING":
        return  # paused, reopened or ended since the job was queued
    if campaign["launched_at"] is None:
        _write_messages(connection, tenant_id, campaign)
    connection.execute(
        text(
            "INSERT INTO app.outbox_jobs (tenant_id, kind, message_id, dedup_key)"
            " SELECT m.tenant_id, 'SEND_MESSAGE', m.id, 'send:' || m.id || ':' || :run"
            " FROM app.messages m WHERE m.campaign_id = :campaign AND m.status = 'PENDING'"
            " AND NOT EXISTS (SELECT 1 FROM app.outbox_jobs j WHERE j.tenant_id = m.tenant_id"
            "   AND j.message_id = m.id AND j.state IN ('PENDING', 'LEASED'))"
        ),
        {"campaign": campaign_id, "run": str(job_id)},
    )
    settle(connection, campaign_id)


def _write_messages(connection: Connection, tenant_id: UUID, campaign: dict[str, Any]) -> None:
    """One message per eligible recipient of the confirmed snapshot, rendered by the same
    renderer as the preview (D30). Runs once: launched_at marks it under the lock."""
    recipients = connection.execute(
        text(
            "SELECT id, contact_id, variables FROM app.campaign_recipients"
            " WHERE campaign_id = :id AND snapshot_revision = :revision"
            " AND eligibility = 'ELIGIBLE' ORDER BY created_at, id"
        ),
        {"id": campaign["id"], "revision": campaign["revision"]},
    ).mappings()
    rows = []
    for recipient in recipients:
        rendered = rules.render(campaign["components"], recipient["variables"])
        payload = {
            "template_name": campaign["template_name"],
            "language": campaign["language"],
            "components": rendered.components,
            "body": rendered.body,
        }
        rows.append(
            {
                "tenant_id": tenant_id,
                "account_id": campaign["account_id"],
                "contact_id": recipient["contact_id"],
                "payload": json.dumps(payload),
                "campaign_id": campaign["id"],
                "recipient_id": recipient["id"],
            }
        )
    if rows:
        connection.execute(
            text(
                "INSERT INTO app.messages (tenant_id, account_id, contact_id, direction,"
                " status, payload, campaign_id, campaign_recipient_id)"
                " VALUES (:tenant_id, :account_id, :contact_id, 'OUTBOUND', 'PENDING',"
                " CAST(:payload AS jsonb), :campaign_id, :recipient_id)"
            ),
            rows,
        )
    connection.execute(
        text("UPDATE app.campaigns SET launched_at = now(), updated_at = now() WHERE id = :id"),
        {"id": campaign["id"]},
    )


def cancel_pending(connection: Connection, campaign_id: UUID) -> None:
    """Cancels what was not handed to the provider. A QUEUED message has an attempt in
    flight and keeps its true outcome (UAT-014)."""
    cancelled = connection.execute(
        text(
            "UPDATE app.messages SET status = 'CANCELLED', last_error_code = 'CAMPAIGN_CANCELLED',"
            " updated_at = now() WHERE campaign_id = :id AND status = 'PENDING' RETURNING id"
        ),
        {"id": campaign_id},
    ).scalars()
    for message_id in list(cancelled):
        release(connection, message_id)


def settle(connection: Connection, campaign_id: UUID) -> None:
    """A running, launched campaign with nothing left to send ends (TDD 7). Later status
    events change the message counts, never this final status (UAT-017)."""
    connection.execute(
        text(
            "UPDATE app.campaigns c SET updated_at = now(), completed_at = now(),"
            " status = CASE WHEN EXISTS (SELECT 1 FROM app.messages m"
            "   WHERE m.campaign_id = c.id AND m.status IN ('FAILED', 'UNKNOWN'))"
            "   THEN 'COMPLETED_WITH_ERRORS' ELSE 'COMPLETED' END"
            " WHERE c.id = :id AND c.status = 'RUNNING' AND c.launched_at IS NOT NULL"
            " AND NOT EXISTS (SELECT 1 FROM app.messages m WHERE m.campaign_id = c.id"
            "   AND m.status IN ('PENDING', 'QUEUED'))"
        ),
        {"id": campaign_id},
    )


# Dispatch checks ---------------------------------------------------------------------


@dataclass(frozen=True)
class Go:
    """Every check passed; the money is reserved."""


@dataclass(frozen=True)
class Skip:
    code: str


@dataclass(frozen=True)
class Hold:
    """The campaign is not running (or was just paused): the message stays PENDING."""


@dataclass(frozen=True)
class Defer:
    until: datetime


Verdict = Go | Skip | Hold | Defer


def check(
    connection: Connection,
    tenant_id: UUID,
    campaign: dict[str, Any],
    message: dict[str, Any],
    mode: str,
    now: datetime,
) -> Verdict:
    """The checks a campaign message needs on fresh rows just before its attempt."""
    campaign_id = campaign["id"]
    if campaign["status"] != "RUNNING":
        return Hold()
    if message["account_status"] != "CONNECTED":
        pause(connection, campaign_id, "ACCOUNT_NOT_CONNECTED")  # UAT-010b
        return Hold()
    if campaign["template_status"] != "APPROVED" or campaign["template_archived_at"]:
        pause(connection, campaign_id, "TEMPLATE_NOT_APPROVED")
        return Hold()
    if message["archived_at"] is not None:
        return Skip("ARCHIVED")
    if not has_purpose_consent(connection, message["contact_id"], campaign["purpose"]):
        return Skip("NO_CONSENT_FOR_PURPOSE")
    # The period row that holds this moment; its timezone is the workspace's, stored when
    # the owner set the limit (the worker does not read workspace settings).
    limit = _row(
        connection,
        "SELECT id, limit_minor, reserved_minor, settled_minor, frequency_cap, quiet_hours,"
        " timezone FROM app.workspace_limits WHERE period_start <= :now AND period_end > :now"
        " AND currency = :currency FOR UPDATE",
        now=now,
        currency=campaign["currency"],
    )
    if limit is None:
        pause(connection, campaign_id, "BUDGET_LIMIT_MISSING")
        return Hold()
    if _recent(connection, campaign_id, message["contact_id"], now) >= int(limit["frequency_cap"]):
        return Skip("FREQUENCY_CAP")
    until = rules.quiet_until(now, limit["timezone"], limit["quiet_hours"])
    if until is not None:
        return Defer(until)
    if _reservation(connection, message["id"]) is not None:
        return Go()  # reserved by an earlier attempt that was refused and is retried
    return _reserve(connection, tenant_id, campaign, message, limit, mode, now)


def has_purpose_consent(connection: Connection, contact_id: UUID, purpose: str) -> bool:
    """D29: the latest event for this purpose or ALL; a revocation (always ALL) wins."""
    latest = connection.execute(
        text(
            "SELECT k.action FROM app.contact_consents k WHERE k.contact_id = :id"  # noqa: S608
            f" AND k.scope IN ('ALL', :purpose) ORDER BY {latest_first('k')} LIMIT 1"
        ),
        {"id": contact_id, "purpose": purpose},
    ).scalar()
    return bool(latest == "GRANTED")


def _recent(connection: Connection, campaign_id: UUID, contact_id: UUID, now: datetime) -> int:
    """Messages of other campaigns that reached an attempt in the window (D27). The
    advisory lock makes two campaigns' checks for one contact take turns."""
    connection.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:contact, 27))"),
        {"contact": str(contact_id)},
    )
    return int(
        connection.execute(
            text(
                "SELECT count(DISTINCT m.id) FROM app.messages m"
                " JOIN app.message_attempts a ON a.tenant_id = m.tenant_id AND a.message_id = m.id"
                " WHERE m.contact_id = :contact AND m.campaign_id IS NOT NULL"
                " AND m.campaign_id <> :campaign AND a.attempt_no = 1 AND a.started_at > :since"
            ),
            {
                "contact": contact_id,
                "campaign": campaign_id,
                "since": now - rules.FREQUENCY_WINDOW,
            },
        ).scalar_one()
    )


def _reservation(connection: Connection, message_id: UUID) -> dict[str, Any] | None:
    """The reservation a message holds, if it was not given back."""
    return _row(
        connection,
        "SELECT r.amount_minor, r.limit_id FROM app.usage_records r"
        " WHERE r.message_id = :id AND r.kind = 'RESERVE' AND NOT EXISTS ("
        "   SELECT 1 FROM app.usage_records x WHERE x.tenant_id = r.tenant_id"
        "   AND x.message_id = r.message_id AND x.kind = 'RELEASE')",
        id=message_id,
    )


def _reserve(
    connection: Connection,
    tenant_id: UUID,
    campaign: dict[str, Any],
    message: dict[str, Any],
    limit: dict[str, Any],
    mode: str,
    now: datetime,
) -> Verdict:
    rate = _row(
        connection,
        "SELECT id, amount FROM app.pricing_rates"
        " WHERE mode = :mode AND category = :category AND currency = :currency"
        " AND country IN (:country, '*') AND effective_from <= :now"
        " AND (effective_to IS NULL OR effective_to > :now)"
        " ORDER BY (country = '*') LIMIT 1",
        mode="MOCK" if mode == "MOCK" else "META",
        category=campaign["category"],
        currency=campaign["currency"],
        country=rules.country_of(message["phone_e164"]) or "",
        now=now,
    )
    if rate is None:
        pause(connection, campaign["id"], "RATE_MISSING")  # D28: no rate, no live send
        return Hold()
    cost = math.ceil(rate["amount"])
    held = int(
        connection.execute(
            text(
                "SELECT coalesce(sum(CASE r.kind WHEN 'RESERVE' THEN r.amount_minor"
                " ELSE -r.amount_minor END), 0) FROM app.usage_records r"
                " JOIN app.messages m ON m.tenant_id = r.tenant_id AND m.id = r.message_id"
                " WHERE m.campaign_id = :id AND r.kind IN ('RESERVE', 'RELEASE')"
            ),
            {"id": campaign["id"]},
        ).scalar_one()
    )
    if held + cost > campaign["budget_minor"]:
        pause(connection, campaign["id"], "CAMPAIGN_BUDGET_EXHAUSTED")
        return Hold()
    if limit["reserved_minor"] + limit["settled_minor"] + cost > limit["limit_minor"]:
        pause(connection, campaign["id"], "BUDGET_EXHAUSTED")
        return Hold()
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
            "currency": campaign["currency"],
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


def release(connection: Connection, message_id: UUID) -> None:
    """Gives a reservation back to the period row it came from; does nothing without one."""
    held = _reservation(connection, message_id)
    if held is None:
        return
    connection.execute(
        text(
            "INSERT INTO app.usage_records (tenant_id, message_id, kind, amount_minor, currency,"
            " limit_id, event_key) SELECT tenant_id, message_id, 'RELEASE', amount_minor,"
            " currency, limit_id, 'release:' || message_id FROM app.usage_records"
            " WHERE message_id = :id AND kind = 'RESERVE'"
        ),
        {"id": message_id},
    )
    connection.execute(
        text(
            "UPDATE app.workspace_limits SET reserved_minor = reserved_minor - :amount,"
            " updated_at = now() WHERE id = :id"
        ),
        {"amount": held["amount_minor"], "id": held["limit_id"]},
    )
