"""In-memory repository. It proves service and API rules, not database isolation."""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from app.core.pagination import Position
from app.core.security import Principal
from app.repositories.workspaces import Row, StoredRequest, WorkspaceRepository


class FakeStore:
    def __init__(self) -> None:
        self.profiles: dict[UUID, dict[str, Any]] = {}
        self.tenants: dict[UUID, dict[str, Any]] = {}
        self.members: dict[tuple[UUID, UUID], dict[str, Any]] = {}
        self.invitations: dict[UUID, dict[str, Any]] = {}
        self.requests: dict[tuple[UUID, UUID, str, str], dict[str, Any]] = {}
        self.audit: list[dict[str, Any]] = []
        self._ticks = 0

    def now(self) -> datetime:
        self._ticks += 1
        return datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=self._ticks)

    def add_member(self, tenant_id: UUID, user_id: UUID, role: str, status: str = "ACTIVE") -> None:
        self.members[tenant_id, user_id] = {
            "id": uuid4(),
            "user_id": user_id,
            "role": role,
            "status": status,
            "created_at": self.now(),
        }


class FakeUnitOfWork:
    def __init__(self, store: FakeStore) -> None:
        self.store = store

    @contextmanager
    def begin(
        self, principal: Principal, tenant_id: UUID | None = None
    ) -> Iterator[WorkspaceRepository]:
        before = deepcopy(self.store.__dict__)
        try:
            yield FakeRepository(self.store, principal)
        except BaseException:
            self.store.__dict__.update(before)
            raise


def _after(rows: list[dict[str, Any]], after: Position | None, limit: int) -> Sequence[Row]:
    rows.sort(key=lambda row: (row["created_at"], row["id"]))
    return [row for row in rows if after is None or (row["created_at"], row["id"]) > after][:limit]


