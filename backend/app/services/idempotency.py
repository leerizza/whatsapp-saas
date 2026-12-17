"""Replay rules for writes that carry an Idempotency-Key.

The same key with the same payload answers with the stored response; the same key with a
different payload is a conflict. A claimed key whose response is still missing means an
earlier attempt did not finish, which is also a conflict rather than a second write.
"""

from datetime import datetime
from uuid import UUID

from app.core.errors import ApiError
from app.repositories.workspaces import WorkspaceRepository


def claim(
    workspace: WorkspaceRepository,
    tenant_id: UUID,
    operation: str,
    key: str,
    digest: str,
    expires_at: datetime,
) -> dict[str, object] | None:
    """None for a new request; the stored response for a repeated one; 409 otherwise."""
    earlier = workspace.claim_request(tenant_id, operation, key, digest, expires_at)
    if earlier is None:
        return None
    if earlier.request_hash != digest or earlier.response is None:
        raise ApiError(
            409, "IDEMPOTENCY_CONFLICT", "This idempotency key was used with a different request."
        )
    return earlier.response


def remember(
    workspace: WorkspaceRepository,
    tenant_id: UUID,
    operation: str,
    key: str,
    response: dict[str, object],
) -> None:
    if not workspace.store_response(tenant_id, operation, key, response):
        raise RuntimeError("idempotency key row was not updated")
