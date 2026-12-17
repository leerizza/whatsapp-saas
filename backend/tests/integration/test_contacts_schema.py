"""Migration 0003 as the real app_api role: the Sprint 2 tables, their policies and the outbox.

Covers the database half of UAT-002 and UAT-031 for the contact, group, template and import
tables, and the parts of UAT-006 and UAT-035 that belong to the schema. Service behaviour
follows in the endpoint PRs; nothing here proves the API.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app.core.security import Principal
from app.db.session import Database
from app.schemas.workspaces import MemberInput
from app.services.workspaces import WorkspaceService
from tests.integration.conftest import Urls, World, alembic, person

DENIED = "42501"
FOREIGN_KEY = "23503"
UNIQUE = "23505"
CHECK = "23514"

NEW_TABLES = (
    "contact_groups",
    "contact_group_members",
    "templates",
    "template_versions",
    "import_jobs",
    "import_job_errors",
)
SHA = "f" * 64


def sqlstate(error: pytest.ExceptionInfo[DBAPIError]) -> str | None:
    return getattr(error.value.orig, "sqlstate", None)


@dataclass(frozen=True)
class Members:
    """One person per role in Ani's workspace, each having accepted their invitation."""

    admin: Principal
    operator: Principal
    viewer: Principal


@pytest.fixture
def members(service: WorkspaceService, world: World) -> Members:
    people = {}
    for role in ("ADMIN", "OPERATOR", "VIEWER"):
        member = person(role.lower())
        invitation = service.invite_member(
            world.ani,
            world.ani_tenant,
            MemberInput(email=member.email, role=role),
            f"schema-{role}-{uuid4().hex[:8]}",
        )
        service.profile(member)
        service.accept_invitation(member, invitation.id)
        people[role] = member
    return Members(people["ADMIN"], people["OPERATOR"], people["VIEWER"])


def scalar(connection: Connection, statement: str, **parameters: Any) -> Any:
    return connection.execute(text(statement), parameters).scalar_one()


def count(connection: Connection, table: str) -> int:
    total: int = scalar(connection, f"SELECT count(*) FROM app.{table}")  # noqa: S608
    return total


def add_contact(database: Database, actor: Principal, tenant_id: UUID, name: str) -> UUID:
    with database.transaction(actor, tenant_id) as connection:
        created: UUID = scalar(
            connection,
            "INSERT INTO app.contacts (tenant_id, full_name, phone_e164)"
            " VALUES (:tenant, :name, :phone) RETURNING id",
            tenant=tenant_id,
            name=name,
            phone=f"+6281{uuid4().int % 10**9:09d}",
        )
        return created


def add_group(database: Database, actor: Principal, tenant_id: UUID, name: str) -> UUID:
    with database.transaction(actor, tenant_id) as connection:
        created: UUID = scalar(
            connection,
            "INSERT INTO app.contact_groups (tenant_id, name) VALUES (:tenant, :name) RETURNING id",
            tenant=tenant_id,
            name=name,
        )
        return created


def add_account(database: Database, actor: Principal, tenant_id: UUID) -> UUID:
    with database.transaction(actor, tenant_id) as connection:
        created: UUID = scalar(
            connection,
            "INSERT INTO app.whatsapp_accounts"
            " (tenant_id, label, waba_id, phone_number_id, mode)"
            " VALUES (:tenant, 'Toko', 'waba-1', :phone, 'MOCK') RETURNING id",
            tenant=tenant_id,
            phone=f"pn-{uuid4().hex[:12]}",
        )
        return created


def add_template_version(
    database: Database, actor: Principal, tenant_id: UUID, account_id: UUID
) -> UUID:
    with database.transaction(actor, tenant_id) as connection:
        template = scalar(
            connection,
            "INSERT INTO app.templates (tenant_id, account_id, name, language)"
            " VALUES (:tenant, :account, :name, 'id') RETURNING id",
            tenant=tenant_id,
            account=account_id,
            name=f"pengingat_{uuid4().hex[:8]}",
        )
        version: UUID = scalar(
            connection,
            "INSERT INTO app.template_versions"
            " (tenant_id, template_id, version, components, category)"
            " VALUES (:tenant, :template, 1, CAST('[]' AS jsonb), 'UTILITY') RETURNING id",
            tenant=tenant_id,
            template=template,
        )
        return version


