"""The outbox worker against PostgreSQL with the MOCK adapter (D8, D9, TDD 6).

Covers account validation (UAT-010a persisted), fresh checks before a send, the attempt
committed before each call, UNKNOWN without resend after a crash, retries with backoff,
fencing of expired leases, and one send per message under parallel workers.
"""

import threading
from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from sqlalchemy import text

from app.core.security import Principal
from app.db.session import Database
from app.integrations.whatsapp.base import Account, SendResult, TemplateMessage
from app.integrations.whatsapp.mock import MockAdapter, MockScenario
from app.workers.outbox import MAX_ATTEMPTS, OutboxWorker
from tests.integration.conftest import World


class CountingAdapter(MockAdapter):
    """The mock adapter, optionally failing like a crash in the middle of a call."""

    def __init__(self, scenario: MockScenario | None = None, crash: bool = False) -> None:
        super().__init__(scenario or MockScenario())
        self.crash = crash
        self.validated: list[str] = []

    def validate_account(self, account: Account) -> Any:
        self.validated.append(account.phone_number_id)
        return super().validate_account(account)

    def send_template(self, account: Account, message: TemplateMessage) -> SendResult:
        result = super().send_template(account, message)
        if self.crash:
            raise RuntimeError("worker died after the request left")
        return result


def drain(worker: OutboxWorker) -> None:
    """Processes every due job. The database is shared, so other tests' jobs run too."""
    while worker.run_once(100):
        pass


def sql(database: Database, tenant: UUID, statement: str, **params: Any) -> Any:
    with database.worker_transaction(tenant) as connection:
        result = connection.execute(text(statement), params)
        return result.scalar() if result.returns_rows else None


def account(database: Database, owner: Principal, tenant: UUID, status: str = "CONNECTED") -> UUID:
    phone = f"pn-{uuid4().hex[:12]}"
    with database.transaction(owner, tenant) as connection:
        account_id = connection.execute(
            text(
                "INSERT INTO app.whatsapp_accounts"
                " (tenant_id, label, waba_id, phone_number_id, mode)"
                " VALUES (:t, 'Toko', 'waba-1', :p, 'MOCK') RETURNING id"
            ),
            {"t": tenant, "p": phone},
        ).scalar_one()
        connection.execute(
            text("UPDATE app.whatsapp_accounts SET status = :s WHERE id = :id"),
            {"s": status, "id": account_id},
        )
    return UUID(str(account_id))


def message(
    database: Database,
    tenant: UUID,
    account_id: UUID,
    *,
    phone: str | None = None,
    consent: str | None = "GRANTED",
) -> UUID:
    """A synthetic contact, its consent and one outbound template message with its job."""
    phone = phone or f"+62812{uuid4().int % 10**7:07d}"
    with database.worker_transaction(tenant) as connection:
        contact = connection.execute(
            text(
                "INSERT INTO app.contacts (tenant_id, full_name, phone_e164)"
                " VALUES (:t, 'Sintetis', :p) RETURNING id"
            ),
            {"t": tenant, "p": phone},
        ).scalar_one()
        if consent:
            connection.execute(
                text(
                    "INSERT INTO app.contact_consents"
                    " (tenant_id, contact_id, channel, scope, action, source, occurred_at)"
                    " VALUES (:t, :c, 'WHATSAPP', 'ALL', :a, 'test', now() - interval '1 hour')"
                ),
                {"t": tenant, "c": contact, "a": consent},
            )
        message_id = connection.execute(
            text(
                "INSERT INTO app.messages (tenant_id, account_id, contact_id, direction, status,"
                " payload) VALUES (:t, :a, :c, 'OUTBOUND', 'PENDING',"
                ' \'{"template_name": "pengingat", "language": "id"}\') RETURNING id'
            ),
            {"t": tenant, "a": account_id, "c": contact},
        ).scalar_one()
        connection.execute(
            text(
                "INSERT INTO app.outbox_jobs (tenant_id, kind, message_id, dedup_key)"
                " VALUES (:t, 'SEND_MESSAGE', :m, :d)"
            ),
            {"t": tenant, "m": message_id, "d": f"send:{message_id}"},
        )
    return UUID(str(message_id))


