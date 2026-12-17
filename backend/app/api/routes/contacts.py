from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from app.api.deps import (
    Contacts,
    CurrentUser,
    Cursor,
    IdempotencyKey,
    IfMatch,
    Limit,
    SelectedWorkspace,
)
from app.repositories.contacts import ContactFilters
from app.schemas.accounts import Ack
from app.schemas.contacts import (
    ConsentEvent,
    ConsentInput,
    ConsentPurpose,
    ConsentState,
    Contact,
    ContactInput,
    ContactStatus,
    ContactUpdate,
    OptOutInput,
)
from app.schemas.workspaces import Page

router = APIRouter(prefix="/api/v1/contacts", tags=["contacts"])


@router.get("", operation_id="list_contacts")
def list_contacts(
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Contacts,
    cursor: Cursor = None,
    limit: Limit = 25,
    q: Annotated[str | None, Query(max_length=120)] = None,
    tag: Annotated[str | None, Query(max_length=40)] = None,
    group_id: Annotated[UUID | None, Query()] = None,
    consent: Annotated[ConsentState | None, Query()] = None,
    status: Annotated[ContactStatus, Query()] = "ACTIVE",
) -> Page[Contact]:
    filters = ContactFilters(q=q, tag=tag, group_id=group_id, consent=consent, status=status)
    return service.list_contacts(user, workspace, filters, cursor, limit)


@router.post("", operation_id="create_contact", status_code=201)
def create_contact(
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Contacts,
    data: ContactInput,
    idempotency_key: IdempotencyKey,
) -> Contact:
    return service.create_contact(user, workspace, data, idempotency_key)


@router.get("/{id}", operation_id="get_contact")
def get_contact(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Contacts,
    response: Response,
) -> Contact:
    contact, revision = service.get_contact(user, workspace, id)
    response.headers["ETag"] = revision
    return contact


@router.patch("/{id}", operation_id="update_contact")
def update_contact(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Contacts,
    data: ContactUpdate,
    if_match: IfMatch,
    response: Response,
) -> Contact:
    contact, revision = service.update_contact(user, workspace, id, data, if_match)
    response.headers["ETag"] = revision
    return contact


@router.delete("/{id}", operation_id="archive_contact")
def archive_contact(
    id: UUID, workspace: SelectedWorkspace, user: CurrentUser, service: Contacts
) -> Ack:
    return service.archive_contact(user, workspace, id)


@router.get("/{id}/consent", operation_id="list_consent")
def list_consent(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Contacts,
    cursor: Cursor = None,
    limit: Limit = 25,
    scope: Annotated[ConsentPurpose | None, Query()] = None,
) -> Page[ConsentEvent]:
    return service.list_consent(user, workspace, id, scope, cursor, limit)


@router.post("/{id}/consent", operation_id="grant_consent", status_code=201)
def grant_consent(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Contacts,
    data: ConsentInput,
    idempotency_key: IdempotencyKey,
) -> Ack:
    return service.grant_consent(user, workspace, id, data, idempotency_key)


@router.post("/{id}/opt-out", operation_id="revoke_consent", status_code=201)
def revoke_consent(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Contacts,
    data: OptOutInput,
    idempotency_key: IdempotencyKey,
) -> Ack:
    return service.revoke_consent(user, workspace, id, data, idempotency_key)
