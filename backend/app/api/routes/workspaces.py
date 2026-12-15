from uuid import UUID

from fastapi import APIRouter

from app.api.deps import CurrentUser, Cursor, IdempotencyKey, Limit, WorkspaceId, Workspaces
from app.schemas.workspaces import (
    Invitation,
    Member,
    MemberInput,
    MemberUpdate,
    Page,
    Workspace,
    WorkspaceInput,
)

router = APIRouter(prefix="/api/v1/workspaces", tags=["workspaces"])


@router.get("", operation_id="list_workspaces")
def list_workspaces(
    user: CurrentUser, service: Workspaces, cursor: Cursor = None, limit: Limit = 25
) -> Page[Workspace]:
    return service.list_workspaces(user, cursor, limit)


@router.post("", operation_id="create_workspace", status_code=201)
def create_workspace(user: CurrentUser, service: Workspaces, data: WorkspaceInput) -> Workspace:
    return service.create_workspace(user, data)


@router.get("/{id}", operation_id="get_workspace")
def get_workspace(workspace: WorkspaceId, user: CurrentUser, service: Workspaces) -> Workspace:
    return service.get_workspace(user, workspace)


@router.patch("/{id}", operation_id="update_workspace")
def update_workspace(
    workspace: WorkspaceId, user: CurrentUser, service: Workspaces, data: WorkspaceInput
) -> Workspace:
    return service.update_workspace(user, workspace, data)


@router.get("/{id}/members", operation_id="list_members")
def list_members(
    workspace: WorkspaceId,
    user: CurrentUser,
    service: Workspaces,
    cursor: Cursor = None,
    limit: Limit = 25,
) -> Page[Member]:
    return service.list_members(user, workspace, cursor, limit)


@router.post("/{id}/members", operation_id="invite_member", status_code=201)
def invite_member(
    workspace: WorkspaceId,
    user: CurrentUser,
    service: Workspaces,
    data: MemberInput,
    idempotency_key: IdempotencyKey,
) -> Invitation:
    return service.invite_member(user, workspace, data, idempotency_key)


@router.patch("/{id}/members/{user_id}", operation_id="update_member")
def update_member(
    workspace: WorkspaceId,
    user_id: UUID,
    user: CurrentUser,
    service: Workspaces,
    data: MemberUpdate,
) -> Member:
    return service.update_member(user, workspace, user_id, data)


@router.get("/{id}/invitations", operation_id="list_invitations")
def list_invitations(
    workspace: WorkspaceId,
    user: CurrentUser,
    service: Workspaces,
    cursor: Cursor = None,
    limit: Limit = 25,
) -> Page[Invitation]:
    return service.list_invitations(user, workspace, cursor, limit)


@router.delete("/{id}/invitations/{invitation_id}", operation_id="cancel_invitation")
def cancel_invitation(
    workspace: WorkspaceId, invitation_id: UUID, user: CurrentUser, service: Workspaces
) -> Invitation:
    return service.cancel_invitation(user, workspace, invitation_id)
