from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.errors import ApiError, unauthenticated
from app.core.security import Principal, TokenVerifier
from app.services.accounts import AccountService
from app.services.analytics import AnalyticsService
from app.services.campaigns import CampaignService
from app.services.contacts import ContactService
from app.services.imports import ImportService
from app.services.inbox import InboxService
from app.services.templates import TemplateService
from app.services.workspaces import WorkspaceService

_bearer = HTTPBearer(auto_error=False)


def get_principal(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    if credentials is None:
        raise unauthenticated()
    verifier: TokenVerifier = request.app.state.verifier
    return verifier.verify(credentials.credentials)


def get_workspace_id(
    id: UUID,
    _: Annotated[Principal, Depends(get_principal)],
    x_workspace_id: Annotated[UUID, Header()],
) -> UUID:
    """The header must match the path (D4). It selects context; it never authorizes."""
    if x_workspace_id != id:
        raise ApiError(400, "WORKSPACE_MISMATCH", "The workspace header does not match the URL.")
    return id


def get_selected_workspace(
    _: Annotated[Principal, Depends(get_principal)],
    x_workspace_id: Annotated[UUID, Header()],
) -> UUID:
    """For routes without a workspace in the path. Selects context; the service checks
    live membership before anything is read."""
    return x_workspace_id


def get_account_service(request: Request) -> AccountService:
    service: AccountService = request.app.state.accounts
    return service


def get_contact_service(request: Request) -> ContactService:
    service: ContactService = request.app.state.contacts
    return service


def get_import_service(request: Request) -> ImportService:
    service: ImportService = request.app.state.imports
    return service


def get_template_service(request: Request) -> TemplateService:
    service: TemplateService = request.app.state.templates
    return service


def get_analytics_service(request: Request) -> AnalyticsService:
    service: AnalyticsService = request.app.state.analytics
    return service


def get_inbox_service(request: Request) -> InboxService:
    service: InboxService = request.app.state.inbox
    return service


def get_campaign_service(request: Request) -> CampaignService:
    service: CampaignService = request.app.state.campaigns
    return service


def get_service(request: Request) -> WorkspaceService:
    service: WorkspaceService = request.app.state.workspaces
    return service


CurrentUser = Annotated[Principal, Depends(get_principal)]
WorkspaceId = Annotated[UUID, Depends(get_workspace_id)]
Workspaces = Annotated[WorkspaceService, Depends(get_service)]
SelectedWorkspace = Annotated[UUID, Depends(get_selected_workspace)]
Accounts = Annotated[AccountService, Depends(get_account_service)]
Contacts = Annotated[ContactService, Depends(get_contact_service)]
Templates = Annotated[TemplateService, Depends(get_template_service)]
Imports = Annotated[ImportService, Depends(get_import_service)]
Campaigns = Annotated[CampaignService, Depends(get_campaign_service)]
Analytics = Annotated[AnalyticsService, Depends(get_analytics_service)]
Inbox = Annotated[InboxService, Depends(get_inbox_service)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=128)]
"""The revision a read returned. An edit that carries a stale one changes nothing (D18)."""
IfMatch = Annotated[str, Header(alias="If-Match", min_length=1, max_length=128)]
Cursor = Annotated[str | None, Query(max_length=512)]
Limit = Annotated[int, Query(ge=1, le=100)]