def state(admin: psycopg.Connection, message_id: UUID) -> tuple[Any, ...]:
    row = admin.execute(
        "SELECT m.status, m.provider_message_id IS NOT NULL, m.last_error_code,"
        " (SELECT array_agg(outcome ORDER BY attempt_no) FROM app.message_attempts a"
        "  WHERE a.message_id = m.id),"
        " j.state FROM app.messages m JOIN app.outbox_jobs j ON j.message_id = m.id"
        " WHERE m.id = %s",
        (message_id,),
    ).fetchone()
    assert row is not None
    return tuple(row)


@pytest.fixture
def adapter() -> CountingAdapter:
    return CountingAdapter()


@pytest.fixture
def worker(database: Database, adapter: CountingAdapter) -> Iterator[OutboxWorker]:
    yield OutboxWorker(database, adapter, jitter=lambda _: 0.0)


def test_validation_connects_or_restricts_the_account(
    database: Database, world: World, admin: psycopg.Connection
) -> None:
    ok = account(database, world.ani, world.ani_tenant, status="PENDING")
    restricted = account(database, world.ani, world.ani_tenant, status="PENDING")
    restricted_phone = admin.execute(
        "SELECT phone_number_id FROM app.whatsapp_accounts WHERE id = %s", (restricted,)
    ).fetchone()
    assert restricted_phone is not None
    adapter = CountingAdapter(MockScenario(account_status={restricted_phone[0]: "RESTRICTED"}))
    for account_id in (ok, restricted):
        sql(
            database,
            world.ani_tenant,
            "INSERT INTO app.outbox_jobs (tenant_id, kind, account_id, dedup_key)"
            " VALUES (:t, 'VALIDATE_ACCOUNT', :a, :d)",
            t=world.ani_tenant,
            a=account_id,
            d=f"validate:{account_id}",
        )
    drain(OutboxWorker(database, adapter, jitter=lambda _: 0.0))
    rows: dict[UUID, str] = dict(
        admin.execute(
            "SELECT id, status FROM app.whatsapp_accounts WHERE id IN (%s, %s)", (ok, restricted)
        ).fetchall()
    )
    assert (rows[ok], rows[restricted]) == ("CONNECTED", "RESTRICTED")

    # UAT-010a: a restricted account stops dispatch before the adapter is reached.
    blocked = message(database, world.ani_tenant, restricted)
    drain(OutboxWorker(database, adapter, jitter=lambda _: 0.0))
    assert state(admin, blocked) == ("SKIPPED", False, "ACCOUNT_RESTRICTED", None, "DONE")
    assert adapter.sent == []


def test_a_disconnected_account_is_not_validated(
    database: Database,
    world: World,
    worker: OutboxWorker,
    adapter: CountingAdapter,
    admin: psycopg.Connection,
) -> None:
    gone = account(database, world.ani, world.ani_tenant, status="DISCONNECTED")
    sql(
        database,
        world.ani_tenant,
        "INSERT INTO app.outbox_jobs (tenant_id, kind, account_id, dedup_key)"
        " VALUES (:t, 'VALIDATE_ACCOUNT', :a, 'validate-gone')",
        t=world.ani_tenant,
        a=gone,
    )
    drain(worker)
    row = admin.execute(
        "SELECT a.phone_number_id, a.status, j.state FROM app.whatsapp_accounts a"
        " JOIN app.outbox_jobs j ON j.account_id = a.id WHERE a.id = %s",
        (gone,),
    ).fetchone()
    assert row is not None
    assert row[0] not in adapter.validated
    assert row[1:] == ("DISCONNECTED", "DONE")


def test_send_commits_the_attempt_and_records_acceptance(
    database: Database, world: World, worker: OutboxWorker, admin: psycopg.Connection
) -> None:
    sent = message(database, world.ani_tenant, account(database, world.ani, world.ani_tenant))
    drain(worker)
    assert state(admin, sent) == ("ACCEPTED", True, None, ["ACCEPTED"], "DONE")


