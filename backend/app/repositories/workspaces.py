"""SQL access for profiles, workspaces, members, invitations, audit and idempotency.

Explicit tenant filters are the first line of defense; RLS enforces the same rules again.
"""

import json
from collections.abc import Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID, uuid4

from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app.core.pagination import Position
from app.core.security import Principal
from app.db.session import Database

type Row = Mapping[str, Any]


@dataclass(frozen=True)
class StoredRequest:
    request_hash: str
    response: dict[str, Any] | None


class LastOwnerViolation(Exception):
    """Raised by the database trigger when a workspace would lose its last active owner."""


class WorkspaceRepository(Protocol):
    def ensure_profile(self) -> Row: ...
    def member_role(self, tenant_id: UUID) -> str | None: ...
    def count_owned_workspaces(self) -> int: ...
    def create_workspace(self, name: str, category: str, timezone: str) -> UUID: ...
    def get_workspace(self, tenant_id: UUID) -> Row | None: ...
    def list_workspaces(self, after: Position | None, limit: int) -> Sequence[Row]: ...
    def update_workspace(
        self, tenant_id: UUID, name: str, category: str, timezone: str
    ) -> bool: ...
    def lock_workspace(self, tenant_id: UUID) -> None: ...
    def list_members(
        self, tenant_id: UUID, after: Position | None, limit: int
    ) -> Sequence[Row]: ...
    def get_member(self, tenant_id: UUID, user_id: UUID) -> Row | None: ...
    def count_active_owners(self, tenant_id: UUID) -> int: ...
    def update_member(self, tenant_id: UUID, user_id: UUID, role: str, status: str) -> bool: ...
    def has_active_member_email(self, tenant_id: UUID, email: str) -> bool: ...
    def create_invitation(
        self, tenant_id: UUID, email: str, role: str, expires_at: datetime
    ) -> Row | None: ...
    def list_invitations(
        self, tenant_id: UUID, after: Position | None, limit: int
    ) -> Sequence[Row]: ...
    def get_invitation(self, tenant_id: UUID, invitation_id: UUID) -> Row | None: ...
    def cancel_invitation(self, tenant_id: UUID, invitation_id: UUID) -> Row | None: ...
    def list_my_invitations(self, after: Position | None, limit: int) -> Sequence[Row]: ...
    def accept_invitation(self, invitation_id: UUID) -> UUID | None: ...
    def claim_request(
        self, tenant_id: UUID, operation: str, key: str, request_hash: str, expires_at: datetime
    ) -> StoredRequest | None: ...
    def store_response(
        self, tenant_id: UUID, operation: str, key: str, response: dict[str, Any]
    ) -> bool: ...
    def audit(
        self,
        tenant_id: UUID,
        action: str,
        resource_type: str,
        resource_id: UUID,
        metadata: dict[str, Any],
    ) -> None: ...


class UnitOfWork(Protocol):
    def begin(
        self, principal: Principal, tenant_id: UUID | None = None
    ) -> AbstractContextManager[WorkspaceRepository]: ...


class SqlUnitOfWork:
    def __init__(self, database: Database) -> None:
        self._database = database

    @contextmanager
    def begin(
        self, principal: Principal, tenant_id: UUID | None = None
    ) -> Iterator[WorkspaceRepository]:
        with self._database.transaction(principal, tenant_id) as connection:
            yield SqlWorkspaceRepository(connection, principal)


_WORKSPACE = "t.id, t.name, t.category, t.timezone, t.status, t.created_at, m.role"
_MEMBER = "m.id, m.user_id, p.email, p.display_name, m.role, m.status, m.created_at"
_INVITATION = "id, email, role, status, expires_at, created_at"


def _keyset(alias: str, after: Position | None) -> tuple[str, dict[str, Any]]:
    if after is None:
        return "", {}
    clause = f" AND ({alias}.created_at, {alias}.id) > (:after_at, :after_id)"
    return clause, {"after_at": after[0], "after_id": after[1]}


