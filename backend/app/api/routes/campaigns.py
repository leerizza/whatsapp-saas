"""Campaign drafts, preview and confirmation (slice 3.1), launch and its controls and the
results (slice 3.2), and the usage limit. Every control answers 202: the worker does the
sending, and acceptance by the provider is never reported as delivery.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from app.api.deps import Campaigns, CurrentUser, Cursor, IdempotencyKey, Limit, SelectedWorkspace
from app.schemas.campaigns import (
    Campaign,
    CampaignConfirm,
    CampaignInput,
    CampaignPreview,
    CampaignStatus,
    LimitInput,
    Message,
    RenderedMessage,
    RevisionInput,
    ScheduleInput,
    Usage,
)
from app.schemas.workspaces import Page

router = APIRouter(prefix="/api/v1/campaigns", tags=["campaigns"])
usage = APIRouter(prefix="/api/v1/usage", tags=["usage"])


@router.get("", operation_id="list_campaigns")
def list_campaigns(
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Campaigns,
    cursor: Cursor = None,
    limit: Limit = 25,
    status: Annotated[CampaignStatus | None, Query()] = None,
    q: Annotated[str | None, Query(min_length=1, max_length=120)] = None,
) -> Page[Campaign]:
    return service.list_campaigns(user, workspace, cursor, limit, status, q)


@router.post("", operation_id="create_campaign", status_code=201)
def create_campaign(
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Campaigns,
    data: CampaignInput,
    idempotency_key: IdempotencyKey,
) -> Campaign:
    return service.create_campaign(user, workspace, data, idempotency_key)


@router.get("/{id}", operation_id="get_campaign")
def get_campaign(
    id: UUID, workspace: SelectedWorkspace, user: CurrentUser, service: Campaigns
) -> Campaign:
    return service.get_campaign(user, workspace, id)


@router.patch("/{id}", operation_id="update_campaign")
def update_campaign(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Campaigns,
    data: CampaignInput,
) -> Campaign:
    return service.update_campaign(user, workspace, id, data)


@router.post("/{id}/validate", operation_id="validate_campaign")
def validate_campaign(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Campaigns,
    data: RevisionInput,
    idempotency_key: IdempotencyKey,
) -> CampaignPreview:
    return service.validate_campaign(user, workspace, id, data, idempotency_key)


@router.get("/{id}/render", operation_id="render_campaign_message")
def render_campaign_message(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Campaigns,
    contact_id: Annotated[UUID | None, Query()] = None,
) -> RenderedMessage:
    return service.render_message(user, workspace, id, contact_id)


@router.post("/{id}/confirm", operation_id="confirm_campaign")
def confirm_campaign(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Campaigns,
    data: CampaignConfirm,
    idempotency_key: IdempotencyKey,
) -> Campaign:
    return service.confirm_campaign(user, workspace, id, data, idempotency_key)


@router.post("/{id}/reopen", operation_id="reopen_campaign", status_code=202)
def reopen_campaign(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Campaigns,
    data: RevisionInput,
    idempotency_key: IdempotencyKey,
) -> Campaign:
    return service.reopen_campaign(user, workspace, id, data, idempotency_key)


@router.post("/{id}/start", operation_id="start_campaign", status_code=202)
def start_campaign(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Campaigns,
    data: RevisionInput,
    idempotency_key: IdempotencyKey,
) -> Campaign:
    return service.start_campaign(user, workspace, id, data, idempotency_key)


@router.post("/{id}/pause", operation_id="pause_campaign", status_code=202)
def pause_campaign(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Campaigns,
    data: RevisionInput,
    idempotency_key: IdempotencyKey,
) -> Campaign:
    return service.pause_campaign(user, workspace, id, data, idempotency_key)


@router.post("/{id}/resume", operation_id="resume_campaign", status_code=202)
def resume_campaign(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Campaigns,
    data: RevisionInput,
    idempotency_key: IdempotencyKey,
) -> Campaign:
    return service.resume_campaign(user, workspace, id, data, idempotency_key)


@router.post("/{id}/cancel", operation_id="cancel_campaign", status_code=202)
def cancel_campaign(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Campaigns,
    data: RevisionInput,
    idempotency_key: IdempotencyKey,
) -> Campaign:
    return service.cancel_campaign(user, workspace, id, data, idempotency_key)


@router.post("/{id}/schedule", operation_id="schedule_campaign", status_code=202)
def schedule_campaign(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Campaigns,
    data: ScheduleInput,
    idempotency_key: IdempotencyKey,
) -> Campaign:
    return service.schedule_campaign(user, workspace, id, data, idempotency_key)


@router.get("/{id}/results", operation_id="campaign_results")
def campaign_results(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Campaigns,
    cursor: Cursor = None,
    limit: Limit = 25,
) -> Page[Message]:
    return service.campaign_results(user, workspace, id, cursor, limit)


@usage.get("/limits", operation_id="get_usage_limit")
def get_usage_limit(workspace: SelectedWorkspace, user: CurrentUser, service: Campaigns) -> Usage:
    return service.get_limit(user, workspace)


@usage.put("/limits", operation_id="set_usage_limit")
def set_usage_limit(
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Campaigns,
    data: LimitInput,
    idempotency_key: IdempotencyKey,
) -> Usage:
    return service.set_limit(user, workspace, data, idempotency_key)