@pytest.mark.parametrize(("consent", "reason"), [(None, "NO_CONSENT"), ("REVOKED", "NO_CONSENT")])
def test_no_send_without_a_standing_grant(
    database: Database,
    world: World,
    worker: OutboxWorker,
    adapter: CountingAdapter,
    admin: psycopg.Connection,
    consent: str | None,
    reason: str,
) -> None:
    held = message(
        database,
        world.ani_tenant,
        account(database, world.ani, world.ani_tenant),
        consent=consent,
    )
    drain(worker)
    assert state(admin, held) == ("SKIPPED", False, reason, None, "DONE")
    assert all(item.message_id != str(held) for item in adapter.sent)


def test_revoke_wins_on_an_equal_timestamp(
    database: Database, world: World, worker: OutboxWorker, admin: psycopg.Connection
) -> None:
    held = message(database, world.ani_tenant, account(database, world.ani, world.ani_tenant))
    sql(
        database,
        world.ani_tenant,
        "INSERT INTO app.contact_consents (tenant_id, contact_id, channel, scope, action, source,"
        " occurred_at) SELECT tenant_id, contact_id, 'WHATSAPP', 'ALL', 'REVOKED', 'test',"
        " now() - interval '1 hour' FROM app.messages WHERE id = :m",
        m=held,
    )
    # The grant was also dated "1 hour ago" in the same statement time, so they tie.
    admin.execute(
        "UPDATE app.contact_consents SET occurred_at = '2026-01-01T00:00:00Z'"
        " WHERE contact_id = (SELECT contact_id FROM app.messages WHERE id = %s)",
        (held,),
    )
    drain(worker)
    assert state(admin, held)[0] == "SKIPPED"


def test_crash_after_the_call_ends_unknown_without_a_second_send(
    database: Database, world: World, admin: psycopg.Connection
) -> None:
    target = message(database, world.ani_tenant, account(database, world.ani, world.ani_tenant))
    crashing = CountingAdapter(crash=True)
    drain(OutboxWorker(database, crashing, jitter=lambda _: 0.0))
    assert state(admin, target)[3] == [None]  # the attempt stays open
    # The job is retried later; make it due now, as time passing would.
    admin.execute(
        "UPDATE app.outbox_jobs SET available_at = now() WHERE message_id = %s", (target,)
    )
    healthy = CountingAdapter()
    drain(OutboxWorker(database, healthy, jitter=lambda _: 0.0))
    assert state(admin, target) == ("UNKNOWN", False, "LEASE_EXPIRED", ["UNKNOWN"], "DONE")
    # Other tests' due jobs may run here too, so look only at this message.
    assert [m.message_id for m in crashing.sent].count(str(target)) == 1
    assert str(target) not in [m.message_id for m in healthy.sent]


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        ("REJECT", ("FAILED", False, "MOCK", ["REJECTED"], "DONE")),
        ("TIMEOUT", ("UNKNOWN", False, "UNKNOWN", ["UNKNOWN"], "DONE")),
    ],
)
def test_rejection_and_timeout_are_final(
    database: Database,
    world: World,
    admin: psycopg.Connection,
    outcome: Any,
    expected: tuple[Any, ...],
) -> None:
    phone = f"+62813{uuid4().int % 10**7:07d}"
    target = message(
        database, world.ani_tenant, account(database, world.ani, world.ani_tenant), phone=phone
    )
    adapter = CountingAdapter(MockScenario(outcomes={phone: outcome}))
    drain(OutboxWorker(database, adapter, jitter=lambda _: 0.0))
    assert state(admin, target) == expected


