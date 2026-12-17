from uuid import UUID

from fastapi import APIRouter

from app.api.deps import (
    Contacts,
    CurrentUser,
    Cursor,
    IdempotencyKey,
    Limit,
    SelectedWorkspace,
)
from app.schemas.accounts import Ack
from app.schemas.contacts import Contact, Group, GroupInput, GroupMembers
from app.schemas.workspaces import Page

router = APIRouter(prefix="/api/v1/contact-groups", tags=["contacts"])


@router.get("", operation_id="list_groups")
def list_groups(
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Contacts,
    cursor: Cursor = None,
    limit: Limit = 25,
) -> Page[Group]:
    return service.list_groups(user, workspace, cursor, limit)


@router.post("", operation_id="create_group", status_code=201)
def create_group(
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Contacts,
    data: GroupInput,
    idempotency_key: IdempotencyKey,
) -> Group:
    return service.create_group(user, workspace, data, idempotency_key)


@router.patch("/{id}", operation_id="update_group")
def update_group(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Contacts,
    data: GroupInput,
) -> Group:
    return service.update_group(user, workspace, id, data)


@router.delete("/{id}", operation_id="delete_group")
def delete_group(
    id: UUID, workspace: SelectedWorkspace, user: CurrentUser, service: Contacts
) -> Ack:
    return service.delete_group(user, workspace, id)


@router.get("/{id}/members", operation_id="list_group_members")
def list_group_members(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Contacts,
    cursor: Cursor = None,
    limit: Limit = 25,
) -> Page[Contact]:
    return service.list_group_members(user, workspace, id, cursor, limit)


@router.put("/{id}/members", operation_id="replace_group_members")
def replace_group_members(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Contacts,
    data: GroupMembers,
    idempotency_key: IdempotencyKey,
) -> Ack:
    return service.replace_group_members(user, workspace, id, data, idempotency_key)
