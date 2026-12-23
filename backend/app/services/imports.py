"""Import rules (FR-05).

- Owner and admin only, as the contract says. Uploading is not consent, and this path never
  records one: a contact arrives with no standing grant until someone records it (FR-04).
- The file goes to private storage before the job exists, and the job keeps only its key
  and SHA-256. Nothing is parsed inside a request: a preview and a commit are queued for
  the outbox worker and answered with 202.
- The preview version binds the file digest, the mapping and the worksheet. A commit must
  carry the version it confirmed; a stale one is refused, so a mapping cannot be changed
  between the preview a person read and the rows that are written (TDD section 4).
- Without private storage configured, the endpoint fails closed with 503 rather than
  accepting a file it cannot keep.
"""

import hashlib
import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from app.core.errors import ApiError, not_found
from app.core.pagination import decode_cursor
from app.core.security import Principal
from app.core.spreadsheet import is_xlsx
from app.integrations.storage import PrivateStorage, StorageUnavailable
from app.repositories.imports import (
    DuplicateUpload,
    ImportRepository,
    ImportUnitOfWork,
)
from app.repositories.workspaces import Row, WorkspaceRepository
from app.schemas.imports import CommitPreview, ImportJob, ImportMapping, RowError
from app.schemas.workspaces import Page, Role
from app.services.idempotency import claim, remember
from app.services.workspaces import (
    IDEMPOTENCY_LIFETIME,
    WorkspaceService,
    _page,
    request_hash,
)

MANAGERS: frozenset[Role] = frozenset({"OWNER", "ADMIN"})
# How many row errors an answer carries. The rest stay in the table for a later report.
SHOWN_ERRORS = 100


def stored_mapping(data: ImportMapping) -> dict[str, Any]:
    """What the job keeps: the columns and the region they were read with."""
    return {"columns": dict(data.mapping), "default_region": data.default_region}


