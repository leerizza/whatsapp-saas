"""Migration 0002 as the real app_api role: RLS, worker scope, webhook ingest and job claims.

Covers the database half of UAT-011 and UAT-012 (one stored event per duplicate, nothing
readable from quarantine) and of D8, D11 and D14. Service behaviour follows in later PRs.
"""

import hashlib
import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError

from app.core.security import Principal
from app.db.session import Database
from app.schemas.workspaces import MemberInput
from app.services.workspaces import WorkspaceService
from tests.integration.conftest import Urls, World, person

DENIED = "42501"
TENANT_TABLES = (
    "whatsapp_accounts",
    "contacts",
    "contact_identities",
    "contact_consents",
    "suppressions",
    "conversations",
    "messages",
    "message_attempts",
    "message_events",
    "webhook_events",
    "outbox_jobs",
)


def sqlstate(error: pytest.ExceptionInfo[DBAPIError]) -> str | None:
    return getattr(error.value.orig, "sqlstate", None)


def key(payload: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


@pytest.fixture
def engine(urls: Urls) -> Iterator[Engine]:
    instance = create_engine(urls.api)
    yield instance
    instance.dispose()


@contextmanager
def worker(engine: Engine, tenant_id: UUID) -> Iterator[Connection]:
    """The worker's context: no user, the tenant of its job and the worker marker."""
    with engine.begin() as connection:
        connection.execute(
            text(
                "SELECT set_config('app.tenant_id', :tenant, true),"
                " set_config('app.actor', 'worker', true)"
            ),
            {"tenant": str(tenant_id)},
        )
        yield connection


def connect(database: Database, owner: Principal, tenant_id: UUID, phone_number_id: str) -> UUID:
    with database.transaction(owner, tenant_id) as connection:
        return UUID(
            str(
                connection.execute(
                    text(
                        "INSERT INTO app.whatsapp_accounts"
                        " (tenant_id, label, waba_id, phone_number_id, mode)"
                        " VALUES (:tenant, 'Toko', 'waba-1', :phone, 'MOCK') RETURNING id"
                    ),
                    {"tenant": tenant_id, "phone": phone_number_id},
                ).scalar_one()
            )
        )


def ingest(engine: Engine, phone_number_id: str, payload: dict[str, Any]) -> str:
    """As the webhook endpoint does: no user and no tenant context."""
    with engine.begin() as connection:
        return str(
            connection.execute(
                text("SELECT app.ingest_webhook('MOCK', :phone, :key, CAST(:payload AS jsonb))"),
                {"phone": phone_number_id, "key": key(payload), "payload": json.dumps(payload)},
            ).scalar_one()
        )


def claim(engine: Engine, limit: int = 10, lease: int = 60) -> list[tuple[Any, ...]]:
    with engine.begin() as connection:
        rows = connection.execute(
            text("SELECT * FROM app.claim_outbox_jobs(:limit, :lease)"),
            {"limit": limit, "lease": lease},
        )
        return [tuple(row) for row in rows]


@pytest.fixture
def phone() -> str:
    return f"pn-{uuid4().hex[:12]}"


def test_unset_and_member_contexts_see_no_messaging_rows(
    engine: Engine, database: Database, world: World, phone: str
) -> None:
    account = connect(database, world.ani, world.ani_tenant, phone)
    assert ingest(engine, phone, {"entry": "one"}) == "STORED"
    with engine.connect() as connection:
        for table in TENANT_TABLES:
            assert connection.execute(text(f"SELECT count(*) FROM app.{table}")).scalar_one() == 0  # noqa: S608
    # The owner reads accounts and their own jobs, but not webhook payloads yet.
    with database.transaction(world.ani, world.ani_tenant) as connection:
        assert connection.execute(text("SELECT id FROM app.whatsapp_accounts")).scalars().all() == [
            account
        ]
        assert connection.execute(text("SELECT count(*) FROM app.webhook_events")).scalar_one() == 0
    with database.transaction(world.budi, world.ani_tenant) as connection:
        assert (
            connection.execute(text("SELECT count(*) FROM app.whatsapp_accounts")).scalar_one() == 0
        )


def test_account_access_follows_roles(
    database: Database, service: WorkspaceService, world: World, phone: str
) -> None:
    account = connect(database, world.ani, world.ani_tenant, phone)
    people = {}
    for role in ("ADMIN", "OPERATOR", "VIEWER"):
        member = person(role.lower())
        invitation = service.invite_member(
            world.ani, world.ani_tenant, MemberInput(email=member.email, role=role), f"key-{role}"
        )
        service.profile(member)
        service.accept_invitation(member, invitation.id)
        people[role] = member
    for role, member in people.items():
        with database.transaction(member, world.ani_tenant) as connection:
            seen = connection.execute(
                text("SELECT count(*) FROM app.whatsapp_accounts")
            ).scalar_one()
            assert seen == (0 if role == "VIEWER" else 1), role
            changed = connection.execute(
                text("UPDATE app.whatsapp_accounts SET label = 'x' WHERE id = :id"), {"id": account}
            ).rowcount
            assert changed == 0, role
        with (
            pytest.raises(DBAPIError) as error,
            database.transaction(member, world.ani_tenant) as connection,
        ):
            connection.execute(
                text(
                    "INSERT INTO app.whatsapp_accounts"
                    " (tenant_id, label, waba_id, phone_number_id, mode)"
                    " VALUES (:tenant, 'x', 'w', :phone, 'MOCK')"
                ),
                {"tenant": world.ani_tenant, "phone": f"{phone}-{role}"},
            )
        assert sqlstate(error) == DENIED


def test_phone_number_id_routes_to_one_tenant(database: Database, world: World, phone: str) -> None:
    connect(database, world.ani, world.ani_tenant, phone)
    with pytest.raises(DBAPIError) as error:
        connect(database, world.budi, world.budi_tenant, phone)
    assert sqlstate(error) == "23505"


def test_ingest_stores_once_and_quarantines_unknown_routes(
    engine: Engine, database: Database, world: World, admin: psycopg.Connection, phone: str
) -> None:
    connect(database, world.ani, world.ani_tenant, phone)
    payload = {"object": "whatsapp_business_account", "n": 1}
    assert ingest(engine, phone, payload) == "STORED"
    assert ingest(engine, phone, payload) == "DUPLICATE"
    assert ingest(engine, phone, {**payload, "n": 2}) == "STORED"
    assert ingest(engine, "pn-unknown", payload) == "QUARANTINED"

    events = admin.execute(
        "SELECT count(*) FROM app.webhook_events WHERE tenant_id = %s", (world.ani_tenant,)
    ).fetchone()
    jobs = admin.execute(
        "SELECT count(*) FROM app.outbox_jobs WHERE tenant_id = %s AND kind = 'PROCESS_WEBHOOK'",
        (world.ani_tenant,),
    ).fetchone()
    assert (events, jobs) == ((2,), (2,))
    with engine.connect() as connection:
        with pytest.raises(DBAPIError) as error:
            connection.execute(text("SELECT count(*) FROM app.webhook_quarantine"))
        assert sqlstate(error) == DENIED


def test_api_role_cannot_write_webhook_events_or_claim_others_work(
    engine: Engine, database: Database, world: World, phone: str
) -> None:
    account = connect(database, world.ani, world.ani_tenant, phone)
    with pytest.raises(DBAPIError) as error, database.transaction(world.ani, world.ani_tenant) as c:
        c.execute(
            text(
                "INSERT INTO app.webhook_events (tenant_id, account_id, event_key, payload)"
                " VALUES (:tenant, :account, :key, '{}')"
            ),
            {"tenant": world.ani_tenant, "account": account, "key": "0" * 64},
        )
    assert sqlstate(error) == DENIED
    # The owner may enqueue a validation job, nothing else.
    with pytest.raises(DBAPIError) as error, database.transaction(world.ani, world.ani_tenant) as c:
        c.execute(
            text(
                "INSERT INTO app.outbox_jobs (tenant_id, kind, message_id, dedup_key)"
                " VALUES (:tenant, 'SEND_MESSAGE', gen_random_uuid(), 'forged')"
            ),
            {"tenant": world.ani_tenant},
        )
    assert sqlstate(error) == DENIED
    with database.transaction(world.ani, world.ani_tenant) as c:
        c.execute(
            text(
                "INSERT INTO app.outbox_jobs (tenant_id, kind, account_id, dedup_key)"
                " VALUES (:tenant, 'VALIDATE_ACCOUNT', :account, :dedup)"
            ),
            {"tenant": world.ani_tenant, "account": account, "dedup": f"validate:{uuid4()}"},
        )


def test_worker_is_scoped_to_its_tenant(
    engine: Engine, database: Database, world: World, phone: str
) -> None:
    connect(database, world.ani, world.ani_tenant, phone)
    connect(database, world.budi, world.budi_tenant, f"{phone}-b")
    with worker(engine, world.ani_tenant) as connection:
        tenants = set(
            connection.execute(text("SELECT tenant_id FROM app.whatsapp_accounts")).scalars()
        )
        assert tenants == {world.ani_tenant}
        with pytest.raises(DBAPIError) as error:
            connection.execute(
                text("INSERT INTO app.contacts (tenant_id, full_name) VALUES (:tenant, 'x')"),
                {"tenant": world.budi_tenant},
            )
        assert sqlstate(error) == DENIED
    # Without the marker the same context is a member-less request and sees nothing.
    with engine.begin() as connection:
        connection.execute(
            text("SELECT set_config('app.tenant_id', :tenant, true)"),
            {"tenant": str(world.ani_tenant)},
        )
        assert (
            connection.execute(text("SELECT count(*) FROM app.whatsapp_accounts")).scalar_one() == 0
        )


def test_claims_never_overlap_and_expired_leases_return(
    engine: Engine, database: Database, world: World, admin: psycopg.Connection, phone: str
) -> None:
    connect(database, world.ani, world.ani_tenant, phone)
    for n in range(20):
        assert ingest(engine, phone, {"claim": n}) == "STORED"
    claimed: list[list[tuple[Any, ...]]] = []
    barrier = threading.Barrier(4)

    def run() -> None:
        barrier.wait()
        claimed.append(claim(engine, limit=10))

    threads = [threading.Thread(target=run) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    ids = [row[0] for batch in claimed for row in batch]
    assert len(ids) == len(set(ids)), "a job was leased twice"
    # The database is shared by the whole run, so other tests' jobs may be claimed too.
    mine = {
        row[0]
        for row in admin.execute(
            "SELECT id FROM app.outbox_jobs WHERE tenant_id = %s", (world.ani_tenant,)
        ).fetchall()
    }
    assert len(mine) == 20
    assert mine <= set(ids)
    assert not mine & {row[0] for row in claim(engine, limit=100)}, "a live lease was reclaimed"

    job = next(iter(mine))
    admin.execute(
        "UPDATE app.outbox_jobs SET lease_until = now() - interval '1 second' WHERE id = %s", (job,)
    )
    again = [row for row in claim(engine, limit=100) if row[0] == job]
    assert again and again[0][3] == 2  # second attempt; a send would now be marked UNKNOWN

    with engine.begin() as connection, pytest.raises(DBAPIError):
        connection.execute(text("SELECT * FROM app.claim_outbox_jobs(0, 60)"))


def test_consent_ledger_is_append_only_and_not_future_dated(
    engine: Engine, database: Database, world: World, phone: str
) -> None:
    connect(database, world.ani, world.ani_tenant, phone)
    with worker(engine, world.ani_tenant) as connection:
        contact = connection.execute(
            text(
                "INSERT INTO app.contacts (tenant_id, full_name)"
                " VALUES (:t, 'Sintetis') RETURNING id"
            ),
            {"t": world.ani_tenant},
        ).scalar_one()
        consent = connection.execute(
            text(
                "INSERT INTO app.contact_consents"
                " (tenant_id, contact_id, channel, scope, action, source, occurred_at)"
                " VALUES (:t, :c, 'WHATSAPP', 'ALL', 'REVOKED', 'INBOUND_OPT_OUT', now())"
                " RETURNING id"
            ),
            {"t": world.ani_tenant, "c": contact},
        ).scalar_one()
    with pytest.raises(DBAPIError) as error, worker(engine, world.ani_tenant) as connection:
        connection.execute(
            text("UPDATE app.contact_consents SET action = 'GRANTED' WHERE id = :id"),
            {"id": consent},
        )
    assert sqlstate(error) == DENIED
    future = datetime.now(UTC) + timedelta(days=1)
    with pytest.raises(DBAPIError) as error, worker(engine, world.ani_tenant) as connection:
        connection.execute(
            text(
                "INSERT INTO app.contact_consents"
                " (tenant_id, contact_id, channel, scope, action, source, occurred_at)"
                " VALUES (:t, :c, 'WHATSAPP', 'CUSTOMER_CARE', 'GRANTED', 'test', :at)"
            ),
            {"t": world.ani_tenant, "c": contact, "at": future},
        )
    assert sqlstate(error) == "AP002"
