"""Engine and transactions. Every transaction carries its own user and tenant context."""

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import Connection, Engine, create_engine, text

from app.core.logging import correlation_id
from app.core.security import Principal

# The third argument makes each value transaction-local: PostgreSQL discards it on
# commit and rollback, so a pooled connection never carries it to the next request.
_SET_CONTEXT = text(
    "SELECT set_config('app.user_id', :user_id, true),"
    " set_config('app.user_email', :email, true),"
    " set_config('app.tenant_id', :tenant_id, true),"
    " set_config('app.correlation_id', :correlation_id, true)"
)

_SET_WORKER_CONTEXT = text(
    "SELECT set_config('app.tenant_id', :tenant_id, true),"
    " set_config('app.actor', 'worker', true),"
    " set_config('app.correlation_id', :correlation_id, true)"
)


def build_engine(url: str) -> Engine:
    # prepare_threshold=None: compatible with Supabase's transaction pooler.
    # hide_parameters: personal data must not reach exception messages.
    return create_engine(
        url,
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={"prepare_threshold": None, "connect_timeout": 5},
    )


class Database:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    @contextmanager
    def transaction(
        self, principal: Principal, tenant_id: UUID | None = None
    ) -> Iterator[Connection]:
        with self._engine.begin() as connection:
            connection.execute(
                _SET_CONTEXT,
                {
                    "user_id": str(principal.user_id),
                    "email": principal.email,
                    "tenant_id": str(tenant_id) if tenant_id else "",
                    "correlation_id": correlation_id.get(),
                },
            )
            yield connection

    @contextmanager
    def worker_transaction(self, tenant_id: UUID) -> Iterator[Connection]:
        """The outbox worker's context: no user, the tenant of the job it claimed and the
        worker marker that the messaging policies require (migration 0002)."""
        with self._engine.begin() as connection:
            connection.execute(
                _SET_WORKER_CONTEXT,
                {"tenant_id": str(tenant_id), "correlation_id": correlation_id.get()},
            )
            yield connection

    @contextmanager
    def unscoped_transaction(self) -> Iterator[Connection]:
        """No user and no tenant: only the bootstrap functions can act here."""
        with self._engine.begin() as connection:
            yield connection

    def ping(self) -> None:
        with self._engine.connect() as connection:
            connection.execute(text("SELECT 1"))

    def dispose(self) -> None:
        self._engine.dispose()