def test_rate_limit_backs_off_then_gives_up(
    database: Database, world: World, admin: psycopg.Connection
) -> None:
    phone = f"+62814{uuid4().int % 10**7:07d}"
    target = message(
        database, world.ani_tenant, account(database, world.ani, world.ani_tenant), phone=phone
    )
    adapter = CountingAdapter(MockScenario(outcomes={phone: "RATE_LIMIT"}))
    worker = OutboxWorker(database, adapter, jitter=lambda _: 0.0)
    drain(worker)
    assert state(admin, target) == ("PENDING", False, "429", ["REJECTED"], "PENDING")
    delay = admin.execute(
        "SELECT available_at - now() > interval '5 seconds' FROM app.outbox_jobs"
        " WHERE message_id = %s",
        (target,),
    ).fetchone()
    assert delay == (True,)
    # Jump to the last allowed attempt: it must end the message as FAILED, not retry again.
    admin.execute(
        "UPDATE app.outbox_jobs SET available_at = now(), attempts = %s WHERE message_id = %s",
        (MAX_ATTEMPTS - 1, target),
    )
    drain(worker)
    assert state(admin, target) == ("FAILED", False, "429", ["REJECTED", "REJECTED"], "DONE")


def test_an_expired_lease_cannot_finish_the_job(
    database: Database, world: World, admin: psycopg.Connection
) -> None:
    message(database, world.ani_tenant, account(database, world.ani, world.ani_tenant))
    first = OutboxWorker(database, CountingAdapter(), jitter=lambda _: 0.0)
    jobs = [job for job in first.claim(100) if job.tenant_id == world.ani_tenant]
    (stale,) = [job for job in jobs if job.kind == "SEND_MESSAGE"]
    admin.execute(
        "UPDATE app.outbox_jobs SET lease_until = now() - interval '1 second' WHERE id = %s",
        (stale.id,),
    )
    second = OutboxWorker(database, CountingAdapter(), jitter=lambda _: 0.0)
    assert any(job.id == stale.id for job in second.claim(100))
    with database.worker_transaction(world.ani_tenant) as connection:
        assert not OutboxWorker._finish(connection, stale, "DONE")
    job_state = admin.execute(
        "SELECT state, attempts FROM app.outbox_jobs WHERE id = %s", (stale.id,)
    ).fetchone()
    assert job_state == ("LEASED", 2)


def test_parallel_workers_send_each_message_once(
    database: Database, world: World, admin: psycopg.Connection
) -> None:
    account_id = account(database, world.ani, world.ani_tenant)
    targets = {message(database, world.ani_tenant, account_id) for _ in range(30)}
    adapters = [CountingAdapter() for _ in range(3)]
    barrier = threading.Barrier(len(adapters))

    def run(adapter: CountingAdapter) -> None:
        barrier.wait()
        drain(OutboxWorker(database, adapter, jitter=lambda _: 0.0))

    threads = [threading.Thread(target=run, args=(adapter,)) for adapter in adapters]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    sent = [item.message_id for adapter in adapters for item in adapter.sent]
    mine = [item for item in sent if UUID(item) in targets]
    assert sorted(mine) == sorted(str(target) for target in targets)
    statuses = {state(admin, target)[0] for target in targets}
    assert statuses == {"ACCEPTED"}


def test_unhandled_kinds_fail_visibly(
    database: Database, world: World, worker: OutboxWorker, admin: psycopg.Connection
) -> None:
    account_id = account(database, world.ani, world.ani_tenant)
    phone = admin.execute(
        "SELECT phone_number_id FROM app.whatsapp_accounts WHERE id = %s", (account_id,)
    ).fetchone()
    assert phone is not None
    with database.unscoped_transaction() as connection:
        stored = connection.execute(
            text("SELECT app.ingest_webhook('MOCK', :p, :k, '{}')"),
            {"p": phone[0], "k": uuid4().hex * 2},
        ).scalar()
    assert stored == "STORED"
    drain(worker)
    row = admin.execute(
        "SELECT state, last_error FROM app.outbox_jobs WHERE tenant_id = %s"
        " AND kind = 'PROCESS_WEBHOOK'",
        (world.ani_tenant,),
    ).fetchone()
    assert row == ("FAILED", "no handler for PROCESS_WEBHOOK")