def add_import_job(database: Database, actor: Principal, tenant_id: UUID) -> UUID:
    with database.transaction(actor, tenant_id) as connection:
        created: UUID = scalar(
            connection,
            "INSERT INTO app.import_jobs (tenant_id, object_key, file_sha256, created_by)"
            " VALUES (:tenant, :key, :sha, :actor) RETURNING id",
            tenant=tenant_id,
            key=f"imports/{uuid4().hex}.csv",
            sha=SHA,
            actor=actor.user_id,
        )
        return created


def enqueue(column: str) -> str:
    """The insert an endpoint makes. The column name is a literal from this test."""
    return (
        f"INSERT INTO app.outbox_jobs (tenant_id, kind, {column}, dedup_key)"  # noqa: S608
        " VALUES (:tenant, :kind, :reference, :dedup)"
    )


@pytest.fixture
def unscoped(database: Database) -> Iterator[Connection]:
    with database.unscoped_transaction() as connection:
        yield connection


def test_no_context_sees_no_rows_in_the_new_tables(
    unscoped: Connection, database: Database, world: World
) -> None:
    account = add_account(database, world.ani, world.ani_tenant)
    add_template_version(database, world.ani, world.ani_tenant, account)
    add_group(database, world.ani, world.ani_tenant, "Pelanggan")
    add_import_job(database, world.ani, world.ani_tenant)
    for table in NEW_TABLES:
        assert count(unscoped, table) == 0, table


def test_groups_stay_inside_their_tenant(database: Database, world: World) -> None:
    group = add_group(database, world.ani, world.ani_tenant, "Pelanggan")
    with database.transaction(world.budi, world.budi_tenant) as connection:
        assert count(connection, "contact_groups") == 0
        assert (
            connection.execute(
                text("UPDATE app.contact_groups SET name = 'x' WHERE id = :id"), {"id": group}
            ).rowcount
            == 0
        )
    # The same name is free in another tenant, and taken again in this one.
    add_group(database, world.budi, world.budi_tenant, "Pelanggan")
    with pytest.raises(DBAPIError) as error:
        add_group(database, world.ani, world.ani_tenant, "Pelanggan")
    assert sqlstate(error) == UNIQUE


def test_group_writes_follow_roles(database: Database, world: World, members: Members) -> None:
    group = add_group(database, world.ani, world.ani_tenant, "Pelanggan")
    with database.transaction(members.admin, world.ani_tenant) as connection:
        assert (
            connection.execute(
                text("UPDATE app.contact_groups SET name = 'Langganan' WHERE id = :id"),
                {"id": group},
            ).rowcount
            == 1
        )
    with database.transaction(members.operator, world.ani_tenant) as connection:
        assert count(connection, "contact_groups") == 1
        assert (
            connection.execute(
                text("UPDATE app.contact_groups SET name = 'x' WHERE id = :id"), {"id": group}
            ).rowcount
            == 0
        )
        assert (
            connection.execute(
                text("DELETE FROM app.contact_groups WHERE id = :id"), {"id": group}
            ).rowcount
            == 0
        )
    with database.transaction(members.viewer, world.ani_tenant) as connection:
        assert count(connection, "contact_groups") == 0
        assert count(connection, "contacts") == 0
    with (
        pytest.raises(DBAPIError) as error,
        database.transaction(members.operator, world.ani_tenant) as connection,
    ):
        connection.execute(
            text("INSERT INTO app.contact_groups (tenant_id, name) VALUES (:tenant, 'Baru')"),
            {"tenant": world.ani_tenant},
        )
    assert sqlstate(error) == DENIED


def test_membership_cannot_point_at_another_tenants_contact(
    database: Database, world: World
) -> None:
    group = add_group(database, world.ani, world.ani_tenant, "Pelanggan")
    stranger = add_contact(database, world.budi, world.budi_tenant, "Orang Lain")
    with (
        pytest.raises(DBAPIError) as error,
        database.transaction(world.ani, world.ani_tenant) as connection,
    ):
        connection.execute(
            text(
                "INSERT INTO app.contact_group_members (tenant_id, group_id, contact_id)"
                " VALUES (:tenant, :group, :contact)"
            ),
            {"tenant": world.ani_tenant, "group": group, "contact": stranger},
        )
    assert sqlstate(error) == FOREIGN_KEY


