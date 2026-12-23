"""Import job persistence.

Every statement runs inside the caller's scoped transaction, so the policies from migration
0003 limit it to the selected workspace and to owners and admins. The uploaded file itself
lives in private storage; only its key and digest are stored here.
"""

import json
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

UNIQUE_VIOLATION = "23505"

_JOB = (
    "id, object_key, file_sha256, mapping, worksheet, state, preview_version, counts,"
    " created_by, committed_at, created_at, sheets"
)


class DuplicateUpload(Exception):
    """This workspace already holds an import under that object key."""


class ImportRepository(Protocol):
    def list_jobs(self, state: str | None, after: Position | None, limit: int) -> Sequence[Row]: ...
    def get_job(self, job_id: UUID) -> Row | None: ...
    def create_job(
        self, tenant_id: UUID, object_key: str, file_sha256: str, created_by: UUID
    ) -> Row: ...
    def start_preview(
        self, job_id: UUID, mapping: dict[str, Any], worksheet: str | None
    ) -> Row | None: ...
    def start_commit(self, job_id: UUID, preview_version: str) -> Row | None: ...
    def errors(self, job_id: UUID, limit: int) -> Sequence[Row]: ...
    def enqueue(self, tenant_id: UUID, kind: str, job_id: UUID, dedup_key: str) -> UUID: ...


class SqlImportRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def _row(self, sql: str, **params: Any) -> Row | None:
        row = self._connection.execute(text(sql), params).mappings().first()
        return None if row is None else dict(row)

    def list_jobs(self, state: str | None, after: Position | None, limit: int) -> Sequence[Row]:
        clauses: list[str] = []
        params: dict[str, Any] = {}
        if state is not None:
            clauses.append("state = :state")
            params["state"] = state
        if after is not None:
            clauses.append("(created_at, id) < (:after_at, :after_id)")
            params |= {"after_at": after[0], "after_id": after[1]}
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._connection.execute(
            text(
                f"SELECT {_JOB} FROM app.import_jobs{where}"  # noqa: S608 - constant columns
                " ORDER BY created_at DESC, id DESC LIMIT :limit"
            ),
            {**params, "limit": limit},
        ).mappings()
        return [dict(row) for row in rows]

    def get_job(self, job_id: UUID) -> Row | None:
        return self._row(
            f"SELECT {_JOB} FROM app.import_jobs WHERE id = :id",  # noqa: S608
            id=job_id,
        )

    def create_job(
        self, tenant_id: UUID, object_key: str, file_sha256: str, created_by: UUID
    ) -> Row:
        try:
            with self._connection.begin_nested():
                row = self._row(
                    "INSERT INTO app.import_jobs"  # noqa: S608 - constant columns
                    " (tenant_id, object_key, file_sha256, created_by)"
                    " VALUES (:tenant_id, :object_key, :sha, :created_by)"
                    f" RETURNING {_JOB}",
                    tenant_id=tenant_id,
                    object_key=object_key,
                    sha=file_sha256,
                    created_by=created_by,
                )
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) == UNIQUE_VIOLATION:
                raise DuplicateUpload from exc
            raise
        if row is None:
            raise RuntimeError("INSERT ... RETURNING produced no row")
        return row

    def start_preview(
        self, job_id: UUID, mapping: dict[str, Any], worksheet: str | None
    ) -> Row | None:
        """Takes the job only from a state a preview may start in, so two previews of the
        same job cannot run at once."""
        return self._row(
            "UPDATE app.import_jobs SET mapping = CAST(:mapping AS jsonb),"  # noqa: S608
            " worksheet = :worksheet, state = 'PROCESSING', preview_version = NULL,"
            " counts = '{}', updated_at = now()"
            " WHERE id = :id AND state IN ('UPLOADED', 'PREVIEWED', 'FAILED')"
            f" RETURNING {_JOB}",
            id=job_id,
            mapping=json.dumps(mapping),
            worksheet=worksheet,
        )

    def start_commit(self, job_id: UUID, preview_version: str) -> Row | None:
        """Takes the job only while it still carries the preview the caller confirmed."""
        return self._row(
            "UPDATE app.import_jobs SET state = 'PROCESSING', updated_at = now()"  # noqa: S608
            " WHERE id = :id AND state = 'PREVIEWED' AND preview_version = :version"
            f" RETURNING {_JOB}",
            id=job_id,
            version=preview_version,
        )

    def errors(self, job_id: UUID, limit: int) -> Sequence[Row]:
        rows = self._connection.execute(
            text(
                "SELECT row_number, field, error_code, safe_detail FROM app.import_job_errors"
                " WHERE job_id = :id ORDER BY row_number, field LIMIT :limit"
            ),
            {"id": job_id, "limit": limit},
        ).mappings()
        return [dict(row) for row in rows]

    def enqueue(self, tenant_id: UUID, kind: str, job_id: UUID, dedup_key: str) -> UUID:
        self._connection.execute(
            text(
                "INSERT INTO app.outbox_jobs (tenant_id, kind, import_job_id, dedup_key)"
                " VALUES (:tenant_id, :kind, :job_id, :dedup)"
                " ON CONFLICT (tenant_id, dedup_key) DO NOTHING"
            ),
            {"tenant_id": tenant_id, "kind": kind, "job_id": job_id, "dedup": dedup_key},
        )
        queued = self._connection.execute(
            text("SELECT id FROM app.outbox_jobs WHERE tenant_id = :t AND dedup_key = :d"),
            {"t": tenant_id, "d": dedup_key},
        ).scalar_one()
        return UUID(str(queued))


class ImportUnitOfWork(Protocol):
    def begin(
        self, principal: Principal, tenant_id: UUID
    ) -> AbstractContextManager[tuple[WorkspaceRepository, ImportRepository]]: ...


class SqlImportUnitOfWork:
    """One transaction for membership, idempotency, audit and the import job itself."""

    def __init__(self, database: Database) -> None:
        self._database = database

    @contextmanager
    def begin(
        self, principal: Principal, tenant_id: UUID
    ) -> Iterator[tuple[WorkspaceRepository, ImportRepository]]:
        with self._database.transaction(principal, tenant_id) as connection:
            yield SqlWorkspaceRepository(connection, principal), SqlImportRepository(connection)
