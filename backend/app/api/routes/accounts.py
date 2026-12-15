from uuid import UUID

from fastapi import APIRouter

from app.api.deps import (
    Accounts,
    CurrentUser,
    Cursor,
    IdempotencyKey,
    Limit,
    SelectedWorkspace,
)
from app.schemas.accounts import Account, AccountInput, Ack
from app.schemas.workspaces import Page

router = APIRouter(prefix="/api/v1/whatsapp/accounts", tags=["whatsapp"])


@router.get("", operation_id="list_accounts")
def list_accounts(
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Accounts,
    cursor: Cursor = None,
    limit: Limit = 25,
) -> Page[Account]:
    return service.list_accounts(user, workspace, cursor, limit)


@router.post("", operation_id="connect_account", status_code=201)
def connect_account(
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Accounts,
    data: AccountInput,
    idempotency_key: IdempotencyKey,
) -> Account:
    return service.connect_account(user, workspace, data, idempotency_key)


@router.post("/{id}/validate", operation_id="validate_account", status_code=202)
def validate_account(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Accounts,
    idempotency_key: IdempotencyKey,
) -> Ack:
    return service.validate_account(user, workspace, id, idempotency_key)


@router.post("/{id}/disconnect", operation_id="disconnect_account", status_code=202)
def disconnect_account(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Accounts,
    idempotency_key: IdempotencyKey,
) -> Ack:
    return service.disconnect_account(user, workspace, id, idempotency_key)


@router.get("/{id}/status", operation_id="account_status")
def account_status(
    id: UUID, workspace: SelectedWorkspace, user: CurrentUser, service: Accounts
) -> Account:
    return service.account_status(user, workspace, id)