def test_deleting_a_group_keeps_the_contacts(database: Database, world: World) -> None:
    group = add_group(database, world.ani, world.ani_tenant, "Pelanggan")
    contact = add_contact(database, world.ani, world.ani_tenant, "Siti")
    with database.transaction(world.ani, world.ani_tenant) as connection:
        connection.execute(
            text(
                "INSERT INTO app.contact_group_members (tenant_id, group_id, contact_id)"
                " VALUES (:tenant, :group, :contact)"
            ),
            {"tenant": world.ani_tenant, "group": group, "contact": contact},
        )
    with database.transaction(world.ani, world.ani_tenant) as connection:
        connection.execute(text("DELETE FROM app.contact_groups WHERE id = :id"), {"id": group})
    with database.transaction(world.ani, world.ani_tenant) as connection:
        assert count(connection, "contact_group_members") == 0
        assert (
            scalar(connection, "SELECT count(*) FROM app.contacts WHERE id = :id", id=contact) == 1
        )


def test_operator_records_an_opt_out_but_never_a_grant(
    database: Database, world: World, members: Members
) -> None:
    contact = add_contact(database, world.ani, world.ani_tenant, "Siti")
    with database.transaction(members.operator, world.ani_tenant) as connection:
        connection.execute(
            text(
                "INSERT INTO app.contact_consents"
                " (tenant_id, contact_id, channel, scope, action, source, occurred_at)"
                " VALUES (:tenant, :contact, 'WHATSAPP', 'ALL', 'REVOKED', 'inbox', now())"
            ),
            {"tenant": world.ani_tenant, "contact": contact},
        )
        connection.execute(
            text(
                "INSERT INTO app.suppressions (tenant_id, identifier_hash, reason, occurred_at)"
                " VALUES (:tenant, :hash, 'OPT_OUT', now())"
            ),
            {"tenant": world.ani_tenant, "hash": "a" * 64},
        )
    for statement, parameters in (
        (
            "INSERT INTO app.contact_consents"
            " (tenant_id, contact_id, channel, scope, action, source, occurred_at)"
            " VALUES (:tenant, :contact, 'WHATSAPP', 'APPOINTMENT', 'GRANTED', 'form', now())",
            {"tenant": world.ani_tenant, "contact": contact},
        ),
        (
            "INSERT INTO app.suppressions (tenant_id, identifier_hash, reason, occurred_at)"
            " VALUES (:tenant, :hash, 'MANUAL', now())",
            {"tenant": world.ani_tenant, "hash": "b" * 64},
        ),
    ):
        with (
            pytest.raises(DBAPIError) as error,
            database.transaction(members.operator, world.ani_tenant) as connection,
        ):
            connection.execute(text(statement), parameters)
        assert sqlstate(error) == DENIED
    # The admin may grant, and the stored guard still refuses a future date (UAT-035).
    with database.transaction(members.admin, world.ani_tenant) as connection:
        connection.execute(
            text(
                "INSERT INTO app.contact_consents"
                " (tenant_id, contact_id, channel, scope, action, source, occurred_at)"
                " VALUES (:tenant, :contact, 'WHATSAPP', 'APPOINTMENT', 'GRANTED', 'form', now())"
            ),
            {"tenant": world.ani_tenant, "contact": contact},
        )
    with (
        pytest.raises(DBAPIError) as error,
        database.transaction(members.admin, world.ani_tenant) as connection,
    ):
        connection.execute(
            text(
                "INSERT INTO app.contact_consents"
                " (tenant_id, contact_id, channel, scope, action, source, occurred_at)"
                " VALUES (:tenant, :contact, 'WHATSAPP', 'APPOINTMENT', 'GRANTED', 'form',"
                " now() + interval '2 days')"
            ),
            {"tenant": world.ani_tenant, "contact": contact},
        )
    assert sqlstate(error) == "AP002"


def test_imports_are_hidden_from_operators(
    database: Database, world: World, members: Members
) -> None:
    add_import_job(database, world.ani, world.ani_tenant)
    with database.transaction(members.admin, world.ani_tenant) as connection:
        assert count(connection, "import_jobs") == 1
    with database.transaction(members.operator, world.ani_tenant) as connection:
        assert count(connection, "import_jobs") == 0
    with (
        pytest.raises(DBAPIError) as error,
        database.transaction(members.operator, world.ani_tenant) as connection,
    ):
        connection.execute(
            text(
                "INSERT INTO app.import_jobs (tenant_id, object_key, file_sha256, created_by)"
                " VALUES (:tenant, 'imports/x.csv', :sha, :actor)"
            ),
            {"tenant": world.ani_tenant, "sha": SHA, "actor": members.operator.user_id},
        )
    assert sqlstate(error) == DENIED


