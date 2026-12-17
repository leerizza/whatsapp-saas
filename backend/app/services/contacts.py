"""Contact, group and consent rules (FR-04).

- Reads are open to owner, admin and operator; writes to owner and admin. An operator may
  record an opt-out, which is what the contract allows them, and nothing else.
- Consent is an append-only ledger. A grant names one purpose and carries evidence; a
  revocation always covers every purpose. A time in the future is refused here and again
  by the database trigger from migration 0002.
- An opt-out also writes keyed-hash suppressions, so it outlives the contact row. Without
  the server key nothing is recorded at all, rather than a revocation that dispatch cannot
  see (D16).
- An edit must carry the revision it read, so two people cannot overwrite each other.
"""

import hashlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from app.core.errors import ApiError, not_found
from app.core.pagination import decode_cursor
from app.core.security import Principal
from app.core.suppression import IdentifierKind, identifier_hash
from app.repositories.contacts import (
    ContactFilters,
    ContactRepository,
    ContactUnitOfWork,
    DuplicateContact,
    DuplicateGroup,
    UnknownContact,
)
from app.repositories.workspaces import Row, WorkspaceRepository
from app.schemas.accounts import Ack
from app.schemas.contacts import (
    ConsentEvent,
    ConsentInput,
    Contact,
    ContactInput,
    ContactUpdate,
    Group,
    GroupInput,
    GroupMembers,
    OptOutInput,
)
from app.schemas.workspaces import Page, Role
from app.services.idempotency import claim, remember
from app.services.workspaces import (
    IDEMPOTENCY_LIFETIME,
    WorkspaceService,
    _page,
    request_hash,
)

READERS: frozenset[Role] = frozenset({"OWNER", "ADMIN", "OPERATOR"})
MANAGERS: frozenset[Role] = frozenset({"OWNER", "ADMIN"})
# Recording an opt-out is allowed for an operator; reading the history is not.
OPT_OUT_ROLES = READERS
HISTORY_ROLES = MANAGERS


def _contact(row: Row) -> Contact:
    return Contact(
        id=row["id"],
        full_name=row["full_name"],
        phone_number=row["phone_e164"],
        external_reference=row["external_reference"],
        email=row["email"],
        status=row["status"],
        custom_attributes=row["custom_attributes"],
        tags=list(row["tags"]),
        consent_status=row["consent_status"],
        updated_at=row["updated_at"],
    )


def _group(row: Row) -> Group:
    return Group(id=row["id"], name=row["name"], description=row["description"])


def _event(row: Row) -> ConsentEvent:
    return ConsentEvent(**{name: row[name] for name in ConsentEvent.model_fields})


def revision(row: Row) -> str:
    """An opaque ETag for the contact as it is now. The timestamp is never exposed."""
    digest = hashlib.sha256(f"{row['id']}:{row['updated_at'].isoformat()}".encode()).hexdigest()
    return f'"{digest[:32]}"'


def _expected_revision(if_match: str) -> str:
    """A weak validator is accepted as the same revision; a wildcard is not a revision."""
    given = if_match.strip()
    if given.startswith("W/"):
        given = given[2:].strip()
    if not given or given == "*":
        raise ApiError(
            422, "VALIDATION_ERROR", "If-Match must carry the ETag from a read of this contact."
        )
    return given


def _stale() -> ApiError:
    return ApiError(
        409, "STALE_REVISION", "The contact changed since you read it. Read it again and retry."
    )


# The same allowance as the trigger reject_future_consent (0002).
CLOCK_SKEW = timedelta(minutes=1)


