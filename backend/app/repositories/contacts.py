"""Contact, group and consent persistence.

Every statement runs inside the caller's scoped transaction, so the policies from
migrations 0002 and 0003 limit it to the selected workspace and the caller's role. The
column lists are constants; only values are bound.
"""

import json
from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from app.core.consent import latest_first
from app.core.pagination import Position
from app.core.security import Principal
from app.db.session import Database
from app.repositories.workspaces import Row, SqlWorkspaceRepository, WorkspaceRepository

UNIQUE_VIOLATION = "23505"
FOREIGN_KEY_VIOLATION = "23503"

# consent_status is the reducer of app.core.consent applied to one contact.
_CONSENT_STATUS = (
    "coalesce((SELECT CASE WHEN e.action = 'REVOKED' THEN 'REVOKED' ELSE 'GRANTED' END"  # noqa: S608
    " FROM app.contact_consents e WHERE e.contact_id = c.id"
    f" ORDER BY {latest_first('e')} LIMIT 1), 'UNKNOWN')"
    " AS consent_status"
)
_CONTACT = (
    "c.id, c.full_name, c.phone_e164, c.external_reference, c.email, c.status,"
    " c.custom_attributes, c.tags, c.created_at, c.updated_at"
)
_GROUP = "id, name, description, created_at"
_CONSENT_EVENT = (
    "id, action, scope, source, evidence_ref, occurred_at, created_at AS recorded_at, created_at"
)
# Columns a caller may change, and the column each field is written to.
_EDITABLE = {
    "full_name": "full_name",
    "phone_number": "phone_e164",
    "external_reference": "external_reference",
    "email": "email",
    "status": "status",
    "custom_attributes": "custom_attributes",
    "tags": "tags",
}
# psycopg has no adapter for a Python dict, so a JSONB value travels as text and is cast.
_AS_JSON = frozenset({"custom_attributes"})


def _placeholder(field: str) -> str:
    return f"CAST(:{field} AS jsonb)" if field in _AS_JSON else f":{field}"


def _bound(values: dict[str, Any]) -> dict[str, Any]:
    return {
        field: json.dumps(value) if field in _AS_JSON else value for field, value in values.items()
    }


class DuplicateContact(Exception):
    """A contact with this phone number or external reference already exists here."""


class UnknownContact(Exception):
    """A referenced contact does not exist in this workspace."""


class DuplicateGroup(Exception):
    """A group with this name already exists here."""


class ContactFilters:
    """The query parameters of list_contacts, turned into one SQL fragment."""

    def __init__(
        self,
        q: str | None = None,
        tag: str | None = None,
        group_id: UUID | None = None,
        consent: str | None = None,
        status: str = "ACTIVE",
    ) -> None:
        self.q = q
        self.tag = tag
        self.group_id = group_id
        self.consent = consent
        self.status = status

    def inner(self) -> tuple[str, dict[str, Any]]:
        clauses = ["c.status = :status"]
        params: dict[str, Any] = {"status": self.status}
        if self.q:
            # Wildcards in the term are literal: a search for "%" finds a literal percent.
            escaped = self.q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            clauses.append(
                "(c.full_name ILIKE :term OR c.external_reference ILIKE :term"
                " OR c.phone_e164 LIKE :term)"
            )
            params["term"] = f"%{escaped}%"
        if self.tag:
            clauses.append(":tag = ANY(c.tags)")
            params["tag"] = self.tag
        if self.group_id is not None:
            clauses.append(
                "EXISTS (SELECT 1 FROM app.contact_group_members m"
                " WHERE m.contact_id = c.id AND m.group_id = :group_id)"
            )
            params["group_id"] = self.group_id
        return " AND ".join(clauses), params


