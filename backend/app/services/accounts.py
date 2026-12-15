"""WhatsApp account rules (FR-03): who may connect, validate, disconnect and read.

The server's MESSAGING_MODE sets an account's mode; a request never can. In META_TEST only
the configured test account may be connected (D10, D12). Validation is queued for the
outbox worker, so no provider call happens inside a request.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from app.core.errors import ApiError, not_found
from app.core.pagination import decode_cursor
from app.core.security import Principal
from app.repositories.accounts import AccountRepository, AccountUnitOfWork, PhoneNumberInUse
from app.repositories.workspaces import Row, WorkspaceRepository
from app.schemas.accounts import Account, AccountInput, Ack
from app.schemas.workspaces import Page, Role
from app.services.workspaces import (
    IDEMPOTENCY_LIFETIME,
    OWNER_ONLY,
    WorkspaceService,
    _page,
    request_hash,
)

READERS: frozenset[Role] = frozenset({"OWNER", "ADMIN", "OPERATOR"})


def _account(row: Row) -> Account:
    return Account(**{name: row[name] for name in Account.model_fields})


def _in_use() -> ApiError:
    return ApiError(409, "ACCOUNT_IN_USE", "This phone number ID is already connected.")


class AccountService:
    def __init__(
        self,
        uow: AccountUnitOfWork,
        mode: Literal["MOCK", "META_TEST"],
        test_account: tuple[str, str] | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow = uow
        self._mode = mode
        self._test_account = test_account
        self._clock = clock

    @contextmanager
    def _authorized(
        self, principal: Principal, tenant_id: UUID, roles: frozenset[Role]
    ) -> Iterator[tuple[WorkspaceRepository, AccountRepository]]:
        with self._uow.begin(principal, tenant_id) as (workspace, accounts):
            WorkspaceService._require(workspace, tenant_id, roles)
            yield workspace, accounts

    def _replay(
        self,
        workspace: WorkspaceRepository,
        tenant_id: UUID,
        operation: str,
        key: str,
        digest: str,
    ) -> dict[str, object] | None:
        """None for a new request; the stored response for a repeated one; 409 otherwise."""
        earlier = workspace.claim_request(
            tenant_id, operation, key, digest, self._clock() + IDEMPOTENCY_LIFETIME
        )
        if earlier is None:
            return None
        if earlier.request_hash != digest or earlier.response is None:
            raise ApiError(
                409,
                "IDEMPOTENCY_CONFLICT",
                "This idempotency key was used with a different request.",
            )
        return earlier.response

    @staticmethod
    def _remember(
        workspace: WorkspaceRepository,
        tenant_id: UUID,
        operation: str,
        key: str,
        response: dict[str, object],
    ) -> None:
        if not workspace.store_response(tenant_id, operation, key, response):
            raise RuntimeError("idempotency key row was not updated")

    def list_accounts(
        self, principal: Principal, tenant_id: UUID, cursor: str | None, limit: int
    ) -> Page[Account]:
        after = decode_cursor(cursor)
        with self._authorized(principal, tenant_id, READERS) as (_, accounts):
            return _page(accounts.list_accounts(after, limit + 1), limit, _account)

    def account_status(self, principal: Principal, tenant_id: UUID, account_id: UUID) -> Account:
        with self._authorized(principal, tenant_id, READERS) as (_, accounts):
            row = accounts.get_account(account_id)
            if row is None:
                raise not_found()
            return _account(row)

    def connect_account(
        self, principal: Principal, tenant_id: UUID, data: AccountInput, key: str
    ) -> Account:
        operation = "connect_account"
        digest = request_hash(data.model_dump(mode="json"))
        if self._mode == "META_TEST" and (data.waba_id, data.phone_number_id) != self._test_account:
            raise ApiError(
                422, "ACCOUNT_NOT_ALLOWED", "Only the configured test account can be connected."
            )
        with self._authorized(principal, tenant_id, OWNER_ONLY) as (workspace, accounts):
            earlier = self._replay(workspace, tenant_id, operation, key, digest)
            if earlier is not None:
                return Account.model_validate(earlier)
            existing = accounts.find_account(self._mode, data.phone_number_id)
            if existing is not None:
                # Reconnecting a disconnected account of this workspace keeps its history.
                row = accounts.reconnect_account(existing["id"], data.label, data.waba_id)
                if row is None:
                    raise _in_use()
            else:
                try:
                    row = accounts.create_account(
                        tenant_id, data.label, data.waba_id, data.phone_number_id, self._mode
                    )
                except PhoneNumberInUse as exc:
                    raise _in_use() from exc
            account = _account(row)
            workspace.audit(
                tenant_id, "account.connected", "whatsapp_account", account.id, {"mode": self._mode}
            )
            self._remember(workspace, tenant_id, operation, key, account.model_dump(mode="json"))
            return account

    def validate_account(
        self, principal: Principal, tenant_id: UUID, account_id: UUID, key: str
    ) -> Ack:
        operation = "validate_account"
        digest = request_hash({"account_id": str(account_id)})
        with self._authorized(principal, tenant_id, OWNER_ONLY) as (workspace, accounts):
            earlier = self._replay(workspace, tenant_id, operation, key, digest)
            if earlier is not None:
                return Ack.model_validate(earlier)
            row = accounts.get_account(account_id)
            if row is None:
                raise not_found()
            if row["status"] == "DISCONNECTED":
                raise ApiError(
                    409, "ACCOUNT_DISCONNECTED", "Connect the account again before validating it."
                )
            job = accounts.enqueue_validation(tenant_id, account_id, f"validate:{account_id}:{key}")
            ack = Ack(id=job, status="QUEUED")
            workspace.audit(
                tenant_id, "account.validation_requested", "whatsapp_account", account_id, {}
            )
            self._remember(workspace, tenant_id, operation, key, ack.model_dump(mode="json"))
            return ack

    def disconnect_account(
        self, principal: Principal, tenant_id: UUID, account_id: UUID, key: str
    ) -> Ack:
        operation = "disconnect_account"
        digest = request_hash({"account_id": str(account_id)})
        with self._authorized(principal, tenant_id, OWNER_ONLY) as (workspace, accounts):
            earlier = self._replay(workspace, tenant_id, operation, key, digest)
            if earlier is not None:
                return Ack.model_validate(earlier)
            row = accounts.disconnect_account(account_id)
            if row is None:
                raise not_found()
            ack = Ack(id=account_id, status="DISCONNECTED")
            workspace.audit(tenant_id, "account.disconnected", "whatsapp_account", account_id, {})
            self._remember(workspace, tenant_id, operation, key, ack.model_dump(mode="json"))
            return ack
