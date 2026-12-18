from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Query, UploadFile

from app.api.deps import (
    CurrentUser,
    Cursor,
    IdempotencyKey,
    Imports,
    Limit,
    SelectedWorkspace,
)
from app.schemas.imports import CommitPreview, ImportJob, ImportMapping, ImportState
from app.schemas.workspaces import Page

router = APIRouter(prefix="/api/v1/contacts/import", tags=["contacts"])


@router.get("", operation_id="list_imports")
def list_imports(
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Imports,
    cursor: Cursor = None,
    limit: Limit = 25,
    state: Annotated[ImportState | None, Query()] = None,
) -> Page[ImportJob]:
    return service.list_imports(user, workspace, state, cursor, limit)


@router.post("", operation_id="upload_contacts", status_code=201)
def upload_contacts(
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Imports,
    idempotency_key: IdempotencyKey,
    file: Annotated[UploadFile, File()],
) -> ImportJob:
    # One byte past the limit is enough to refuse it, so an oversized file is never held
    # in memory in full.
    content = file.file.read(service.max_bytes + 1)
    return service.upload(
        user,
        workspace,
        file.filename or "",
        content,
        file.content_type or "application/octet-stream",
        idempotency_key,
    )


@router.get("/{id}", operation_id="get_import")
def get_import(
    id: UUID, workspace: SelectedWorkspace, user: CurrentUser, service: Imports
) -> ImportJob:
    return service.get_import(user, workspace, id)


@router.post("/{id}/preview", operation_id="preview_import", status_code=202)
def preview_import(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Imports,
    data: ImportMapping,
    idempotency_key: IdempotencyKey,
) -> ImportJob:
    return service.preview(user, workspace, id, data, idempotency_key)


@router.post("/{id}/commit", operation_id="commit_import", status_code=202)
def commit_import(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Imports,
    data: CommitPreview,
    idempotency_key: IdempotencyKey,
) -> ImportJob:
    return service.commit(user, workspace, id, data, idempotency_key)