class ContactRepository(Protocol):
    def list_contacts(
        self, filters: ContactFilters, after: Position | None, limit: int
    ) -> Sequence[Row]: ...
    def get_contact(self, contact_id: UUID) -> Row | None: ...
    def create_contact(self, tenant_id: UUID, values: dict[str, Any]) -> Row: ...
    def update_contact(
        self, contact_id: UUID, changes: dict[str, Any], expected: datetime
    ) -> Row | None: ...
    def archive_contact(self, contact_id: UUID) -> Row | None: ...
    def identities(self, contact_id: UUID) -> Sequence[Row]: ...
    def add_consent(
        self,
        tenant_id: UUID,
        contact_id: UUID,
        action: str,
        scope: str,
        source: str,
        evidence_ref: str | None,
        occurred_at: datetime,
    ) -> UUID: ...
    def list_consent(
        self, contact_id: UUID, scope: str | None, after: Position | None, limit: int
    ) -> Sequence[Row]: ...
    def suppress(self, tenant_id: UUID, identifier_hash: str, occurred_at: datetime) -> None: ...
    def list_groups(self, after: Position | None, limit: int) -> Sequence[Row]: ...
    def get_group(self, group_id: UUID) -> Row | None: ...
    def create_group(self, tenant_id: UUID, name: str, description: str | None) -> Row: ...
    def update_group(self, group_id: UUID, name: str, description: str | None) -> Row | None: ...
    def delete_group(self, group_id: UUID) -> bool: ...
    def replace_group_members(
        self, tenant_id: UUID, group_id: UUID, contact_ids: Sequence[UUID]
    ) -> None: ...


class SqlContactRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def _row(self, sql: str, **params: Any) -> Row | None:
        row = self._connection.execute(text(sql), params).mappings().first()
        return None if row is None else dict(row)

    def _rows(self, sql: str, **params: Any) -> Sequence[Row]:
        rows = self._connection.execute(text(sql), params).mappings()
        return [dict(row) for row in rows]

    # Contacts -----------------------------------------------------------------

    def list_contacts(
        self, filters: ContactFilters, after: Position | None, limit: int
    ) -> Sequence[Row]:
        where, params = filters.inner()
        outer = []
        if filters.consent:
            outer.append("consent_status = :consent")
            params["consent"] = filters.consent
        if after is not None:
            outer.append("(created_at, id) > (:after_at, :after_id)")
            params |= {"after_at": after[0], "after_id": after[1]}
        condition = f" WHERE {' AND '.join(outer)}" if outer else ""
        return self._rows(
            f"SELECT * FROM (SELECT {_CONTACT}, {_CONSENT_STATUS}"  # noqa: S608 - constants
            f" FROM app.contacts c WHERE {where}) AS page{condition}"
            " ORDER BY created_at, id LIMIT :limit",
            **params,
            limit=limit,
        )

    def get_contact(self, contact_id: UUID) -> Row | None:
        return self._row(
            f"SELECT {_CONTACT}, {_CONSENT_STATUS}"  # noqa: S608 - constant columns
            " FROM app.contacts c WHERE c.id = :id",
            id=contact_id,
        )

    def create_contact(self, tenant_id: UUID, values: dict[str, Any]) -> Row:
        columns = ["tenant_id", *(_EDITABLE[field] for field in values)]
        binds = [":tenant_id", *(_placeholder(field) for field in values)]
        # A savepoint keeps the request's transaction usable after a unique violation.
        try:
            with self._connection.begin_nested():
                created = self._row(
                    f"INSERT INTO app.contacts ({', '.join(columns)})"  # noqa: S608 - fixed names
                    f" VALUES ({', '.join(binds)}) RETURNING id",
                    tenant_id=tenant_id,
                    **_bound(values),
                )
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) == UNIQUE_VIOLATION:
                raise DuplicateContact from exc
            raise
        if created is None:
            raise RuntimeError("INSERT ... RETURNING produced no row")
        row = self.get_contact(UUID(str(created["id"])))
        if row is None:
            raise RuntimeError("the new contact is not readable in its own transaction")
        return row

    def update_contact(
        self, contact_id: UUID, changes: dict[str, Any], expected: datetime
    ) -> Row | None:
        """Writes only when the row still carries the revision the caller read."""
        assignments = [f"{_EDITABLE[field]} = {_placeholder(field)}" for field in changes]
        if "status" in changes:
            assignments.append(
                "archived_at = CASE WHEN :status = 'ARCHIVED' THEN now() ELSE NULL END"
            )
        try:
            with self._connection.begin_nested():
                changed = self._connection.execute(
                    text(
                        f"UPDATE app.contacts SET {', '.join(assignments)}, updated_at = now()"  # noqa: S608
                        " WHERE id = :id AND updated_at = :expected"
                    ),
                    {**_bound(changes), "id": contact_id, "expected": expected},
                ).rowcount
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) == UNIQUE_VIOLATION:
                raise DuplicateContact from exc
            raise
        return None if changed == 0 else self.get_contact(contact_id)

    def archive_contact(self, contact_id: UUID) -> Row | None:
        self._connection.execute(
            text(
                "UPDATE app.contacts SET status = 'ARCHIVED', archived_at = now(),"
                " updated_at = now() WHERE id = :id AND status <> 'ARCHIVED'"
            ),
            {"id": contact_id},
        )
        # Archiving again changes nothing and still answers with the contact; a contact
        # this caller cannot see reads back as None and becomes a 404.
        return self.get_contact(contact_id)

    def identities(self, contact_id: UUID) -> Sequence[Row]:
        return self._rows(
            "SELECT kind, value FROM app.contact_identities WHERE contact_id = :id",
            id=contact_id,
        )

    # Consent ------------------------------------------------------------------

    def add_consent(
        self,
        tenant_id: UUID,
        contact_id: UUID,
        action: str,
        scope: str,
        source: str,
        evidence_ref: str | None,
        occurred_at: datetime,
    ) -> UUID:
        row = self._row(
            "INSERT INTO app.contact_consents (tenant_id, contact_id, channel, scope, action,"
            " source, evidence_ref, occurred_at)"
            " VALUES (:tenant_id, :contact_id, 'WHATSAPP', :scope, :action, :source,"
            " :evidence_ref, :occurred_at) RETURNING id",
            tenant_id=tenant_id,
            contact_id=contact_id,
            scope=scope,
            action=action,
            source=source,
            evidence_ref=evidence_ref,
            occurred_at=occurred_at,
        )
        if row is None:
            raise RuntimeError("INSERT ... RETURNING produced no row")
        return UUID(str(row["id"]))

    def list_consent(
        self, contact_id: UUID, scope: str | None, after: Position | None, limit: int
    ) -> Sequence[Row]:
        clauses = ["contact_id = :id"]
        params: dict[str, Any] = {"id": contact_id}
        if scope is not None:
            # A revocation covers every purpose, so ALL belongs to each one's history.
            clauses.append("(scope = :scope OR scope = 'ALL')")
            params["scope"] = scope
        if after is not None:
            clauses.append("(created_at, id) < (:after_at, :after_id)")
            params |= {"after_at": after[0], "after_id": after[1]}
        return self._rows(
            f"SELECT {_CONSENT_EVENT} FROM app.contact_consents"  # noqa: S608 - constants
            f" WHERE {' AND '.join(clauses)} ORDER BY created_at DESC, id DESC LIMIT :limit",
            **params,
            limit=limit,
        )

    def suppress(self, tenant_id: UUID, identifier_hash: str, occurred_at: datetime) -> None:
        """Records an opt-out once. A repeat keeps the first one, which is the earlier date.

        ON CONFLICT would need a read policy on the table, and members have none: a
        suppression is a keyed hash that only the worker checks, at dispatch time. The
        duplicate is caught instead, inside a savepoint so the request can go on.
        """
        try:
            with self._connection.begin_nested():
                self._connection.execute(
                    text(
                        "INSERT INTO app.suppressions"
                        " (tenant_id, identifier_hash, reason, occurred_at)"
                        " VALUES (:tenant_id, :hash, 'OPT_OUT', :occurred_at)"
                    ),
                    {"tenant_id": tenant_id, "hash": identifier_hash, "occurred_at": occurred_at},
                )
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) != UNIQUE_VIOLATION:
                raise

    # Groups -------------------------------------------------------------------

    def list_groups(self, after: Position | None, limit: int) -> Sequence[Row]:
        where, params = "", {}
        if after is not None:
            where = " WHERE (created_at, id) > (:after_at, :after_id)"
            params = {"after_at": after[0], "after_id": after[1]}
        return self._rows(
            f"SELECT {_GROUP} FROM app.contact_groups{where}"  # noqa: S608 - constant columns
            " ORDER BY created_at, id LIMIT :limit",
            **params,
            limit=limit,
        )

    def get_group(self, group_id: UUID) -> Row | None:
        return self._row(
            f"SELECT {_GROUP} FROM app.contact_groups WHERE id = :id",  # noqa: S608
            id=group_id,
        )

    def create_group(self, tenant_id: UUID, name: str, description: str | None) -> Row:
        try:
            with self._connection.begin_nested():
                row = self._row(
                    "INSERT INTO app.contact_groups (tenant_id, name, description)"  # noqa: S608
                    " VALUES (:tenant_id, :name, :description)"
                    f" RETURNING {_GROUP}",
                    tenant_id=tenant_id,
                    name=name,
                    description=description,
                )
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) == UNIQUE_VIOLATION:
                raise DuplicateGroup from exc
            raise
        if row is None:
            raise RuntimeError("INSERT ... RETURNING produced no row")
        return row

    def update_group(self, group_id: UUID, name: str, description: str | None) -> Row | None:
        try:
            with self._connection.begin_nested():
                return self._row(
                    "UPDATE app.contact_groups SET name = :name,"  # noqa: S608 - constants
                    " description = :description, updated_at = now()"
                    f" WHERE id = :id RETURNING {_GROUP}",
                    id=group_id,
                    name=name,
                    description=description,
                )
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) == UNIQUE_VIOLATION:
                raise DuplicateGroup from exc
            raise

    def delete_group(self, group_id: UUID) -> bool:
        changed = self._connection.execute(
            text("DELETE FROM app.contact_groups WHERE id = :id"), {"id": group_id}
        ).rowcount
        return bool(changed)

    def replace_group_members(
        self, tenant_id: UUID, group_id: UUID, contact_ids: Sequence[UUID]
    ) -> None:
        ids = [str(contact_id) for contact_id in contact_ids]
        self._connection.execute(
            text(
                "DELETE FROM app.contact_group_members WHERE group_id = :group_id"
                " AND NOT (contact_id = ANY(CAST(:ids AS uuid[])))"
            ),
            {"group_id": group_id, "ids": ids},
        )
        if not ids:
            return
        try:
            with self._connection.begin_nested():
                self._connection.execute(
                    text(
                        "INSERT INTO app.contact_group_members (tenant_id, group_id, contact_id)"
                        " SELECT :tenant_id, :group_id, unnest(CAST(:ids AS uuid[]))"
                        " ON CONFLICT (tenant_id, group_id, contact_id) DO NOTHING"
                    ),
                    {"tenant_id": tenant_id, "group_id": group_id, "ids": ids},
                )
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) == FOREIGN_KEY_VIOLATION:
                raise UnknownContact from exc
            raise


class ContactUnitOfWork(Protocol):
    def begin(
        self, principal: Principal, tenant_id: UUID
    ) -> AbstractContextManager[tuple[WorkspaceRepository, ContactRepository]]: ...


class SqlContactUnitOfWork:
    """One transaction for membership, idempotency, audit and the contact itself."""

    def __init__(self, database: Database) -> None:
        self._database = database

    @contextmanager
    def begin(
        self, principal: Principal, tenant_id: UUID
    ) -> Iterator[tuple[WorkspaceRepository, ContactRepository]]:
        with self._database.transaction(principal, tenant_id) as connection:
            yield SqlWorkspaceRepository(connection, principal), SqlContactRepository(connection)
