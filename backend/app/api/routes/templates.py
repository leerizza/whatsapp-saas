from uuid import UUID

from fastapi import APIRouter

from app.api.deps import (
    CurrentUser,
    Cursor,
    IdempotencyKey,
    Limit,
    SelectedWorkspace,
    Templates,
)
from app.schemas.accounts import Ack
from app.schemas.templates import SyncInput, Template, TemplateInput
from app.schemas.workspaces import Page

router = APIRouter(prefix="/api/v1/templates", tags=["templates"])


@router.get("", operation_id="list_templates")
def list_templates(
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Templates,
    cursor: Cursor = None,
    limit: Limit = 25,
) -> Page[Template]:
    return service.list_templates(user, workspace, cursor, limit)


@router.post("", operation_id="create_template", status_code=201)
def create_template(
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Templates,
    data: TemplateInput,
    idempotency_key: IdempotencyKey,
) -> Template:
    return service.create_template(user, workspace, data, idempotency_key)


@router.post("/sync", operation_id="sync_templates", status_code=202)
def sync_templates(
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Templates,
    data: SyncInput,
    idempotency_key: IdempotencyKey,
) -> Ack:
    return service.sync_templates(user, workspace, data, idempotency_key)


@router.get("/{id}", operation_id="get_template")
def get_template(
    id: UUID, workspace: SelectedWorkspace, user: CurrentUser, service: Templates
) -> Template:
    return service.get_template(user, workspace, id)


@router.patch("/{id}", operation_id="update_template")
def update_template(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Templates,
    data: TemplateInput,
) -> Template:
    return service.update_template(user, workspace, id, data)


@router.post("/{id}/submit", operation_id="submit_template", status_code=202)
def submit_template(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Templates,
    idempotency_key: IdempotencyKey,
) -> Ack:
    return service.submit_template(user, workspace, id, idempotency_key)


@router.post("/{id}/archive", operation_id="archive_template")
def archive_template(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Templates,
    idempotency_key: IdempotencyKey,
) -> Ack:
    return service.archive_template(user, workspace, id, idempotency_key)
