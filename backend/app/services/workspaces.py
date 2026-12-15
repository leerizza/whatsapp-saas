"""Workspace rules: authorization, last-owner protection, invitations and idempotency."""

import hashlib
import json
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.core.errors import ApiError, forbidden, not_found
from app.core.pagination import decode_cursor, encode_cursor
from app.core.security import Principal
from app.repositories.workspaces import (
    LastOwnerViolation,
    Row,
    UnitOfWork,
    WorkspaceRepository,
)
from app.schemas.workspaces import (
    Invitation,
    Member,
    MemberInput,
    MemberUpdate,
    MyInvitation,
    Page,
    Role,
    Workspace,
    WorkspaceInput,
)

MAX_OWNED_WORKSPACES = 5
INVITATION_LIFETIME = timedelta(days=7)
IDEMPOTENCY_LIFETIME = timedelta(hours=24)

ANY_ROLE: frozenset[Role] = frozenset({"OWNER", "ADMIN", "OPERATOR", "VIEWER"})
OWNER_ONLY: frozenset[Role] = frozenset({"OWNER"})


def request_hash(payload: dict[str, object]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _page[T](rows: Sequence[Row], limit: int, build: Callable[[Row], T]) -> Page[T]:
    """Rows hold up to limit + 1 entries; the extra one only signals another page."""
    shown = rows[:limit]
    more = len(rows) > limit
    cursor = encode_cursor((shown[-1]["created_at"], shown[-1]["id"])) if more else None
    return Page(items=[build(row) for row in shown], next_cursor=cursor)


def _workspace(row: Row) -> Workspace:
    return Workspace(**{name: row[name] for name in Workspace.model_fields})


def _member(row: Row) -> Member:
    return Member(**{name: row[name] for name in Member.model_fields})


def _invitation(row: Row) -> Invitation:
    return Invitation(**{name: row[name] for name in Invitation.model_fields})


def _my_invitation(row: Row) -> MyInvitation:
    return MyInvitation(**{name: row[name] for name in MyInvitation.model_fields})


def _last_owner() -> ApiError:
    return ApiError(409, "LAST_OWNER", "A workspace must keep at least one active owner.")


class WorkspaceService:
    def __init__(
        self, uow: UnitOfWork, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._uow = uow
        self._clock = clock

    @contextmanager
    def _authorized(
        self, principal: Principal, tenant_id: UUID, roles: frozenset[Role]
    ) -> Iterator[WorkspaceRepository]:
        """One transaction with live membership checked first (404, then 403)."""
        with self._uow.begin(principal, tenant_id) as repo:
            self._require(repo, tenant_id, roles)
            yield repo

    @staticmethod
    def _require(repo: WorkspaceRepository, tenant_id: UUID, roles: frozenset[Role]) -> None:
        role = repo.member_role(tenant_id)
        if role is None:
            raise not_found()
        if role not in roles:
            raise forbidden()

    def profile(self, principal: Principal) -> Row:
        with self._uow.begin(principal) as repo:
            return repo.ensure_profile()

    def list_workspaces(
        self, principal: Principal, cursor: str | None, limit: int
    ) -> Page[Workspace]:
        after = decode_cursor(cursor)
        with self._uow.begin(principal) as repo:
            return _page(repo.list_workspaces(after, limit + 1), limit, _workspace)

    def create_workspace(self, principal: Principal, data: WorkspaceInput) -> Workspace:
        with self._uow.begin(principal) as repo:
            repo.ensure_profile()
            if repo.count_owned_workspaces() >= MAX_OWNED_WORKSPACES:
                raise ApiError(
                    429, "WORKSPACE_LIMIT", f"You can own up to {MAX_OWNED_WORKSPACES} workspaces."
                )
            tenant_id = repo.create_workspace(data.name, data.category, data.timezone)
            return self._read(repo, tenant_id)

    def get_workspace(self, principal: Principal, tenant_id: UUID) -> Workspace:
        with self._authorized(principal, tenant_id, ANY_ROLE) as repo:
            return self._read(repo, tenant_id)

    def update_workspace(
        self, principal: Principal, tenant_id: UUID, data: WorkspaceInput
    ) -> Workspace:
        with self._authorized(principal, tenant_id, OWNER_ONLY) as repo:
            # Zero rows means the database refused the change: report it, never a false success.
            if not repo.update_workspace(tenant_id, data.name, data.category, data.timezone):
                raise not_found()
            repo.audit(tenant_id, "workspace.updated", "workspace", tenant_id, {})
            return self._read(repo, tenant_id)

    @staticmethod
    def _read(repo: WorkspaceRepository, tenant_id: UUID) -> Workspace:
        row = repo.get_workspace(tenant_id)
        if row is None:
            raise not_found()
        return _workspace(row)

    def list_members(
        self, principal: Principal, tenant_id: UUID, cursor: str | None, limit: int
    ) -> Page[Member]:
        after = decode_cursor(cursor)
        with self._authorized(principal, tenant_id, OWNER_ONLY) as repo:
            return _page(repo.list_members(tenant_id, after, limit + 1), limit, _member)

    def update_member(
        self, principal: Principal, tenant_id: UUID, user_id: UUID, change: MemberUpdate
    ) -> Member:
        try:
            with self._authorized(principal, tenant_id, OWNER_ONLY) as repo:
                # Serialize membership changes, then check the caller again: a simultaneous
                # request may have removed their ownership while this one waited.
                repo.lock_workspace(tenant_id)
                self._require(repo, tenant_id, OWNER_ONLY)
                current = repo.get_member(tenant_id, user_id)
                if current is None:
                    raise not_found()
                role = change.role or current["role"]
                status = change.status or current["status"]
                was_owner = current["role"] == "OWNER" and current["status"] == "ACTIVE"
                stays_owner = role == "OWNER" and status == "ACTIVE"
                if was_owner and not stays_owner and repo.count_active_owners(tenant_id) <= 1:
                    raise _last_owner()
                if not repo.update_member(tenant_id, user_id, role, status):
                    raise not_found()
                repo.audit(
                    tenant_id,
                    "member.updated",
                    "member",
                    user_id,
                    {
                        "from": {"role": current["role"], "status": current["status"]},
                        "to": {"role": role, "status": status},
                    },
                )
                return _member({**current, "role": role, "status": status})
        except LastOwnerViolation as exc:
            raise _last_owner() from exc

    def invite_member(
        self, principal: Principal, tenant_id: UUID, data: MemberInput, key: str
    ) -> Invitation:
        operation = "invite_member"
        digest = request_hash(data.model_dump(mode="json"))
        now = self._clock()
        with self._authorized(principal, tenant_id, OWNER_ONLY) as repo:
            earlier = repo.claim_request(
                tenant_id, operation, key, digest, now + IDEMPOTENCY_LIFETIME
            )
            if earlier is not None:
                if earlier.request_hash != digest or earlier.response is None:
                    raise ApiError(
                        409,
                        "IDEMPOTENCY_CONFLICT",
                        "This idempotency key was used with a different request.",
                    )
                return Invitation.model_validate(earlier.response)
            if repo.has_active_member_email(tenant_id, data.email):
                raise ApiError(409, "ALREADY_MEMBER", "This person is already a member.")
            row = repo.create_invitation(
                tenant_id, data.email, data.role, now + INVITATION_LIFETIME
            )
            if row is None:
                raise ApiError(409, "ALREADY_INVITED", "This person already has an invitation.")
            invitation = _invitation(row)
            repo.audit(
                tenant_id, "invitation.created", "invitation", invitation.id, {"role": data.role}
            )
            # The key was claimed earlier in this transaction, so it must be updated now.
            # Otherwise roll back rather than leave an invitation with no stored response.
            if not repo.store_response(
                tenant_id, operation, key, invitation.model_dump(mode="json")
            ):
                raise RuntimeError("idempotency key row was not updated")
            return invitation

    def list_invitations(
        self, principal: Principal, tenant_id: UUID, cursor: str | None, limit: int
    ) -> Page[Invitation]:
        after = decode_cursor(cursor)
        with self._authorized(principal, tenant_id, OWNER_ONLY) as repo:
            return _page(repo.list_invitations(tenant_id, after, limit + 1), limit, _invitation)

    def cancel_invitation(
        self, principal: Principal, tenant_id: UUID, invitation_id: UUID
    ) -> Invitation:
        with self._authorized(principal, tenant_id, OWNER_ONLY) as repo:
            row = repo.cancel_invitation(tenant_id, invitation_id)
            if row is None:
                if repo.get_invitation(tenant_id, invitation_id) is None:
                    raise not_found()
                raise ApiError(409, "NOT_PENDING", "This invitation is no longer pending.")
            repo.audit(tenant_id, "invitation.cancelled", "invitation", invitation_id, {})
            return _invitation(row)

    def list_my_invitations(
        self, principal: Principal, cursor: str | None, limit: int
    ) -> Page[MyInvitation]:
        after = decode_cursor(cursor)
        with self._uow.begin(principal) as repo:
            return _page(repo.list_my_invitations(after, limit + 1), limit, _my_invitation)

    def accept_invitation(self, principal: Principal, invitation_id: UUID) -> Workspace:
        with self._uow.begin(principal) as repo:
            repo.ensure_profile()
            tenant_id = repo.accept_invitation(invitation_id)
            if tenant_id is None:
                raise not_found()
            return self._read(repo, tenant_id)
