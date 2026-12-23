"""Reads for metrics. Both go through the aggregate functions of migration 0009 (D40), which
answer only for the current workspace and only to its members, viewers included."""

from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import Connection, text

from app.core.security import Principal
from app.db.session import Database
from app.repositories.workspaces import Row, SqlWorkspaceRepository, WorkspaceRepository


class AnalyticsRepository(Protocol):
    def timezone(self, tenant_id: UUID) -> str: ...
    def metrics(self, start: datetime, end: datetime, campaign_id: UUID | None) -> Row | None: ...
    def usage(self, at: datetime) -> Row | None: ...


class AnalyticsUnitOfWork(Protocol):
    def begin(
        self, principal: Principal, tenant_id: UUID
    ) -> AbstractContextManager[tuple[WorkspaceRepository, AnalyticsRepository]]: ...


class SqlAnalyticsRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def _row(self, sql: str, **params: Any) -> Row | None:
        row = self._connection.execute(text(sql), params).mappings().first()
        return None if row is None else dict(row)

    def timezone(self, tenant_id: UUID) -> str:
        return str(
            self._connection.execute(
                text("SELECT timezone FROM app.tenants WHERE id = :id"), {"id": tenant_id}
            ).scalar_one()
        )

    def metrics(self, start: datetime, end: datetime, campaign_id: UUID | None) -> Row | None:
        return self._row(
            "SELECT * FROM app.workspace_metrics(:start, :end, CAST(:campaign AS uuid))",
            start=start,
            end=end,
            campaign=campaign_id,
        )

    def usage(self, at: datetime) -> Row | None:
        return self._row("SELECT * FROM app.workspace_usage(:at)", at=at)


class SqlAnalyticsUnitOfWork:
    """One read-only transaction for the membership check and the aggregates."""

    def __init__(self, database: Database) -> None:
        self._database = database

    @contextmanager
    def begin(
        self, principal: Principal, tenant_id: UUID
    ) -> Iterator[tuple[WorkspaceRepository, AnalyticsRepository]]:
        with self._database.transaction(principal, tenant_id) as connection:
            yield SqlWorkspaceRepository(connection, principal), SqlAnalyticsRepository(connection)