def test_templates_follow_the_provider_naming_rules(database: Database, world: World) -> None:
    account = add_account(database, world.ani, world.ani_tenant)
    for name, language in (("Pengingat", "id"), ("pengingat", "Indonesian")):
        with (
            pytest.raises(DBAPIError) as error,
            database.transaction(world.ani, world.ani_tenant) as connection,
        ):
            connection.execute(
                text(
                    "INSERT INTO app.templates"
                    " (tenant_id, account_id, name, language)"
                    " VALUES (:tenant, :account, :name, :language)"
                ),
                {
                    "tenant": world.ani_tenant,
                    "account": account,
                    "name": name,
                    "language": language,
                },
            )
        assert sqlstate(error) == CHECK, name


def test_a_submitted_version_carries_the_provider_id(database: Database, world: World) -> None:
    account = add_account(database, world.ani, world.ani_tenant)
    version = add_template_version(database, world.ani, world.ani_tenant, account)
    with (
        pytest.raises(DBAPIError) as error,
        database.transaction(world.ani, world.ani_tenant) as connection,
    ):
        connection.execute(
            text("UPDATE app.template_versions SET status = 'PENDING' WHERE id = :id"),
            {"id": version},
        )
    assert sqlstate(error) == CHECK
    with database.transaction(world.ani, world.ani_tenant) as connection:
        assert (
            connection.execute(
                text(
                    "UPDATE app.template_versions"
                    " SET status = 'PENDING', provider_template_id = 'prov-1' WHERE id = :id"
                ),
                {"id": version},
            ).rowcount
            == 1
        )


def test_a_refused_version_needs_no_provider_id(database: Database, world: World) -> None:
    """A refusal is the provider's verdict on this wording and carries no ID (0004)."""
    account = add_account(database, world.ani, world.ani_tenant)
    version = add_template_version(database, world.ani, world.ani_tenant, account)
    with database.transaction(world.ani, world.ani_tenant) as connection:
        assert (
            connection.execute(
                text(
                    "UPDATE app.template_versions SET status = 'REJECTED',"
                    " provider_status_raw = 'MOCK: wording not allowed' WHERE id = :id"
                ),
                {"id": version},
            ).rowcount
            == 1
        )


def test_the_endpoints_may_rewrite_a_draft_and_record_a_sync(
    database: Database, world: World
) -> None:
    """The column grants 0004 widened: a draft's wording, and what a sync discovers."""
    account = add_account(database, world.ani, world.ani_tenant)
    version = add_template_version(database, world.ani, world.ani_tenant, account)
    with database.transaction(world.ani, world.ani_tenant) as connection:
        assert (
            connection.execute(
                text(
                    "UPDATE app.template_versions SET components = CAST('[]' AS jsonb),"
                    " updated_at = now() WHERE id = :id"
                ),
                {"id": version},
            ).rowcount
            == 1
        )
        template = scalar(
            connection,
            "SELECT template_id FROM app.template_versions WHERE id = :id",
            id=version,
        )
        connection.execute(
            text(
                "INSERT INTO app.template_versions (tenant_id, template_id, version, components,"
                " category, status, provider_template_id, provider_status_raw, synced_at)"
                " VALUES (:tenant, :template, 2, CAST('[]' AS jsonb), 'UTILITY', 'APPROVED',"
                " 'prov-1', 'APPROVED', now())"
            ),
            {"tenant": world.ani_tenant, "template": template},
        )


