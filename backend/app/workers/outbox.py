"""The PostgreSQL outbox worker (D9). Run with: python -m app.workers.outbox

Rules this module keeps (TDD 6, D8):
- No database transaction stays open across a provider call.
- A message_attempts row is committed before every send. A job found with an open attempt
  (its lease expired mid-call, or the worker crashed) makes the message UNKNOWN; it is
  never sent again automatically.
- Fresh records are checked immediately before a send: account status and consent.
- A job is finished only by the lease holder: `attempts` acts as a fencing token, so a
  worker whose lease expired cannot overwrite the work of the worker that took over.
- An adapter works only for accounts of its own mode: a simulated answer is never recorded
  for a real account, nor the other way round.
- Campaign messages pass the dispatch checks of `campaigns.py` (D32) after the common ones:
  a check about the whole campaign pauses it and leaves the message PENDING, quiet hours
  defer the job without spending an attempt, and the budget is reserved last.
"""

import hashlib
import logging
import random
import signal
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import Connection, text

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import Database, build_engine
from app.integrations.storage import PrivateStorage, StorageUnavailable, build_storage
from app.integrations.whatsapp import build_adapter
from app.integrations.whatsapp.base import (
    Accepted,
    Account,
    MessagingAdapter,
    OutboundMessage,
    Recipient,
    Rejected,
    TemplateDraft,
    TemplateListFailed,
    TemplateMessage,
    TemplateRefused,
    TemplateSubmitted,
    TemplateUnknown,
    TextMessage,
    Unknown,
)
from app.services.imports import preview_version
from app.workers import campaigns as dispatch
from app.workers import replies
from app.workers.imports import fail_job, run_commit, run_inspect, run_preview
from app.workers.inbound import StatusNotMatched, WebhookProcessor
from app.workers.templates import (
    abandon_submission,
    live_version,
    record_sync,
    record_taken,
    set_submission,
)

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
LEASE_SECONDS = 60
BASE_DELAY_SECONDS = 10.0
MAX_DELAY_SECONDS = 900.0


@dataclass(frozen=True)
class Job:
    id: UUID
    tenant_id: UUID
    kind: str
    attempts: int


WRONG_MODE = "ACCOUNT_MODE"  # the account belongs to another messaging mode