class FakeRepository:
    def __init__(self, store: FakeStore, principal: Principal) -> None:
        self.store = store
        self.me = principal

    def ensure_profile(self) -> Row:
        profile = self.store.profiles.setdefault(
            self.me.user_id, {"user_id": self.me.user_id, "display_name": None}
        )
        profile["email"] = self.me.email
        return profile

    def member_role(self, tenant_id: UUID) -> str | None:
        member = self.store.members.get((tenant_id, self.me.user_id))
        return member["role"] if member and member["status"] == "ACTIVE" else None

    def count_owned_workspaces(self) -> int:
        return sum(
            user == self.me.user_id and row["role"] == "OWNER" and row["status"] == "ACTIVE"
            for (_, user), row in self.store.members.items()
        )

    def create_workspace(self, name: str, category: str, timezone: str) -> UUID:
        tenant_id = uuid4()
        self.store.tenants[tenant_id] = {
            "id": tenant_id,
            "name": name,
            "category": category,
            "timezone": timezone,
            "status": "ACTIVE",
            "created_at": self.store.now(),
        }
        self.store.add_member(tenant_id, self.me.user_id, "OWNER")
        return tenant_id

    def get_workspace(self, tenant_id: UUID) -> Row | None:
        role = self.member_role(tenant_id)
        return {**self.store.tenants[tenant_id], "role": role} if role else None

    def list_workspaces(self, after: Position | None, limit: int) -> Sequence[Row]:
        rows = [self.get_workspace(tenant_id) for tenant_id in self.store.tenants]
        return _after([dict(row) for row in rows if row], after, limit)

    def update_workspace(self, tenant_id: UUID, name: str, category: str, timezone: str) -> bool:
        # Mirrors the update_owner RLS policy: only an active owner's update reaches the row.
        if self.member_role(tenant_id) != "OWNER":
            return False
        self.store.tenants[tenant_id].update(name=name, category=category, timezone=timezone)
        return True

    def lock_workspace(self, tenant_id: UUID) -> None:
        pass

    def _member(self, tenant_id: UUID, user_id: UUID) -> dict[str, Any]:
        profile = self.store.profiles[user_id]
        return {**self.store.members[tenant_id, user_id], **profile}

    def list_members(self, tenant_id: UUID, after: Position | None, limit: int) -> Sequence[Row]:
        rows = [self._member(*key) for key in self.store.members if key[0] == tenant_id]
        return _after(rows, after, limit)

    def get_member(self, tenant_id: UUID, user_id: UUID) -> Row | None:
        known = (tenant_id, user_id) in self.store.members
        return self._member(tenant_id, user_id) if known else None

    def count_active_owners(self, tenant_id: UUID) -> int:
        return sum(
            tenant == tenant_id and row["role"] == "OWNER" and row["status"] == "ACTIVE"
            for (tenant, _), row in self.store.members.items()
        )

    def update_member(self, tenant_id: UUID, user_id: UUID, role: str, status: str) -> bool:
        # Mirrors the update_owner RLS policy on tenant_members.
        if self.member_role(tenant_id) != "OWNER" or (tenant_id, user_id) not in self.store.members:
            return False
        self.store.members[tenant_id, user_id].update(role=role, status=status)
        return True

    def has_active_member_email(self, tenant_id: UUID, email: str) -> bool:
        return any(
            row["email"] == email and row["status"] == "ACTIVE"
            for row in self.list_members(tenant_id, None, 1000)
        )

    def _pending(self, row: dict[str, Any]) -> bool:
        return bool(row["status"] == "PENDING" and row["expires_at"] > datetime.now(UTC))

    def create_invitation(
        self, tenant_id: UUID, email: str, role: str, expires_at: datetime
    ) -> Row | None:
        for row in self.store.invitations.values():
            if row["tenant_id"] == tenant_id and row["email"] == email and self._pending(row):
                return None
        row = {
            "id": uuid4(),
            "tenant_id": tenant_id,
            "email": email,
            "role": role,
            "status": "PENDING",
            "expires_at": expires_at,
            "created_at": self.store.now(),
        }
        self.store.invitations[row["id"]] = row
        return row

    def list_invitations(
        self, tenant_id: UUID, after: Position | None, limit: int
    ) -> Sequence[Row]:
        rows = self.store.invitations.values()
        return _after(
            [r for r in rows if r["tenant_id"] == tenant_id and self._pending(r)], after, limit
        )

    def get_invitation(self, tenant_id: UUID, invitation_id: UUID) -> Row | None:
        row = self.store.invitations.get(invitation_id)
        return row if row and row["tenant_id"] == tenant_id else None

    def cancel_invitation(self, tenant_id: UUID, invitation_id: UUID) -> Row | None:
        row = self.store.invitations.get(invitation_id)
        if not row or row["tenant_id"] != tenant_id or row["status"] != "PENDING":
            return None
        row["status"] = "CANCELLED"
        return row

    def list_my_invitations(self, after: Position | None, limit: int) -> Sequence[Row]:
        rows = [
            {**row, "workspace_name": self.store.tenants[row["tenant_id"]]["name"]}
            for row in self.store.invitations.values()
            if row["email"] == self.me.email and self._pending(row)
        ]
        return _after(rows, after, limit)

    def accept_invitation(self, invitation_id: UUID) -> UUID | None:
        row = self.store.invitations.get(invitation_id)
        if not row or row["email"] != self.me.email or not self._pending(row):
            return None
        row["status"] = "ACCEPTED"
        tenant_id: UUID = row["tenant_id"]
        if self.member_role(tenant_id) is None:
            self.store.add_member(tenant_id, self.me.user_id, row["role"])
        return tenant_id

    def claim_request(
        self, tenant_id: UUID, operation: str, key: str, request_hash: str, expires_at: datetime
    ) -> StoredRequest | None:
        scope = (tenant_id, self.me.user_id, operation, key)
        if scope in self.store.requests:
            return StoredRequest(**self.store.requests[scope])
        self.store.requests[scope] = {"request_hash": request_hash, "response": None}
        return None

    def store_response(
        self, tenant_id: UUID, operation: str, key: str, response: dict[str, Any]
    ) -> bool:
        stored = self.store.requests.get((tenant_id, self.me.user_id, operation, key))
        if stored is None:
            return False
        stored["response"] = response
        return True

    def audit(
        self,
        tenant_id: UUID,
        action: str,
        resource_type: str,
        resource_id: UUID,
        metadata: dict[str, Any],
    ) -> None:
        self.store.audit.append({"tenant_id": tenant_id, "action": action, **metadata})