class ContactService:
    def __init__(
        self,
        uow: ContactUnitOfWork,
        suppression_key: bytes | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow = uow
        self._suppression_key = suppression_key
        self._clock = clock

    @contextmanager
    def _authorized(
        self, principal: Principal, tenant_id: UUID, roles: frozenset[Role]
    ) -> Iterator[tuple[WorkspaceRepository, ContactRepository]]:
        with self._uow.begin(principal, tenant_id) as (workspace, contacts):
            WorkspaceService._require(workspace, tenant_id, roles)
            yield workspace, contacts

    def _deadline(self) -> datetime:
        return self._clock() + IDEMPOTENCY_LIFETIME

    def _not_in_the_future(self, occurred_at: datetime) -> datetime:
        """The database refuses this too; here it becomes a clear validation error. A device
        clock slightly ahead of ours means now: it must not stop an opt-out."""
        now = self._clock()
        if occurred_at > now + CLOCK_SKEW:
            raise ApiError(422, "VALIDATION_ERROR", "occurred_at cannot be in the future.")
        return min(occurred_at, now)

    # Contacts -----------------------------------------------------------------

    def list_contacts(
        self,
        principal: Principal,
        tenant_id: UUID,
        filters: ContactFilters,
        cursor: str | None,
        limit: int,
    ) -> Page[Contact]:
        after = decode_cursor(cursor)
        with self._authorized(principal, tenant_id, READERS) as (_, contacts):
            return _page(contacts.list_contacts(filters, after, limit + 1), limit, _contact)

    def get_contact(
        self, principal: Principal, tenant_id: UUID, contact_id: UUID
    ) -> tuple[Contact, str]:
        with self._authorized(principal, tenant_id, READERS) as (_, contacts):
            row = contacts.get_contact(contact_id)
            if row is None:
                raise not_found()
            return _contact(row), revision(row)

    def create_contact(
        self, principal: Principal, tenant_id: UUID, data: ContactInput, key: str
    ) -> Contact:
        operation = "create_contact"
        payload = data.model_dump(mode="json")
        digest = request_hash(payload)
        with self._authorized(principal, tenant_id, MANAGERS) as (workspace, contacts):
            earlier = claim(workspace, tenant_id, operation, key, digest, self._deadline())
            if earlier is not None:
                return Contact.model_validate(earlier)
            try:
                row = contacts.create_contact(tenant_id, data.model_dump())
            except DuplicateContact as exc:
                raise ApiError(
                    409,
                    "CONTACT_EXISTS",
                    "A contact with this phone number or reference already exists.",
                ) from exc
            contact = _contact(row)
            # Creating a contact is not consent (SECURITY); no consent row is written.
            workspace.audit(tenant_id, "contact.created", "contact", contact.id, {})
            remember(workspace, tenant_id, operation, key, contact.model_dump(mode="json"))
            return contact

    def update_contact(
        self,
        principal: Principal,
        tenant_id: UUID,
        contact_id: UUID,
        data: ContactUpdate,
        if_match: str,
    ) -> tuple[Contact, str]:
        expected = _expected_revision(if_match)
        changes: dict[str, Any] = data.model_dump(include=data.model_fields_set)
        with self._authorized(principal, tenant_id, MANAGERS) as (workspace, contacts):
            current = contacts.get_contact(contact_id)
            if current is None:
                raise not_found()
            if revision(current) != expected:
                raise _stale()
            try:
                row = contacts.update_contact(contact_id, changes, current["updated_at"])
            except DuplicateContact as exc:
                raise ApiError(
                    409,
                    "CONTACT_EXISTS",
                    "A contact with this phone number or reference already exists.",
                ) from exc
            if row is None:
                # The row moved between the read and the write.
                raise _stale()
            contact = _contact(row)
            workspace.audit(
                tenant_id, "contact.updated", "contact", contact.id, {"fields": sorted(changes)}
            )
            return contact, revision(row)

    def archive_contact(self, principal: Principal, tenant_id: UUID, contact_id: UUID) -> Ack:
        with self._authorized(principal, tenant_id, MANAGERS) as (workspace, contacts):
            row = contacts.archive_contact(contact_id)
            if row is None:
                raise not_found()
            workspace.audit(tenant_id, "contact.archived", "contact", contact_id, {})
            return Ack(id=contact_id, status="ARCHIVED")

    # Consent ------------------------------------------------------------------

    def grant_consent(
        self, principal: Principal, tenant_id: UUID, contact_id: UUID, data: ConsentInput, key: str
    ) -> Ack:
        operation = "grant_consent"
        digest = request_hash({"contact_id": str(contact_id), **data.model_dump(mode="json")})
        occurred_at = self._not_in_the_future(data.occurred_at)
        with self._authorized(principal, tenant_id, MANAGERS) as (workspace, contacts):
            earlier = claim(workspace, tenant_id, operation, key, digest, self._deadline())
            if earlier is not None:
                return Ack.model_validate(earlier)
            if contacts.get_contact(contact_id) is None:
                raise not_found()
            event = contacts.add_consent(
                tenant_id,
                contact_id,
                "GRANTED",
                data.scope,
                data.source,
                data.evidence_ref,
                occurred_at,
            )
            ack = Ack(id=event, status="GRANTED")
            workspace.audit(
                tenant_id, "consent.granted", "contact", contact_id, {"scope": data.scope}
            )
            remember(workspace, tenant_id, operation, key, ack.model_dump(mode="json"))
            return ack

    def revoke_consent(
        self, principal: Principal, tenant_id: UUID, contact_id: UUID, data: OptOutInput, key: str
    ) -> Ack:
        operation = "revoke_consent"
        digest = request_hash({"contact_id": str(contact_id), **data.model_dump(mode="json")})
        occurred_at = self._not_in_the_future(data.occurred_at)
        if self._suppression_key is None:
            raise ApiError(
                503,
                "SUPPRESSION_UNAVAILABLE",
                "The server cannot record an opt-out right now. Nothing was changed.",
            )
        with self._authorized(principal, tenant_id, OPT_OUT_ROLES) as (workspace, contacts):
            earlier = claim(workspace, tenant_id, operation, key, digest, self._deadline())
            if earlier is not None:
                return Ack.model_validate(earlier)
            row = contacts.get_contact(contact_id)
            if row is None:
                raise not_found()
            event = contacts.add_consent(
                tenant_id, contact_id, "REVOKED", "ALL", data.source, None, occurred_at
            )
            for kind, value in self._identifiers(contacts, row):
                contacts.suppress(
                    tenant_id, identifier_hash(self._suppression_key, kind, value), occurred_at
                )
            ack = Ack(id=event, status="REVOKED")
            workspace.audit(tenant_id, "consent.revoked", "contact", contact_id, {})
            remember(workspace, tenant_id, operation, key, ack.model_dump(mode="json"))
            return ack

    @staticmethod
    def _identifiers(contacts: ContactRepository, row: Row) -> list[tuple[IdentifierKind, str]]:
        """Every identifier the provider may reach this person by (D14)."""
        found: list[tuple[IdentifierKind, str]] = []
        if row["phone_e164"]:
            found.append(("PHONE", row["phone_e164"]))
        for identity in contacts.identities(UUID(str(row["id"]))):
            if identity["kind"] == "PROVIDER_USER_ID":
                found.append(("PROVIDER_USER_ID", identity["value"]))
        return found

    def list_consent(
        self,
        principal: Principal,
        tenant_id: UUID,
        contact_id: UUID,
        scope: str | None,
        cursor: str | None,
        limit: int,
    ) -> Page[ConsentEvent]:
        after = decode_cursor(cursor)
        with self._authorized(principal, tenant_id, HISTORY_ROLES) as (_, contacts):
            if contacts.get_contact(contact_id) is None:
                raise not_found()
            # The history reads newest first; the cursor still names the last row shown.
            rows = contacts.list_consent(contact_id, scope, after, limit + 1)
            return _page(rows, limit, _event)

    # Groups -------------------------------------------------------------------

    def list_groups(
        self, principal: Principal, tenant_id: UUID, cursor: str | None, limit: int
    ) -> Page[Group]:
        after = decode_cursor(cursor)
        with self._authorized(principal, tenant_id, READERS) as (_, contacts):
            return _page(contacts.list_groups(after, limit + 1), limit, _group)

    def create_group(
        self, principal: Principal, tenant_id: UUID, data: GroupInput, key: str
    ) -> Group:
        operation = "create_group"
        digest = request_hash(data.model_dump(mode="json"))
        with self._authorized(principal, tenant_id, MANAGERS) as (workspace, contacts):
            earlier = claim(workspace, tenant_id, operation, key, digest, self._deadline())
            if earlier is not None:
                return Group.model_validate(earlier)
            try:
                row = contacts.create_group(tenant_id, data.name, data.description)
            except DuplicateGroup as exc:
                raise self._group_exists() from exc
            group = _group(row)
            workspace.audit(tenant_id, "group.created", "contact_group", group.id, {})
            remember(workspace, tenant_id, operation, key, group.model_dump(mode="json"))
            return group

    def update_group(
        self, principal: Principal, tenant_id: UUID, group_id: UUID, data: GroupInput
    ) -> Group:
        with self._authorized(principal, tenant_id, MANAGERS) as (workspace, contacts):
            try:
                row = contacts.update_group(group_id, data.name, data.description)
            except DuplicateGroup as exc:
                raise self._group_exists() from exc
            if row is None:
                raise not_found()
            group = _group(row)
            workspace.audit(tenant_id, "group.updated", "contact_group", group.id, {})
            return group

    def delete_group(self, principal: Principal, tenant_id: UUID, group_id: UUID) -> Ack:
        with self._authorized(principal, tenant_id, MANAGERS) as (workspace, contacts):
            # Membership rows go with the group; contacts, consent and history stay.
            if not contacts.delete_group(group_id):
                raise not_found()
            workspace.audit(tenant_id, "group.deleted", "contact_group", group_id, {})
            return Ack(id=group_id, status="DELETED")

    def list_group_members(
        self,
        principal: Principal,
        tenant_id: UUID,
        group_id: UUID,
        cursor: str | None,
        limit: int,
    ) -> Page[Contact]:
        after = decode_cursor(cursor)
        with self._authorized(principal, tenant_id, READERS) as (_, contacts):
            if contacts.get_group(group_id) is None:
                raise not_found()
            filters = ContactFilters(group_id=group_id)
            return _page(contacts.list_contacts(filters, after, limit + 1), limit, _contact)

    def replace_group_members(
        self,
        principal: Principal,
        tenant_id: UUID,
        group_id: UUID,
        data: GroupMembers,
        key: str,
    ) -> Ack:
        operation = "replace_group_members"
        digest = request_hash({"group_id": str(group_id), **data.model_dump(mode="json")})
        with self._authorized(principal, tenant_id, MANAGERS) as (workspace, contacts):
            earlier = claim(workspace, tenant_id, operation, key, digest, self._deadline())
            if earlier is not None:
                return Ack.model_validate(earlier)
            if contacts.get_group(group_id) is None:
                raise not_found()
            try:
                contacts.replace_group_members(tenant_id, group_id, data.contact_ids)
            except UnknownContact as exc:
                raise ApiError(
                    422, "UNKNOWN_CONTACT", "One of the contacts is not in this workspace."
                ) from exc
            ack = Ack(id=group_id, status="REPLACED")
            workspace.audit(
                tenant_id,
                "group.members_replaced",
                "contact_group",
                group_id,
                {"count": len(data.contact_ids)},
            )
            remember(workspace, tenant_id, operation, key, ack.model_dump(mode="json"))
            return ack

    @staticmethod
    def _group_exists() -> ApiError:
        return ApiError(409, "GROUP_EXISTS", "A group with this name already exists.")