class Retry(Exception):
    """A definite, transient failure: try the job again later, not before `after` seconds
    when the provider said so."""

    def __init__(self, reason: str, after: float | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.after = after


class Deferred(Exception):
    """Not now and not a failure (quiet hours, D27): the job waits, its attempt unspent."""

    def __init__(self, until: datetime) -> None:
        super().__init__(until.isoformat())
        self.until = until


def backoff(attempts: int, jitter: Callable[[float], float]) -> float:
    delay: float = min(BASE_DELAY_SECONDS * 2.0 ** max(attempts - 1, 0), MAX_DELAY_SECONDS)
    return delay + jitter(delay)


def _row(connection: Connection, sql: str, **params: Any) -> dict[str, Any] | None:
    row = connection.execute(text(sql), params).mappings().first()
    return None if row is None else dict(row)


class OutboxWorker:
    def __init__(
        self,
        database: Database,
        adapter: MessagingAdapter,
        *,
        suppression_key: bytes,
        storage: PrivateStorage | None = None,
        jitter: Callable[[float], float] = lambda delay: random.uniform(0, delay / 5),  # noqa: S311
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._database = database
        self._adapter = adapter
        self._storage = storage
        self._jitter = jitter
        self._clock = clock
        self._inbound = WebhookProcessor(suppression_key)
        self._handlers: dict[str, Callable[[Job], None]] = {
            "VALIDATE_ACCOUNT": self._validate_account,
            "SEND_MESSAGE": self._send_message,
            "PROCESS_WEBHOOK": self._process_webhook,
            "SUBMIT_TEMPLATE": self._submit_template,
            "SYNC_TEMPLATES": self._sync_templates,
            "INSPECT_IMPORT": self._inspect_import,
            "PREVIEW_IMPORT": self._preview_import,
            "COMMIT_IMPORT": self._commit_import,
            "RUN_CAMPAIGN": self._run_campaign,
        }

    # Claiming and finishing ---------------------------------------------------------

    def claim(self, limit: int = 10) -> list[Job]:
        with self._database.unscoped_transaction() as connection:
            rows = connection.execute(
                text("SELECT * FROM app.claim_outbox_jobs(:limit, :lease)"),
                {"limit": limit, "lease": LEASE_SECONDS},
            ).mappings()
            return [Job(row["id"], row["tenant_id"], row["kind"], row["attempts"]) for row in rows]

    @staticmethod
    def _finish(connection: Connection, job: Job, state: str, error: str | None = None) -> bool:
        changed = connection.execute(
            text(
                "UPDATE app.outbox_jobs SET state = :state, lease_until = NULL,"
                " last_error = :error, updated_at = now()"
                " WHERE id = :id AND state = 'LEASED' AND attempts = :attempts"
            ),
            {"state": state, "error": error, "id": job.id, "attempts": job.attempts},
        ).rowcount
        return bool(changed == 1)

    def _reschedule(self, job: Job, reason: str, after: float | None = None) -> None:
        with self._database.worker_transaction(job.tenant_id) as connection:
            if job.attempts >= MAX_ATTEMPTS:
                if self._finish(connection, job, "FAILED", reason[:256]):
                    abandon_submission(connection, job.id)
                return
            connection.execute(
                text(
                    "UPDATE app.outbox_jobs SET state = 'PENDING', lease_until = NULL,"
                    " available_at = now() + make_interval(secs => :delay),"
                    " last_error = :error, updated_at = now()"
                    " WHERE id = :id AND state = 'LEASED' AND attempts = :attempts"
                ),
                {
                    # A provider's hint is honoured, still within the cap (UAT-009).
                    "delay": min(
                        max(backoff(job.attempts, self._jitter), after or 0.0),
                        MAX_DELAY_SECONDS,
                    ),
                    "error": reason[:256],
                    "id": job.id,
                    "attempts": job.attempts,
                },
            )

    def _defer(self, job: Job, until: datetime) -> None:
        with self._database.worker_transaction(job.tenant_id) as connection:
            connection.execute(
                text(
                    "UPDATE app.outbox_jobs SET state = 'PENDING', lease_until = NULL,"
                    " available_at = :until, attempts = attempts - 1,"
                    " last_error = 'QUIET_HOURS', updated_at = now()"
                    " WHERE id = :id AND state = 'LEASED' AND attempts = :attempts"
                ),
                {"until": until, "id": job.id, "attempts": job.attempts},
            )

    def run_once(self, limit: int = 10) -> int:
        jobs = self.claim(limit)
        for job in jobs:
            self.process(job)
        return len(jobs)

    def process(self, job: Job) -> None:
        handler = self._handlers.get(job.kind)
        if handler is None:
            # Kept visible, never dropped silently.
            with self._database.worker_transaction(job.tenant_id) as connection:
                self._finish(connection, job, "FAILED", f"no handler for {job.kind}")
            return
        try:
            handler(job)
        except Retry as exc:
            self._reschedule(job, exc.reason, exc.after)
        except Deferred as exc:
            self._defer(job, exc.until)
        except Exception as exc:
            logger.exception("outbox job failed", extra={"job_id": str(job.id), "kind": job.kind})
            self._reschedule(job, type(exc).__name__)

    # Campaigns ----------------------------------------------------------------------

    def _run_campaign(self, job: Job) -> None:
        with self._database.worker_transaction(job.tenant_id) as connection:
            campaign_id = connection.execute(
                text("SELECT campaign_id FROM app.outbox_jobs WHERE id = :id"), {"id": job.id}
            ).scalar_one()
            dispatch.run_campaign(connection, job.tenant_id, campaign_id, job.id, self._clock())
            self._finish(connection, job, "DONE")

    @staticmethod
    def _end_unsent(
        connection: Connection, message_id: Any, campaign_id: Any, status: str, code: str
    ) -> None:
        """A message that ends without reaching the provider gives its money back."""
        OutboxWorker._set_status(connection, message_id, status, code)
        dispatch.release(connection, message_id)  # nothing to give back without a reservation
        if campaign_id is not None:
            dispatch.settle(connection, campaign_id)

    # Account validation -------------------------------------------------------------

    def _validate_account(self, job: Job) -> None:
        with self._database.worker_transaction(job.tenant_id) as connection:
            row = _row(
                connection,
                "SELECT a.id, a.waba_id, a.phone_number_id, a.status, a.mode"
                " FROM app.outbox_jobs j"
                " JOIN app.whatsapp_accounts a ON a.tenant_id = j.tenant_id AND a.id = j.account_id"
                " WHERE j.id = :id",
                id=job.id,
            )
            if row is None or row["status"] == "DISCONNECTED":
                self._finish(connection, job, "DONE")
                return
            if row["mode"] != self._adapter.mode:
                self._finish(connection, job, "FAILED", WRONG_MODE)
                return
        check = self._adapter.validate_account(
            Account(row["waba_id"], row["phone_number_id"], row["status"])
        )
        with self._database.worker_transaction(job.tenant_id) as connection:
            # A disconnect that happened meanwhile wins.
            connection.execute(
                text(
                    "UPDATE app.whatsapp_accounts SET status = :status, last_verified_at = now(),"
                    " updated_at = now() WHERE id = :id AND status <> 'DISCONNECTED'"
                ),
                {"status": check.status, "id": row["id"]},
            )
            # The reason explains a restriction to the operator, e.g. in `make send-test`.
            self._finish(connection, job, "DONE", check.reason and check.reason[:256])

    # Templates ----------------------------------------------------------------------

    def _submit_template(self, job: Job) -> None:
        """Sends one draft version. SENDING is committed before the call, so a worker that
        dies in between leaves an unknown outcome behind and not a second submission."""
        with self._database.worker_transaction(job.tenant_id) as connection:
            row = _row(
                connection,
                "SELECT v.id AS version_id, v.status, v.submission, v.components, v.category,"
                " t.id AS template_id, t.name, t.language, t.archived_at, a.waba_id,"
                " a.phone_number_id, a.status AS account_status, a.mode"
                " FROM app.outbox_jobs j"
                " JOIN app.template_versions v"
                " ON v.tenant_id = j.tenant_id AND v.id = j.template_version_id"
                " JOIN app.templates t ON t.tenant_id = v.tenant_id AND t.id = v.template_id"
                " JOIN app.whatsapp_accounts a"
                " ON a.tenant_id = t.tenant_id AND a.id = t.account_id"
                " WHERE j.id = :id AND j.state = 'LEASED' AND j.attempts = :attempts"
                " FOR UPDATE OF v, t",
                id=job.id,
                attempts=job.attempts,
            )
            if row is None:
                return  # Another worker took this job over.
            if row["submission"] == "SENDING":
                set_submission(connection, row["version_id"], "UNKNOWN")
                self._finish(connection, job, "DONE", "outcome unknown after an interruption")
                return
            if row["submission"] != "QUEUED" or row["archived_at"] is not None:
                if row["submission"] == "QUEUED":
                    set_submission(connection, row["version_id"], None)
                self._finish(connection, job, "DONE", "nothing to submit")
                return
            if row["account_status"] != "CONNECTED" or row["mode"] != self._adapter.mode:
                # Never sent, so it is a plain draft that can be submitted again.
                set_submission(connection, row["version_id"], None)
                if row["mode"] != self._adapter.mode:
                    self._finish(connection, job, "FAILED", WRONG_MODE)
                else:
                    self._finish(connection, job, "DONE", "ACCOUNT_" + row["account_status"])
                return
            live = live_version(connection, row["template_id"])
            set_submission(connection, row["version_id"], "SENDING")
        account = Account(row["waba_id"], row["phone_number_id"], row["account_status"])
        draft = TemplateDraft(
            name=row["name"],
            language=row["language"],
            category=row["category"],
            components=list(row["components"]),
            provider_template_id=None if live is None else live["provider_template_id"],
            category_changed=live is None or live["category"] != row["category"],
        )
        result = self._adapter.submit_template(account, draft)
        with self._database.worker_transaction(job.tenant_id) as connection:
            if isinstance(result, TemplateSubmitted):
                record_taken(
                    connection,
                    row["template_id"],
                    row["version_id"],
                    result.provider_template_id,
                    result.status,
                    result.provider_status_raw,
                )
                self._finish(connection, job, "DONE")
                return
            if isinstance(result, TemplateUnknown):
                set_submission(connection, row["version_id"], "UNKNOWN")
                self._finish(connection, job, "DONE", "outcome unknown: " + result.reason[:200])
                return
            if not result.retryable:
                if result.verdict:
                    self._record_refusal(connection, row["version_id"], result)
                else:
                    set_submission(connection, row["version_id"], None)
                self._finish(connection, job, "DONE", result.reason[:256])
                return
            set_submission(connection, row["version_id"], "QUEUED")
        raise Retry(result.reason)

    @staticmethod
    def _record_refusal(connection: Connection, version_id: UUID, result: TemplateRefused) -> None:
        """A refusal of this wording. The version the provider already has is unaffected."""
        connection.execute(
            text(
                "UPDATE app.template_versions SET status = 'REJECTED', submission = NULL,"
                " provider_status_raw = :raw, synced_at = now(), updated_at = now()"
                " WHERE id = :id AND submission IN ('SENDING', 'UNKNOWN')"
            ),
            {"raw": f"{result.code or 'REFUSED'}: {result.reason}"[:128], "id": version_id},
        )

    def _sync_templates(self, job: Job) -> None:
        """Records the provider's view of every template on the account. Nothing is
        deleted: one the provider no longer lists keeps its last known state."""
        with self._database.worker_transaction(job.tenant_id) as connection:
            row = _row(
                connection,
                "SELECT a.id, a.waba_id, a.phone_number_id, a.status, a.mode, now() AS read_at"
                " FROM app.outbox_jobs j JOIN app.whatsapp_accounts a"
                " ON a.tenant_id = j.tenant_id AND a.id = j.account_id"
                " WHERE j.id = :id",
                id=job.id,
            )
            if row is None or row["status"] == "DISCONNECTED":
                self._finish(connection, job, "DONE")
                return
            if row["mode"] != self._adapter.mode:
                self._finish(connection, job, "FAILED", WRONG_MODE)
                return
        found = self._adapter.list_templates(
            Account(row["waba_id"], row["phone_number_id"], row["status"])
        )
        if isinstance(found, TemplateListFailed) and found.retryable:
            raise Retry(found.reason)
        with self._database.worker_transaction(job.tenant_id) as connection:
            if isinstance(found, TemplateListFailed):
                self._finish(connection, job, "FAILED", found.reason[:256])
                return
            skipped = record_sync(connection, job.tenant_id, row["id"], found, row["read_at"])
            summary = f"{len(found)} templates read, {skipped} skipped"
            self._finish(connection, job, "DONE", summary)

    # Contact imports ----------------------------------------------------------------

    def _import_job(self, job: Job) -> dict[str, Any] | None:
        """The import this job points at, while it is still the one being processed."""
        with self._database.worker_transaction(job.tenant_id) as connection:
            row = _row(
                connection,
                "SELECT i.id, i.object_key, i.file_sha256, i.mapping, i.worksheet, i.state,"
                " i.counts FROM app.outbox_jobs j"
                " JOIN app.import_jobs i ON i.tenant_id = j.tenant_id AND i.id = j.import_job_id"
                " WHERE j.id = :id",
                id=job.id,
            )
            if row is None or row["state"] != "PROCESSING":
                # Previewed again, committed or gone: this job has nothing left to do.
                self._finish(connection, job, "DONE", None if row is None else row["state"])
                return None
        return row

    def _file_of(self, job: Job, row: dict[str, Any], expect_digest: bool) -> bytes | None:
        """Reads the stored file. A missing store or a changed file fails the import, which
        a person can start again, rather than leaving the job stuck in PROCESSING."""
        reason: str | None = None
        content = b""
        if self._storage is None:
            reason = "STORAGE_UNAVAILABLE"
        else:
            try:
                content = self._storage.get(row["object_key"])
            except StorageUnavailable:
                reason = "STORAGE_UNAVAILABLE"
        # A commit must write the file the preview described, nothing else.
        if reason is None and expect_digest:
            if hashlib.sha256(content).hexdigest() != row["file_sha256"]:
                reason = "FILE_CHANGED"
        if reason is None:
            return content
        with self._database.worker_transaction(job.tenant_id) as connection:
            fail_job(connection, row["id"], reason)
            self._finish(connection, job, "DONE", reason)
        return None

    def _inspect_import(self, job: Job) -> None:
        """Reads the header rows after an upload. The columns only describe the file, which
        never changes, so this runs whatever the import's state."""
        with self._database.worker_transaction(job.tenant_id) as connection:
            row = _row(
                connection,
                "SELECT i.id, i.object_key, i.file_sha256, i.state, i.sheets"
                " FROM app.outbox_jobs j"
                " JOIN app.import_jobs i ON i.tenant_id = j.tenant_id AND i.id = j.import_job_id"
                " WHERE j.id = :id",
                id=job.id,
            )
            if row is None or row["sheets"] is not None:
                self._finish(connection, job, "DONE", None if row is None else "already read")
                return
        content = b""
        reason: str | None = None
        if self._storage is None:
            reason = "STORAGE_UNAVAILABLE"
        else:
            try:
                content = self._storage.get(row["object_key"])
            except StorageUnavailable:
                reason = "STORAGE_UNAVAILABLE"
        if reason is None and hashlib.sha256(content).hexdigest() != row["file_sha256"]:
            reason = "FILE_CHANGED"
        with self._database.worker_transaction(job.tenant_id) as connection:
            if reason is None:
                run_inspect(connection, row, content)
            elif row["state"] == "UPLOADED":
                # Nothing can be mapped without the columns; the person uploads again.
                fail_job(connection, row["id"], reason)
            self._finish(connection, job, "DONE", reason)

    def _preview_import(self, job: Job) -> None:
        row = self._import_job(job)
        if row is None:
            return
        content = self._file_of(job, row, expect_digest=False)
        if content is None:
            return
        version = preview_version(row["file_sha256"], dict(row["mapping"]), row["worksheet"])
        with self._database.worker_transaction(job.tenant_id) as connection:
            run_preview(connection, job.tenant_id, row, content, version)
            self._finish(connection, job, "DONE")

    def _commit_import(self, job: Job) -> None:
        row = self._import_job(job)
        if row is None:
            return
        content = self._file_of(job, row, expect_digest=True)
        if content is None:
            return
        with self._database.worker_transaction(job.tenant_id) as connection:
            run_commit(connection, job.tenant_id, row, content)
            self._finish(connection, job, "DONE")

    # Sending ------------------------------------------------------------------------

    def _send_message(self, job: Job) -> None:
        prepared = self._prepare_send(job)
        if prepared is None:
            return
        account, message, attempt_no, campaign_id = prepared
        result = (
            self._adapter.send_text(account, message)
            if isinstance(message, TextMessage)
            else self._adapter.send_template(account, message)
        )
        with self._database.worker_transaction(job.tenant_id) as connection:
            if campaign_id is not None:
                dispatch.lock_campaign(connection, campaign_id)  # the lock order of D32
            if isinstance(result, Accepted):
                self._close_attempt(connection, message.message_id, attempt_no, "ACCEPTED", None)
                # A status webhook may already have moved the message on (inbound.py).
                connection.execute(
                    text(
                        "UPDATE app.messages SET provider_message_id = :provider,"
                        " status = CASE WHEN status = 'QUEUED' THEN 'ACCEPTED' ELSE status END,"
                        " last_error_code = NULL, updated_at = now() WHERE id = :id"
                    ),
                    {"provider": result.provider_message_id, "id": message.message_id},
                )
                self._finish(connection, job, "DONE")
            elif isinstance(result, Unknown):
                self._close_attempt(connection, message.message_id, attempt_no, "UNKNOWN", None)
                self._set_status(connection, message.message_id, "UNKNOWN", "UNKNOWN", True)
                self._finish(connection, job, "DONE", result.reason[:256])
            elif isinstance(result, Rejected):
                self._close_attempt(
                    connection, message.message_id, attempt_no, "REJECTED", result.code
                )
                if result.retryable and job.attempts < MAX_ATTEMPTS:
                    self._set_status(connection, message.message_id, "PENDING", result.code, True)
                else:
                    self._set_status(connection, message.message_id, "FAILED", result.code, True)
                    dispatch.release(connection, UUID(message.message_id))
                    self._finish(connection, job, "DONE", result.reason[:256])
            if campaign_id is not None:
                dispatch.settle(connection, campaign_id)
        if isinstance(result, Rejected) and result.retryable and job.attempts < MAX_ATTEMPTS:
            raise Retry(result.reason, result.retry_after)

    def _prepare_send(self, job: Job) -> tuple[Account, OutboundMessage, int, UUID | None] | None:
        """Checks fresh records and commits the attempt. None when nothing may be sent."""
        with self._database.worker_transaction(job.tenant_id) as connection:
            campaign_id = connection.execute(
                text(
                    "SELECT m.campaign_id FROM app.outbox_jobs j JOIN app.messages m"
                    " ON m.tenant_id = j.tenant_id AND m.id = j.message_id WHERE j.id = :id"
                ),
                {"id": job.id},
            ).scalar()
            # The campaign before the message: pause and cancel take the same lock first.
            campaign = dispatch.lock_campaign(connection, campaign_id) if campaign_id else None
            row = _row(
                connection,
                "SELECT m.id, m.status, m.payload, m.contact_id, m.account_id, m.conversation_id,"
                " a.waba_id, a.phone_number_id, a.status AS account_status, a.mode,"
                " c.phone_e164, c.archived_at"
                " FROM app.outbox_jobs j"
                " JOIN app.messages m ON m.tenant_id = j.tenant_id AND m.id = j.message_id"
                " JOIN app.whatsapp_accounts a ON a.tenant_id = m.tenant_id AND a.id = m.account_id"
                " JOIN app.contacts c ON c.tenant_id = m.tenant_id AND c.id = m.contact_id"
                " WHERE j.id = :id FOR UPDATE OF m",
                id=job.id,
            )
            if row is None or row["status"] not in ("PENDING", "QUEUED"):
                self._finish(connection, job, "DONE")
                return None
            message_id = row["id"]
            # An open attempt means an earlier call may have reached the provider (D8).
            open_attempt = connection.execute(
                text(
                    "SELECT attempt_no FROM app.message_attempts"
                    " WHERE message_id = :id AND outcome IS NULL"
                ),
                {"id": message_id},
            ).scalar()
            if open_attempt is not None:
                self._close_attempt(connection, message_id, open_attempt, "UNKNOWN", "LEASE")
                self._set_status(connection, message_id, "UNKNOWN", "LEASE_EXPIRED")
                if campaign_id is not None:
                    dispatch.settle(connection, campaign_id)  # UNKNOWN keeps its reservation
                self._finish(connection, job, "DONE", "lease expired after an attempt")
                return None
            if row["mode"] != self._adapter.mode:
                self._end_unsent(connection, message_id, campaign_id, "SKIPPED", WRONG_MODE)
                self._finish(connection, job, "DONE")
                return None
            if campaign is not None and campaign["status"] != "RUNNING":
                # Paused, or cancelled before this job ran: a cancel's own job ends these.
                if campaign["status"] == "CANCELLED":
                    self._end_unsent(
                        connection, message_id, campaign_id, "CANCELLED", "CAMPAIGN_CANCELLED"
                    )
                self._finish(connection, job, "DONE")
                return None
            if campaign is None and row["account_status"] != "CONNECTED":
                self._set_status(
                    connection, message_id, "SKIPPED", f"ACCOUNT_{row['account_status']}"
                )
                self._finish(connection, job, "DONE")
                return None
            reply = campaign is None and replies.is_reply(row["payload"])
            # A reply checks consent for its own kind of message below (D35).
            if (
                campaign is None
                and not reply
                and not self._has_consent(connection, row["contact_id"])
            ):
                self._set_status(connection, message_id, "SKIPPED", "NO_CONSENT")
                self._finish(connection, job, "DONE")
                return None
            user_id = connection.execute(
                text(
                    "SELECT value FROM app.contact_identities WHERE contact_id = :contact"
                    " AND account_id = :account AND kind = 'PROVIDER_USER_ID'"
                    " ORDER BY last_seen_at DESC LIMIT 1"
                ),
                {"contact": row["contact_id"], "account": row["account_id"]},
            ).scalar()
            # An opt-out outlives the contact record; checked by keyed hash (ERD suppressions).
            if self._inbound.is_suppressed(connection, row["phone_e164"], user_id):
                self._end_unsent(connection, message_id, campaign_id, "SKIPPED", "SUPPRESSED")
                self._finish(connection, job, "DONE")
                return None
            if not (row["phone_e164"] or user_id):
                self._end_unsent(connection, message_id, campaign_id, "SKIPPED", "NO_RECIPIENT")
                self._finish(connection, job, "DONE")
                return None
            if reply:
                checked = replies.check(
                    connection, job.tenant_id, row, self._adapter.mode, self._clock()
                )
                if isinstance(checked, dispatch.Skip):
                    self._end_unsent(connection, message_id, None, "SKIPPED", checked.code)
                    self._finish(connection, job, "DONE")
                    return None
            if campaign is not None:
                verdict = dispatch.check(
                    connection, job.tenant_id, campaign, row, self._adapter.mode, self._clock()
                )
                if isinstance(verdict, dispatch.Defer):
                    raise Deferred(verdict.until)  # nothing written yet; rolled back
                if isinstance(verdict, dispatch.Skip):
                    self._end_unsent(connection, message_id, campaign_id, "SKIPPED", verdict.code)
                    self._finish(connection, job, "DONE")
                    return None
                if isinstance(verdict, dispatch.Hold):
                    self._finish(connection, job, "DONE")  # pending until resumed
                    return None
            attempt_no = int(
                connection.execute(
                    text(
                        "SELECT coalesce(max(attempt_no), 0) + 1 FROM app.message_attempts"
                        " WHERE message_id = :id"
                    ),
                    {"id": message_id},
                ).scalar_one()
            )
            connection.execute(
                text(
                    "INSERT INTO app.message_attempts (tenant_id, message_id, attempt_no)"
                    " VALUES (:tenant, :id, :no)"
                ),
                {"tenant": job.tenant_id, "id": message_id, "no": attempt_no},
            )
            connection.execute(
                text(
                    "UPDATE app.messages SET status = 'QUEUED', attempt_count = :no,"
                    " updated_at = now() WHERE id = :id"
                ),
                {"no": attempt_no, "id": message_id},
            )
            payload = row["payload"]
            recipient = Recipient(phone_e164=row["phone_e164"], user_id=user_id)
            message: OutboundMessage
            if payload.get("type") == "text":
                # An inbox reply in the window, or the Kapso sandbox test send (D25).
                message = TextMessage(str(message_id), recipient, str(payload.get("body", "")))
            else:
                message = TemplateMessage(
                    message_id=str(message_id),
                    recipient=recipient,
                    template_name=str(payload.get("template_name", "")),
                    language=str(payload.get("language", "")),
                    components=list(payload.get("components", [])),
                )
            account = Account(row["waba_id"], row["phone_number_id"], row["account_status"])
        return account, message, attempt_no, campaign_id

    @staticmethod
    def _has_consent(connection: Connection, contact_id: UUID) -> bool:
        """Absence of a grant denies; revoke wins on equal timestamps (ERD integrity rules)."""
        latest = connection.execute(
            text(
                "SELECT action FROM app.contact_consents WHERE contact_id = :id"
                " ORDER BY occurred_at DESC, (action = 'REVOKED') DESC, created_at DESC LIMIT 1"
            ),
            {"id": contact_id},
        ).scalar()
        return bool(latest == "GRANTED")

    @staticmethod
    def _close_attempt(
        connection: Connection, message_id: Any, attempt_no: int, outcome: str, code: str | None
    ) -> None:
        connection.execute(
            text(
                "UPDATE app.message_attempts SET outcome = :outcome, error_code = :code,"
                " finished_at = now(), updated_at = now()"
                " WHERE message_id = :id AND attempt_no = :no AND outcome IS NULL"
            ),
            {"outcome": outcome, "code": code, "id": message_id, "no": attempt_no},
        )

    @staticmethod
    def _set_status(
        connection: Connection,
        message_id: Any,
        status: str,
        code: str | None,
        queued_only: bool = False,
    ) -> None:
        """queued_only: after a provider call, where a webhook may have advanced the message."""
        guard = " AND status = 'QUEUED'" if queued_only else ""
        connection.execute(
            text(
                "UPDATE app.messages SET status = :status, last_error_code = :code,"  # noqa: S608
                f" updated_at = now() WHERE id = :id{guard}"
            ),
            {"status": status, "code": code, "id": message_id},
        )

    # Webhook events -----------------------------------------------------------------

    def _process_webhook(self, job: Job) -> None:
        with self._database.worker_transaction(job.tenant_id) as connection:
            row = _row(
                connection,
                "SELECT e.id, e.account_id, e.event_key, e.payload, e.processing_state"
                " FROM app.outbox_jobs j JOIN app.webhook_events e"
                " ON e.tenant_id = j.tenant_id AND e.id = j.webhook_event_id"
                " WHERE j.id = :id FOR UPDATE OF e",
                id=job.id,
            )
            if row is None or row["processing_state"] != "RECEIVED":
                self._finish(connection, job, "DONE")
                return
            outcome, error = "PROCESSED", None
            try:
                with connection.begin_nested():
                    self._inbound.apply(
                        connection,
                        job.tenant_id,
                        row["account_id"],
                        row["event_key"],
                        row["payload"],
                        self._clock(),
                    )
            except StatusNotMatched:
                if job.attempts < MAX_ATTEMPTS:
                    raise Retry("status for a message not recorded yet") from None
                outcome, error = "FAILED", "status for an unknown message"
            except (KeyError, TypeError, ValueError) as exc:
                outcome, error = "FAILED", f"malformed event: {type(exc).__name__}"
            connection.execute(
                text(
                    "UPDATE app.webhook_events SET processing_state = :state,"
                    " processed_at = now() WHERE id = :id"
                ),
                {"state": outcome, "id": row["id"]},
            )
            self._finish(connection, job, "DONE" if outcome == "PROCESSED" else "FAILED", error)


def main() -> None:  # pragma: no cover - process wiring, exercised by `make up`
    configure_logging()
    settings = get_settings()
    database = Database(build_engine(settings.database_url.get_secret_value()))
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    with httpx.Client(timeout=10, follow_redirects=False) as http:
        if settings.suppression_hash_key is None:
            raise SystemExit("SUPPRESSION_HASH_KEY is required. Run `make setup`.")
        worker = OutboxWorker(
            database,
            build_adapter(settings, http),
            suppression_key=settings.suppression_hash_key.get_secret_value().encode(),
            storage=build_storage(settings, http),
        )
        logger.info("outbox worker started", extra={"mode": settings.messaging_mode})
        while not stop.is_set():
            try:
                if worker.run_once() == 0:
                    stop.wait(1.0)
            except Exception:
                logger.exception("outbox poll failed")
                stop.wait(5.0)
    database.dispose()


if __name__ == "__main__":  # pragma: no cover
    main()
