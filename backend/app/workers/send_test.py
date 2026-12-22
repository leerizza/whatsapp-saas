"""The single authorized test send (D12). Run: make send-test WORKSPACE=<id> TO=<+E.164>

With META_TEST_PROVIDER=KAPSO it sends one free-text message through the Kapso sandbox
instead of a template (D25): add TEXT="..." to the command. Free text is refused for Meta.

It refuses unless every condition holds:
- MESSAGING_MODE is META_TEST and the META_TEST settings are complete;
- TO is in META_TEST_RECIPIENT_ALLOWLIST;
- the workspace has the configured test account, in META_TEST mode and CONNECTED;
- Meta, asked at that moment, reports that the account can send (D17). Any other answer is
  stored as the account's status;
- the recipient never opted out (no revocation, no suppression);
- the person running it types the confirmation phrase at a terminal. There is no flag to
  skip this: each run needs the owner's explicit approval.

It only reads that status from Meta and never sends by itself. It records the contact, the
owner's approval as consent evidence, the message and a SEND_MESSAGE job; the outbox worker
then sends it with the usual checks, committing the attempt before the call (D8). The command
waits for the outcome and reports it. Acceptance is reported as acceptance, never as delivery.
"""

import argparse
import json
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID, uuid4

import httpx
from sqlalchemy import Connection, text

from app.core.config import Settings, get_settings
from app.core.suppression import identifier_hash
from app.db.session import Database, build_engine
from app.integrations.whatsapp import build_adapter
from app.integrations.whatsapp.base import TEXT_MAX, Account, MessagingAdapter

DEFAULT_TEMPLATE = "hello_world"  # Meta's sample template on test numbers
DEFAULT_LANGUAGE = "en_US"
DEFAULT_TEXT = "Pesan uji sistem, abaikan."  # synthetic; the sandbox cannot send templates


class Refused(Exception):
    """A condition for the test send does not hold. No message was recorded."""


@dataclass(frozen=True)
class Request:
    workspace_id: UUID
    to: str
    template: str = DEFAULT_TEMPLATE
    language: str = DEFAULT_LANGUAGE
    # Set only for the Kapso sandbox (D25); a template is sent otherwise.
    text: str | None = None


def phrase(request: Request) -> str:
    return f"KIRIM {request.to}"


def check_settings(settings: Settings, request: Request) -> tuple[str, bytes]:
    if settings.messaging_mode != "META_TEST":
        raise Refused("MESSAGING_MODE is not META_TEST; MOCK never sends.")
    phone_number_id = settings.meta_test_phone_number_id
    if phone_number_id is None or settings.meta_test_access_token is None:
        raise Refused("META_TEST settings are incomplete.")
    if (request.text is not None) != (settings.meta_test_provider == "KAPSO"):
        raise Refused(
            "Free text is only for the Kapso sandbox, and the sandbox cannot send templates:"
            " give TEXT exactly when META_TEST_PROVIDER is KAPSO."
        )
    if request.text is not None and not 1 <= len(request.text) <= TEXT_MAX:
        raise Refused(f"The text must have 1 to {TEXT_MAX} characters.")
    if request.to not in settings.meta_test_recipient_allowlist:
        raise Refused("The recipient is not in META_TEST_RECIPIENT_ALLOWLIST.")
    if settings.suppression_hash_key is None:
        raise Refused("SUPPRESSION_HASH_KEY is required. Run `make setup`.")
    return phone_number_id, settings.suppression_hash_key.get_secret_value().encode()


# Meta health_status codes seen so far; unknown codes are shown as they are.
HINTS = {
    "141006": "the payment method has an error",
    "141010": "business verification has not passed",
    "131000": "the business profile is incomplete (legal name, country, website)",
}


def _explain(reason: str | None) -> str:
    if not reason:
        return ""
    hints = [f"{code}: {hint}" for code, hint in HINTS.items() if code in reason]
    return f" Reported by Meta: {reason}." + (f" Fix in Meta: {'; '.join(hints)}." if hints else "")