class SqlWorkspaceRepository:
    def __init__(self, connection: Connection, principal: Principal) -> None:
        self._connection = connection
        self._principal = principal

    def _rows(self, sql: str, **params: Any) -> Sequence[Row]:
        return [dict(row) for row in self._connection.execute(text(sql), params).mappings()]

    def _row(self, sql: str, **params: Any) -> Row | None:
        row = self._connection.execute(text(sql), params).mappings().first()
        return None if row is None else dict(row)

    def _scalar(self, sql: str, **params: Any) -> Any:
        return self._connection.execute(text(sql), params).scalar()

    def _run(self, sql: str, **params: Any) -> None:
        self._connection.execute(text(sql), params)

    def _changed(self, sql: str, **params: Any) -> bool:
        """Runs a write meant for exactly one row. False when RLS or a missing row stopped it."""
        result = self._connection.execute(text(sql), params)
        return result.rowcount == 1

    # Profiles -----------------------------------------------------------------

    def ensure_profile(self) -> Row:
        user_id, email = self._principal.user_id, self._principal.email
        self._run(
            "INSERT INTO app.profiles AS p (user_id, email) VALUES (:user_id, :email)"
            " ON CONFLICT (user_id) DO UPDATE SET email = excluded.email, updated_at = now()"
            " WHERE p.email <> excluded.email",
            user_id=user_id,
            email=email,
        )
        row = self._row(
            "SELECT user_id, email, display_name FROM app.profiles WHERE user_id = :user_id",
            user_id=user_id,
        )
        if row is None:
            raise RuntimeError("profile is not readable after being written")
        return row

    # Workspaces ---------------------------------------------------------------

    def member_role(self, tenant_id: UUID) -> str | None:
        role = self._scalar("SELECT app.member_role(:tenant_id)", tenant_id=tenant_id)
        return None if role is None else str(role)

    def count_owned_workspaces(self) -> int:
        return int(
            self._scalar(
                "SELECT count(*) FROM app.tenant_members"
                " WHERE user_id = :user_id AND role = 'OWNER' AND status = 'ACTIVE'",
                user_id=self._principal.user_id,
            )
        )

    def create_workspace(self, name: str, category: str, timezone: str) -> UUID:
        return UUID(
            str(
                self._scalar(
                    "SELECT app.create_workspace(:name, :category, :timezone)",
                    name=name,
                    category=category,
                    timezone=timezone,
                )
            )
        )

    def get_workspace(self, tenant_id: UUID) -> Row | None:
        return self._row(
            f"SELECT {_WORKSPACE} FROM app.tenants t"  # noqa: S608 - constant columns
            " JOIN app.tenant_members m ON m.tenant_id = t.id"
            " WHERE t.id = :tenant_id AND m.user_id = :user_id AND m.status = 'ACTIVE'",
            tenant_id=tenant_id,
            user_id=self._principal.user_id,
        )

    def list_workspaces(self, after: Position | None, limit: int) -> Sequence[Row]:
        clause, params = _keyset("t", after)
        return self._rows(
            f"SELECT {_WORKSPACE} FROM app.tenants t"  # noqa: S608 - constant fragments
            " JOIN app.tenant_members m ON m.tenant_id = t.id"
            f" WHERE m.user_id = :user_id AND m.status = 'ACTIVE'{clause}"
            " ORDER BY t.created_at, t.id LIMIT :limit",
            user_id=self._principal.user_id,
            limit=limit,
            **params,
        )

    def update_workspace(self, tenant_id: UUID, name: str, category: str, timezone: str) -> bool:
        return self._changed(
            "UPDATE app.tenants SET name = :name, category = :category, timezone = :timezone,"
            " updated_at = now() WHERE id = :tenant_id",
            tenant_id=tenant_id,
            name=name,
            category=category,
            timezone=timezone,
        )

    def lock_workspace(self, tenant_id: UUID) -> None:
        self._run("SELECT id FROM app.tenants WHERE id = :id FOR UPDATE", id=tenant_id)

    # Members ------------------------------------------------------------------

    def list_members(self, tenant_id: UUID, after: Position | None, limit: int) -> Sequence[Row]:
        clause, params = _keyset("m", after)
        return self._rows(
            f"SELECT {_MEMBER} FROM app.tenant_members m"  # noqa: S608 - constant fragments
            " JOIN app.profiles p ON p.user_id = m.user_id"
            f" WHERE m.tenant_id = :tenant_id{clause}"
            " ORDER BY m.created_at, m.id LIMIT :limit",
            tenant_id=tenant_id,
            limit=limit,
            **params,
        )

    def get_member(self, tenant_id: UUID, user_id: UUID) -> Row | None:
        return self._row(
            f"SELECT {_MEMBER} FROM app.tenant_members m"  # noqa: S608 - constant columns
            " JOIN app.profiles p ON p.user_id = m.user_id"
            " WHERE m.tenant_id = :tenant_id AND m.user_id = :user_id",
            tenant_id=tenant_id,
            user_id=user_id,
        )

    def count_active_owners(self, tenant_id: UUID) -> int:
        return int(
            self._scalar(
                "SELECT count(*) FROM app.tenant_members"
                " WHERE tenant_id = :tenant_id AND role = 'OWNER' AND status = 'ACTIVE'",
                tenant_id=tenant_id,
            )
        )

    def update_member(self, tenant_id: UUID, user_id: UUID, role: str, status: str) -> bool:
        try:
            return self._changed(
                "UPDATE app.tenant_members SET role = :role, status = :status, updated_at = now()"
                " WHERE tenant_id = :tenant_id AND user_id = :user_id",
                tenant_id=tenant_id,
                user_id=user_id,
                role=role,
                status=status,
            )
        except DBAPIError as exc:
            if getattr(exc.orig, "sqlstate", None) == "AP001":
                raise LastOwnerViolation from exc
            raise

    def has_active_member_email(self, tenant_id: UUID, email: str) -> bool:
        return bool(
            self._scalar(
                "SELECT EXISTS (SELECT 1 FROM app.tenant_members m"
                " JOIN app.profiles p ON p.user_id = m.user_id"
                " WHERE m.tenant_id = :tenant_id AND m.status = 'ACTIVE' AND p.email = :email)",
                tenant_id=tenant_id,
                email=email,
            )
        )

    # Invitations --------------------------------------------------------------

    def create_invitation(
        self, tenant_id: UUID, email: str, role: str, expires_at: datetime
    ) -> Row | None:
        self._run(
            "UPDATE app.workspace_invitations SET status = 'EXPIRED', updated_at = now()"
            " WHERE tenant_id = :tenant_id AND email = :email"
            " AND status = 'PENDING' AND expires_at <= now()",
            tenant_id=tenant_id,
            email=email,
        )
        return self._row(
            "INSERT INTO app.workspace_invitations"  # noqa: S608 - constant columns
            " (id, tenant_id, email, role, invited_by, expires_at)"
            " VALUES (:id, :tenant_id, :email, :role, :invited_by, :expires_at)"
            " ON CONFLICT (tenant_id, email) WHERE status = 'PENDING' DO NOTHING"
            f" RETURNING {_INVITATION}",
            id=uuid4(),
            tenant_id=tenant_id,
            email=email,
            role=role,
            invited_by=self._principal.user_id,
            expires_at=expires_at,
        )

    def list_invitations(
        self, tenant_id: UUID, after: Position | None, limit: int
    ) -> Sequence[Row]:
        clause, params = _keyset("i", after)
        return self._rows(
            f"SELECT {_INVITATION} FROM app.workspace_invitations i"  # noqa: S608 - constants
            " WHERE i.tenant_id = :tenant_id AND i.status = 'PENDING' AND i.expires_at > now()"
            f"{clause} ORDER BY i.created_at, i.id LIMIT :limit",
            tenant_id=tenant_id,
            limit=limit,
            **params,
        )

    def get_invitation(self, tenant_id: UUID, invitation_id: UUID) -> Row | None:
        return self._row(
            f"SELECT {_INVITATION} FROM app.workspace_invitations"  # noqa: S608 - constants
            " WHERE tenant_id = :tenant_id AND id = :id",
            tenant_id=tenant_id,
            id=invitation_id,
        )

    def cancel_invitation(self, tenant_id: UUID, invitation_id: UUID) -> Row | None:
        return self._row(
            "UPDATE app.workspace_invitations"  # noqa: S608 - constant columns
            " SET status = 'CANCELLED', updated_at = now()"
            " WHERE tenant_id = :tenant_id AND id = :id AND status = 'PENDING'"
            f" RETURNING {_INVITATION}",
            tenant_id=tenant_id,
            id=invitation_id,
        )

    def list_my_invitations(self, after: Position | None, limit: int) -> Sequence[Row]:
        clause, params = _keyset("i", after)
        return self._rows(
            "SELECT i.id, t.name AS workspace_name, i.role, i.expires_at, i.created_at"  # noqa: S608
            " FROM app.workspace_invitations i JOIN app.tenants t ON t.id = i.tenant_id"
            " WHERE i.email = :email AND i.status = 'PENDING' AND i.expires_at > now()"
            f"{clause} ORDER BY i.created_at, i.id LIMIT :limit",
            email=self._principal.email,
            limit=limit,
            **params,
        )

    def accept_invitation(self, invitation_id: UUID) -> UUID | None:
        tenant_id = self._scalar("SELECT app.accept_invitation(:id)", id=invitation_id)
        return None if tenant_id is None else UUID(str(tenant_id))

    # Idempotency and audit ----------------------------------------------------

    def claim_request(
        self, tenant_id: UUID, operation: str, key: str, request_hash: str, expires_at: datetime
    ) -> StoredRequest | None:
        """Claims the key, or returns the earlier request that already used it.

        A concurrent request with the same key waits on the unique index until the first
        transaction finishes, then finds the stored response.
        """
        scope = {
            "tenant_id": tenant_id,
            "actor": self._principal.user_id,
            "operation": operation,
            "key": key,
        }
        where = (
            " WHERE tenant_id = :tenant_id AND actor_user_id = :actor"
            " AND operation = :operation AND key = :key"
        )
        self._run(
            f"DELETE FROM app.idempotency_keys{where} AND expires_at <= now()",  # noqa: S608
            **scope,
        )
        claimed = self._row(
            "INSERT INTO app.idempotency_keys"
            " (id, tenant_id, actor_user_id, operation, key, request_hash, expires_at)"
            " VALUES (:id, :tenant_id, :actor, :operation, :key, :request_hash, :expires_at)"
            " ON CONFLICT (tenant_id, actor_user_id, operation, key) DO NOTHING RETURNING id",
            id=uuid4(),
            request_hash=request_hash,
            expires_at=expires_at,
            **scope,
        )
        if claimed is not None:
            return None
        stored = self._row(
            f"SELECT request_hash, response FROM app.idempotency_keys{where}",  # noqa: S608
            **scope,
        )
        if stored is None:
            raise RuntimeError("idempotency key conflicted but is not readable")
        return StoredRequest(stored["request_hash"], stored["response"])

    def store_response(
        self, tenant_id: UUID, operation: str, key: str, response: dict[str, Any]
    ) -> bool:
        return self._changed(
            "UPDATE app.idempotency_keys SET response = CAST(:response AS jsonb),"
            " updated_at = now() WHERE tenant_id = :tenant_id AND actor_user_id = :actor"
            " AND operation = :operation AND key = :key",
            tenant_id=tenant_id,
            actor=self._principal.user_id,
            operation=operation,
            key=key,
            response=json.dumps(response),
        )

    def audit(
        self,
        tenant_id: UUID,
        action: str,
        resource_type: str,
        resource_id: UUID,
        metadata: dict[str, Any],
    ) -> None:
        self._run(
            "INSERT INTO app.audit_logs (id, tenant_id, actor_user_id, action, resource_type,"
            " resource_id, correlation_id, redacted_metadata)"
            " VALUES (:id, :tenant_id, :actor, :action, :resource_type, :resource_id,"
            " current_setting('app.correlation_id', true), CAST(:metadata AS jsonb))",
            id=uuid4(),
            tenant_id=tenant_id,
            actor=self._principal.user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            metadata=json.dumps(metadata),
        )