def preview_version(file_sha256: str, mapping: dict[str, Any], worksheet: str | None) -> str:
    """The identity of one preview: the same file, mapping and worksheet, nothing else."""
    canonical = json.dumps(
        {"file": file_sha256, "mapping": mapping, "worksheet": worksheet}, sort_keys=True
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _job(row: Row, errors: list[RowError]) -> ImportJob:
    return ImportJob(
        id=row["id"],
        state=row["state"],
        preview_version=row["preview_version"],
        counts=row["counts"],
        errors=errors,
        created_at=row["created_at"],
        committed_at=row["committed_at"],
        worksheets=row["sheets"],
    )


def check_columns(sheets: list[dict[str, Any]] | None, data: ImportMapping) -> None:
    """Refuses a mapping that names a column or worksheet the file does not have. Before
    the worker has read the header rows nothing is known, and the worker checks again."""
    if sheets is None:
        return
    if data.worksheet is None:
        sheet = sheets[0] if sheets else None
    else:
        sheet = next((s for s in sheets if s.get("name") == data.worksheet), None)
        if sheet is None:
            raise ApiError(422, "WORKSHEET_NOT_FOUND", "The file has no worksheet by that name.")
    known = set(sheet.get("columns", [])) if sheet else set()
    unknown = sorted(field for field, column in data.mapping.items() if column not in known)
    if unknown:
        raise ApiError(
            422,
            "UNKNOWN_COLUMN",
            f"These fields name a column the file does not have: {', '.join(unknown)}.",
        )


def _unavailable() -> ApiError:
    return ApiError(
        503,
        "STORAGE_UNAVAILABLE",
        "The server cannot store uploaded files right now. Nothing was saved.",
    )


class ImportService:
    def __init__(
        self,
        uow: ImportUnitOfWork,
        storage: PrivateStorage | None,
        max_bytes: int,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow = uow
        self._storage = storage
        self._max_bytes = max_bytes
        self._clock = clock

    @property
    def max_bytes(self) -> int:
        return self._max_bytes

    @contextmanager
    def _authorized(
        self, principal: Principal, tenant_id: UUID
    ) -> Iterator[tuple[WorkspaceRepository, ImportRepository]]:
        with self._uow.begin(principal, tenant_id) as (workspace, imports):
            WorkspaceService._require(workspace, tenant_id, MANAGERS)
            yield workspace, imports

    def _deadline(self) -> datetime:
        return self._clock() + IDEMPOTENCY_LIFETIME

    @staticmethod
    def _readable(imports: ImportRepository, job_id: UUID) -> Row:
        row = imports.get_job(job_id)
        if row is None:
            raise not_found()
        return row

    def _with_errors(self, imports: ImportRepository, row: Row) -> ImportJob:
        found = [
            RowError.model_validate(error) for error in imports.errors(row["id"], SHOWN_ERRORS)
        ]
        return _job(row, found)

    # Upload -------------------------------------------------------------------

    def upload(
        self,
        principal: Principal,
        tenant_id: UUID,
        filename: str,
        content: bytes,
        content_type: str,
        key: str,
    ) -> ImportJob:
        operation = "upload_contacts"
        if self._storage is None:
            raise _unavailable()
        if len(content) > self._max_bytes:
            raise ApiError(
                413,
                "FILE_TOO_LARGE",
                f"The file is larger than the {self._max_bytes // (1024 * 1024)} MiB limit.",
            )
        if not content:
            raise ApiError(422, "FILE_EMPTY", "The file is empty.")
        digest = hashlib.sha256(content).hexdigest()
        # The key never carries the name the browser sent, only our own identifiers.
        extension = "xlsx" if is_xlsx(content) else "csv"
        object_key = f"{tenant_id}/{uuid4()}.{extension}"
        with self._authorized(principal, tenant_id) as (workspace, imports):
            earlier = claim(
                workspace,
                tenant_id,
                operation,
                key,
                request_hash({"file": digest}),
                self._deadline(),
            )
            if earlier is not None:
                return ImportJob.model_validate(earlier)
            try:
                self._storage.put(object_key, content, content_type)
            except StorageUnavailable as exc:
                raise _unavailable() from exc
            try:
                row = imports.create_job(tenant_id, object_key, digest, principal.user_id)
            except DuplicateUpload as exc:
                raise ApiError(409, "UPLOAD_EXISTS", "This upload is already recorded.") from exc
            # The worker reads the header rows next, so the page can offer the columns.
            imports.enqueue(tenant_id, "INSPECT_IMPORT", row["id"], f"inspect:{row['id']}")
            job = _job(row, [])
            # The name the browser sent is not stored; the size is operational, not personal.
            workspace.audit(
                tenant_id,
                "contact_import.uploaded",
                "import_job",
                job.id,
                {"bytes": len(content), "kind": extension},
            )
            remember(workspace, tenant_id, operation, key, job.model_dump(mode="json"))
            return job

    # Reading ------------------------------------------------------------------

    def list_imports(
        self,
        principal: Principal,
        tenant_id: UUID,
        state: str | None,
        cursor: str | None,
        limit: int,
    ) -> Page[ImportJob]:
        after = decode_cursor(cursor)
        with self._authorized(principal, tenant_id) as (_, imports):
            rows = imports.list_jobs(state, after, limit + 1)
            # The list stays light: row errors belong to one job's own answer.
            return _page(rows, limit, lambda row: _job(row, []))

    def get_import(self, principal: Principal, tenant_id: UUID, job_id: UUID) -> ImportJob:
        with self._authorized(principal, tenant_id) as (_, imports):
            return self._with_errors(imports, self._readable(imports, job_id))

    # Preview and commit ---------------------------------------------------------

    def preview(
        self,
        principal: Principal,
        tenant_id: UUID,
        job_id: UUID,
        data: ImportMapping,
        key: str,
    ) -> ImportJob:
        operation = "preview_import"
        digest = request_hash({"job": str(job_id), **data.model_dump(mode="json")})
        with self._authorized(principal, tenant_id) as (workspace, imports):
            earlier = claim(workspace, tenant_id, operation, key, digest, self._deadline())
            if earlier is not None:
                return ImportJob.model_validate(earlier)
            current = self._readable(imports, job_id)
            if current["state"] == "COMMITTED":
                raise ApiError(
                    409, "IMPORT_COMMITTED", "This import is already committed and cannot change."
                )
            check_columns(current["sheets"], data)
            row = imports.start_preview(job_id, stored_mapping(data), data.worksheet)
            if row is None:
                raise ApiError(409, "IMPORT_BUSY", "This import is already being processed.")
            imports.enqueue(tenant_id, "PREVIEW_IMPORT", job_id, f"preview:{job_id}:{key}")
            job = _job(row, [])
            workspace.audit(
                tenant_id,
                "contact_import.preview_requested",
                "import_job",
                job_id,
                {"fields": sorted(data.mapping), "region": data.default_region},
            )
            remember(workspace, tenant_id, operation, key, job.model_dump(mode="json"))
            return job

    def commit(
        self,
        principal: Principal,
        tenant_id: UUID,
        job_id: UUID,
        data: CommitPreview,
        key: str,
    ) -> ImportJob:
        operation = "commit_import"
        digest = request_hash({"job": str(job_id), **data.model_dump(mode="json")})
        with self._authorized(principal, tenant_id) as (workspace, imports):
            earlier = claim(workspace, tenant_id, operation, key, digest, self._deadline())
            if earlier is not None:
                return ImportJob.model_validate(earlier)
            current = self._readable(imports, job_id)
            if current["state"] == "COMMITTED":
                raise ApiError(409, "IMPORT_COMMITTED", "This import is already committed.")
            if current["preview_version"] != data.preview_version:
                raise ApiError(
                    409,
                    "PREVIEW_STALE",
                    "The preview changed since you read it. Preview again before committing.",
                )
            row = imports.start_commit(job_id, data.preview_version)
            if row is None:
                raise ApiError(
                    409, "IMPORT_BUSY", "This import is being processed or was previewed again."
                )
            imports.enqueue(tenant_id, "COMMIT_IMPORT", job_id, f"commit:{job_id}")
            job = _job(row, [])
            workspace.audit(
                tenant_id,
                "contact_import.commit_requested",
                "import_job",
                job_id,
                {"preview_version": data.preview_version[:16]},
            )
            remember(workspace, tenant_id, operation, key, job.model_dump(mode="json"))
            return job