def _account(connection: Connection, phone_number_id: str) -> tuple[UUID, str]:
    row = connection.execute(
        text(
            "SELECT id, status, waba_id FROM app.whatsapp_accounts"
            " WHERE mode = 'META_TEST' AND phone_number_id = :p"
        ),
        {"p": phone_number_id},
    ).first()
    if row is None:
        raise Refused("This workspace has not connected the configured test account.")
    if row[1] != "CONNECTED":
        reason = connection.execute(
            text(
                "SELECT last_error FROM app.outbox_jobs WHERE kind = 'VALIDATE_ACCOUNT'"
                " AND account_id = :a AND state = 'DONE' ORDER BY updated_at DESC LIMIT 1"
            ),
            {"a": row[0]},
        ).scalar()
        raise Refused(
            f"The test account is {row[1]}; validate it until it is CONNECTED.{_explain(reason)}"
        )
    return UUID(str(row[0])), str(row[2])


def check_with_provider(
    database: Database,
    adapter: MessagingAdapter,
    workspace_id: UUID,
    account_id: UUID,
    account: Account,
) -> None:
    """The stored status is only as fresh as the last validation, so Meta is asked again."""
    check = adapter.validate_account(account)
    if check.status == "CONNECTED":
        return
    with database.worker_transaction(workspace_id) as connection:
        connection.execute(
            text(
                "UPDATE app.whatsapp_accounts SET status = :status, last_verified_at = now(),"
                " updated_at = now() WHERE id = :id AND status <> 'DISCONNECTED'"
            ),
            {"status": check.status, "id": account_id},
        )
    raise Refused(f"Meta does not allow sending now: {check.status}.{_explain(check.reason)}")


def _opted_out(connection: Connection, key: bytes, to: str, contact_id: object) -> bool:
    suppressed = connection.execute(
        text("SELECT 1 FROM app.suppressions WHERE identifier_hash = :h"),
        {"h": identifier_hash(key, "PHONE", to)},
    ).scalar()
    revoked = (
        contact_id is not None
        and connection.execute(
            text(
                "SELECT 1 FROM app.contact_consents WHERE contact_id = :c AND action = 'REVOKED'"
                " LIMIT 1"
            ),
            {"c": contact_id},
        ).scalar()
    )
    return suppressed is not None or bool(revoked)


def record(
    database: Database,
    settings: Settings,
    request: Request,
    adapter: MessagingAdapter,
    confirm: Callable[[str], str],
) -> UUID:
    """Checks everything, asks for approval, then records the send. Returns our message ID."""
    phone_number_id, key = check_settings(settings, request)
    with database.worker_transaction(request.workspace_id) as connection:
        account_id, waba_id = _account(connection, phone_number_id)
        contact = connection.execute(
            text("SELECT id FROM app.contacts WHERE phone_e164 = :p"), {"p": request.to}
        ).scalar()
        if _opted_out(connection, key, request.to, contact):
            raise Refused("The recipient opted out. An opt-out is never overridden.")
    check_with_provider(
        database,
        adapter,
        request.workspace_id,
        account_id,
        Account(waba_id=waba_id, phone_number_id=phone_number_id, status="CONNECTED"),
    )
    expected = phrase(request)
    content = (
        f"  Text:       {request.text!r}\n"
        if request.text is not None
        else f"  Template:   {request.template} ({request.language})\n"
    )
    provider = "the Kapso sandbox" if settings.meta_test_provider == "KAPSO" else "Meta"
    answer = confirm(
        f"This sends a REAL WhatsApp message through {provider} (META_TEST).\n"
        f"  Workspace:  {request.workspace_id}\n"
        f"  From:       phone number ID {phone_number_id}\n"
        f"  To:         {request.to} (allowlisted test recipient)\n"
        f"{content}"
        f"Type '{expected}' to approve this one send: "
    )
    if answer.strip() != expected:
        raise Refused("Not approved. Nothing was recorded.")
    approval = uuid4()
    with database.worker_transaction(request.workspace_id) as connection:
        # Checked again inside the writing transaction: the state may have changed.
        account_id, _ = _account(connection, phone_number_id)
        contact = connection.execute(
            text("SELECT id FROM app.contacts WHERE phone_e164 = :p FOR UPDATE"),
            {"p": request.to},
        ).scalar()
        if _opted_out(connection, key, request.to, contact):
            raise Refused("The recipient opted out. An opt-out is never overridden.")
        if contact is None:
            contact = connection.execute(
                text(
                    "INSERT INTO app.contacts (tenant_id, full_name, phone_e164)"
                    " VALUES (:t, 'Penerima uji', :p) RETURNING id"
                ),
                {"t": request.workspace_id, "p": request.to},
            ).scalar_one()
        connection.execute(
            text(
                "INSERT INTO app.contact_consents (tenant_id, contact_id, channel, scope,"
                " action, source, evidence_ref, occurred_at)"
                " VALUES (:t, :c, 'WHATSAPP', 'ALL', 'GRANTED', 'OWNER_TEST_APPROVAL', :e, now())"
            ),
            {"t": request.workspace_id, "c": contact, "e": f"send-test:{approval}"},
        )
        message_id = connection.execute(
            text(
                "INSERT INTO app.messages (tenant_id, account_id, contact_id, direction, status,"
                " payload) VALUES (:t, :a, :c, 'OUTBOUND', 'PENDING', CAST(:payload AS jsonb))"
                " RETURNING id"
            ),
            {
                "t": request.workspace_id,
                "a": account_id,
                "c": contact,
                "payload": json.dumps(
                    (
                        {"type": "text", "body": request.text}
                        if request.text is not None
                        else {
                            "template_name": request.template,
                            "language": request.language,
                            "components": [],
                        }
                    )
                    | {"test_send_approval": str(approval)}
                ),
            },
        ).scalar_one()
        connection.execute(
            text(
                "INSERT INTO app.outbox_jobs (tenant_id, kind, message_id, dedup_key)"
                " VALUES (:t, 'SEND_MESSAGE', :m, :d)"
            ),
            {"t": request.workspace_id, "m": message_id, "d": f"send-test:{approval}"},
        )
    return UUID(str(message_id))


