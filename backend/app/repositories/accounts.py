"""WhatsApp account persistence. Runs inside the caller's scoped transaction, so RLS
limits every statement to the selected workspace and the caller's role (migration 0002)."""

from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from app.core.pagination import Position
from app.core.security import Principal
from app.db.session import Database
from app.repositories.workspaces import Row, SqlWorkspaceRepository, WorkspaceRepository

_ACCOUNT = (
    "id, label, waba_id, phone_number_id, mode, status, webhook_status, last_verified_at,"
    " created_at"
)


class PhoneNumberInUse(Exception):
    """The phone number ID is already connected, in this workspace or another."""


class AccountRepository(Protocol):
    def list_accounts(self, after: Position | None, limit: int) -> Sequence[Row]: ...
    def get_account(self, account_id: UUID) -> Row | None: ...
    def find_account(self, mode: str, phone_number_id: str) -> Row | None: ...
    def create_account(
        self, tenant_id: UUID, label: str, waba_id: str, phone_number_id: str, mode: str
    ) -> Row: ...
    def reconnect_account(self, account_id: UUID, label: str, waba_id: str) -> Row | None: ...
    def disconnect_account(self, account_id: UUID) -> Row | None: ...
    def enqueue_validation(self, tenant_id: UUID, account_id: UUID, dedup_key: str) -> UUID: ...


class SqlAccountRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def _row(self, sql: str, **params: Any) -> Row | None:
        row = self._connection.execute(text(sql), params).mappings().first()
        return None if row is None else dict(row)

    def list_accounts(self, after: Position | None, limit: int) -> Sequence[Row]:
        where, params = "", {}
        if after is not None:
            where = " WHERE (created_at, id) > (:after_at, :after_id)"
            params = {"after_at": after[0], "after_id": after[1]}
        rows = self._connection.execute(
            text(
                f"SELECT {_ACCOUNT} FROM app.whatsapp_accounts{where}"  # noqa: S608 - constant
                " ORDER BY created_at, id LIMIT :limit"
            ),
            {**params, "limit": limit},
        ).mappings()
        return [dict(row) for row in rows]

    def get_account(self, account_id: UUID) -> Row | None:
        return self._row(
            f"SELECT {_ACCOUNT} FROM app.whatsapp_accounts WHERE id = :id",  # noqa: S608
            id=account_id,
        )

    def find_account(self, mode: str, phone_number_id: str) -> Row | None:
        return self._row(
            f"SELECT {_ACCOUNT} FROM app.whatsapp_accounts"  # noqa: S608 - constant columns
            " WHERE mode = :mode AND phone_number_id = :phone",
            mode=mode,
            phone=phone_number_id,
        )

    def create_account(
        self, tenant_id: UUID, label: str, waba_id: str, phone_number_id: str, mode: str
    ) -> Row:
        # A savepoint keeps the request's transaction usable after a unique violation.
        try:
            with self._connection.begin_nested():
                row = self._row(
                    "INSERT INTO app.whatsapp_accounts"  # noqa: S608 - constant columns
                    " (tenant_id, label, waba_id, phone_number_id, mode)"
                    " VALUES (:tenant_id, :label, :waba_id, :phone, :mode)"
                    f" RETURNING {_ACCOUNT}",
                    tenant_id=tenant_id,
                    label=label,
                    waba_id=waba_id,
                    phone=phone_number_id,
                    mode=mode,
                )
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) == "23505":
                raise PhoneNumberInUse from exc
            raise
        if row is None:
            raise RuntimeError("INSERT ... RETURNING produced no row")
        return row

    def reconnect_account(self, account_id: UUID, label: str, waba_id: str) -> Row | None:
        return self._row(
            "UPDATE app.whatsapp_accounts"  # noqa: S608 - constant columns
            " SET label = :label, waba_id = :waba_id, status = 'PENDING',"
            " last_verified_at = NULL, updated_at = now()"
            f" WHERE id = :id AND status = 'DISCONNECTED' RETURNING {_ACCOUNT}",
            id=account_id,
            label=label,
            waba_id=waba_id,
        )

    def disconnect_account(self, account_id: UUID) -> Row | None:
        return self._row(
            "UPDATE app.whatsapp_accounts SET status = 'DISCONNECTED', updated_at = now()"  # noqa: S608
            f" WHERE id = :id RETURNING {_ACCOUNT}",
            id=account_id,
        )

    def enqueue_validation(self, tenant_id: UUID, account_id: UUID, dedup_key: str) -> UUID:
        self._connection.execute(
            text(
                "INSERT INTO app.outbox_jobs (tenant_id, kind, account_id, dedup_key)"
                " VALUES (:tenant_id, 'VALIDATE_ACCOUNT', :account_id, :dedup)"
                " ON CONFLICT (tenant_id, dedup_key) DO NOTHING"
            ),
            {"tenant_id": tenant_id, "account_id": account_id, "dedup": dedup_key},
        )
        job = self._connection.execute(
            text("SELECT id FROM app.outbox_jobs WHERE tenant_id = :t AND dedup_key = :d"),
            {"t": tenant_id, "d": dedup_key},
        ).scalar_one()
        return UUID(str(job))


class AccountUnitOfWork(Protocol):
    def begin(
        self, principal: Principal, tenant_id: UUID
    ) -> AbstractContextManager[tuple[WorkspaceRepository, AccountRepository]]: ...


class SqlAccountUnitOfWork:
    """One transaction for membership, idempotency, audit and the account itself."""

    def __init__(self, database: Database) -> None:
        self._database = database

    @contextmanager
    def begin(
        self, principal: Principal, tenant_id: UUID
    ) -> Iterator[tuple[WorkspaceRepository, AccountRepository]]:
        with self._database.transaction(principal, tenant_id) as connection:
            yield SqlWorkspaceRepository(connection, principal), SqlAccountRepository(connection)