def test_the_outbox_accepts_the_new_kinds_with_their_own_reference(
    database: Database, world: World, members: Members
) -> None:
    account = add_account(database, world.ani, world.ani_tenant)
    version = add_template_version(database, world.ani, world.ani_tenant, account)
    job = add_import_job(database, world.ani, world.ani_tenant)
    with database.transaction(members.admin, world.ani_tenant) as connection:
        for kind, column, reference in (
            ("PREVIEW_IMPORT", "import_job_id", job),
            ("SUBMIT_TEMPLATE", "template_version_id", version),
            ("SYNC_TEMPLATES", "account_id", account),
        ):
            connection.execute(
                text(enqueue(column)),
                {
                    "tenant": world.ani_tenant,
                    "kind": kind,
                    "reference": reference,
                    "dedup": f"{kind}:{reference}",
                },
            )
        assert count(connection, "outbox_jobs") == 3
    # A kind without its reference, and a kind this sprint's endpoints may not enqueue.
    for kind, column, reference in (
        ("COMMIT_IMPORT", "account_id", account),
        ("SUBMIT_TEMPLATE", "import_job_id", job),
    ):
        with (
            pytest.raises(DBAPIError) as error,
            database.transaction(members.admin, world.ani_tenant) as connection,
        ):
            connection.execute(
                text(enqueue(column)),
                {
                    "tenant": world.ani_tenant,
                    "kind": kind,
                    "reference": reference,
                    "dedup": f"bad:{kind}",
                },
            )
        assert sqlstate(error) == CHECK, kind
    with (
        pytest.raises(DBAPIError) as error,
        database.transaction(members.admin, world.ani_tenant) as connection,
    ):
        connection.execute(
            text(
                "INSERT INTO app.outbox_jobs (tenant_id, kind, account_id, dedup_key)"
                " VALUES (:tenant, 'VALIDATE_ACCOUNT', :account, 'validate:1')"
            ),
            {"tenant": world.ani_tenant, "account": account},
        )
    assert sqlstate(error) == DENIED


def test_the_worker_reaches_import_and_template_rows_in_its_own_tenant(
    database: Database, world: World
) -> None:
    job = add_import_job(database, world.ani, world.ani_tenant)
    with database.worker_transaction(world.ani_tenant) as connection:
        assert (
            connection.execute(
                text(
                    "UPDATE app.import_jobs SET state = 'PROCESSING', updated_at = now()"
                    " WHERE id = :id"
                ),
                {"id": job},
            ).rowcount
            == 1
        )
        connection.execute(
            text(
                "INSERT INTO app.import_job_errors"
                " (tenant_id, job_id, row_number, field, error_code)"
                " VALUES (:tenant, :job, 2, 'phone_number', 'AMBIGUOUS_REGION')"
            ),
            {"tenant": world.ani_tenant, "job": job},
        )
    with database.worker_transaction(world.budi_tenant) as connection:
        assert count(connection, "import_jobs") == 0
        assert (
            connection.execute(
                text("UPDATE app.import_jobs SET state = 'FAILED' WHERE id = :id"), {"id": job}
            ).rowcount
            == 0
        )


def test_only_a_draft_can_be_waiting_for_the_provider(database: Database, world: World) -> None:
    account = add_account(database, world.ani, world.ani_tenant)
    version = add_template_version(database, world.ani, world.ani_tenant, account)
    for change in (
        "submission = 'SOMETHING'",
        "submission = 'SENDING', status = 'PENDING', provider_template_id = 'p'",
    ):
        with (
            pytest.raises(DBAPIError) as error,
            database.transaction(world.ani, world.ani_tenant) as connection,
        ):
            connection.execute(
                text(f"UPDATE app.template_versions SET {change} WHERE id = :id"),  # noqa: S608
                {"id": version},
            )
        assert sqlstate(error) == CHECK, change


def test_0005_keeps_the_category_in_both_directions(
    database: Database, world: World, urls: Urls, admin: psycopg.Connection
) -> None:
    account = add_account(database, world.ani, world.ani_tenant)
    version = add_template_version(database, world.ani, world.ani_tenant, account)
    admin.execute(
        "UPDATE app.template_versions SET category = 'MARKETING' WHERE id = %s", (version,)
    )
    database.dispose()
    alembic(urls, "downgrade", "0004")
    try:
        old = admin.execute(
            "SELECT t.category FROM app.templates t JOIN app.template_versions v"
            " ON v.template_id = t.id WHERE v.id = %s",
            (version,),
        ).fetchone()
    finally:
        alembic(urls, "upgrade", "head")
    new = admin.execute(
        "SELECT category, submission FROM app.template_versions WHERE id = %s", (version,)
    ).fetchone()
    assert (old, new) == (("MARKETING",), ("MARKETING", None))