OUTCOMES = {
    "ACCEPTED": "Accepted by the provider. This is not delivery; delivery arrives later by"
    " webhook, and none arrives from the Kapso sandbox (D25).",
    "SENT": "Sent by Meta (status webhook received).",
    "DELIVERED": "Delivered (status webhook received).",
    "READ": "Read (status webhook received).",
    "UNKNOWN": "Status belum dapat dipastikan. Jangan kirim ulang sebelum diperiksa.",
    "FAILED": "Meta refused the message.",
    "SKIPPED": "The worker refused to send it.",
}


def wait(
    database: Database,
    request: Request,
    message_id: UUID,
    timeout: float = 60.0,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[str, str | None]:
    """Waits for the outbox worker. Returns the status and its error code, if any."""
    deadline = time.monotonic() + timeout
    while True:
        with database.worker_transaction(request.workspace_id) as connection:
            row = connection.execute(
                text("SELECT status, last_error_code FROM app.messages WHERE id = :m"),
                {"m": message_id},
            ).one()
        if row[0] not in ("PENDING", "QUEUED") or time.monotonic() >= deadline:
            return str(row[0]), row[1]
        sleep(1.0)


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - terminal wiring
    parser = argparse.ArgumentParser(prog="make send-test", description=__doc__.split("\n")[0])
    parser.add_argument("--workspace", required=True, type=UUID)
    parser.add_argument("--to", required=True, help="allowlisted E.164 number")
    parser.add_argument("--template", default=DEFAULT_TEMPLATE)
    parser.add_argument("--language", default=DEFAULT_LANGUAGE)
    parser.add_argument(
        "--text",
        nargs="?",
        const=DEFAULT_TEXT,
        help="free text instead of a template; Kapso sandbox only (D25)",
    )
    args = parser.parse_args(argv)
    if not sys.stdin.isatty():
        print("Refused: run this in a terminal; approval must be typed.", file=sys.stderr)
        return 1
    settings = get_settings()
    database = Database(build_engine(settings.database_url.get_secret_value()))
    request = Request(args.workspace, args.to, args.template, args.language, args.text)
    try:
        # Outside META_TEST the settings check refuses before this adapter is used.
        with httpx.Client() as http:
            adapter = build_adapter(settings, http)
            message_id = record(database, settings, request, adapter, input)
    except Refused as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        database.dispose()
        return 1
    print(f"Recorded message {message_id}. Waiting for the outbox worker…")
    status, code = wait(database, request, message_id)
    database.dispose()
    if status in ("PENDING", "QUEUED"):
        print(f"Still {status} after 60 s. Is the worker running in META_TEST? Do not resend.")
        return 2
    print(f"{status}: {OUTCOMES.get(status, status)}" + (f" (code {code})" if code else ""))
    return 0 if status in ("ACCEPTED", "SENT", "DELIVERED", "READ") else 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
