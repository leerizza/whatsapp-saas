from uuid import UUID

from fastapi import APIRouter, Request

from app.api.deps import CurrentUser, Cursor, Limit, Workspaces
from app.schemas.workspaces import Me, MyInvitation, Page, Workspace

router = APIRouter(prefix="/api/v1/me", tags=["me"])


@router.get("", operation_id="get_me")
def get_me(request: Request, user: CurrentUser, service: Workspaces) -> Me:
    profile = service.profile(user)
    return Me(
        user_id=profile["user_id"],
        email=profile["email"],
        display_name=profile["display_name"],
        messaging_mode=request.app.state.messaging_mode,
    )


@router.get("/invitations", operation_id="list_my_invitations")
def list_my_invitations(
    user: CurrentUser, service: Workspaces, cursor: Cursor = None, limit: Limit = 25
) -> Page[MyInvitation]:
    return service.list_my_invitations(user, cursor, limit)


@router.post("/invitations/{id}/accept", operation_id="accept_invitation")
def accept_invitation(id: UUID, user: CurrentUser, service: Workspaces) -> Workspace:
    return service.accept_invitation(user, id)
